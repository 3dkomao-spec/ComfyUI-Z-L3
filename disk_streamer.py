# Contains code derived from ComfyUI-StrataRing (Copyright 2026 Alexey Volkov),
# licensed under the Apache License, Version 2.0. Modified by ComfyUI-Z-L3
# contributors for three-tier (VRAM/RAM/disk) offload and dynamic scheduling.
# See LICENSE and NOTICE for attribution details.
"""Disk-backed host slab store for ComfyUI-StrataRing.

Same bit-exact slab layout as `ring_streamer.py`, but the packed block slabs
live on disk instead of occupying ~1x model size of pinned host RAM.

Design:
  * Pack phase: stream every DiT block into one contiguous `.bin` file on the
    fastest available disk (NVMe). Peak host RAM during packing is ONE slab,
    not the whole model. Original weights are freed block by block, exactly
    like the RAM ring does.
  * Sample phase: `DiskBackedSlabs.__getitem__(idx)` reads one slab from disk
    into a small rotating pool of pinned buffers (default 4 x slab_bytes).
    The existing 2-slot GPU ring + async DMA + LoRA patching in
    `StrataRingModuleList` is reused unchanged -- it only ever asks for
    `_host_slabs[idx]`.

Why this is safe with `non_blocking=True` H2D copies:
  Each `__getitem__` hands out a DIFFERENT pinned buffer in round-robin order.
  With 2 GPU slots doing at most 2 in-flight DMAs and one resident copy, a
  buffer is not handed out again until at least `n_buffers` further reads have
  happened -- many block-compute windows later. The DMA stream is ordered, so
  by then the earlier copy has consumed the buffer.

Optional persistent cache: if the `.bin` already exists with the exact size,
the expensive pack is skipped and only the in-RAM original weights are freed.
Set `rebuild_cache=True` to force a repack (e.g. after switching base models).
"""
from __future__ import annotations

import gc
import logging
import os
import sys
import time
from typing import Any, Optional

import numpy as np
import torch
import torch.nn as nn

from .cache_views import CacheViews
from .ring_streamer import (
    StrataRingModuleList,
    _get_parent_and_leaf,
    _pack_entry_into_slab,
    inspect_homogeneous_module_list,
)

logger = logging.getLogger("ComfyUI-Z-L3-Disk")


class DiskBackedSlabs:
    """List-like host slab store backed by a contiguous disk file.

    ``__getitem__(idx)`` returns a pinned uint8 tensor of ``slab_bytes`` holding
    block ``idx``'s packed weights. Buffers rotate so an in-flight async H2D
    copy never reads a buffer that is being overwritten.
    """

    def __init__(
        self,
        cache_path: str,
        n_layers: int,
        slab_bytes: int,
        n_buffers: int = 4,
    ):
        self.cache_path = cache_path
        self._n_layers = int(n_layers)
        self._slab_bytes = int(slab_bytes)
        self._n_buffers = max(3, int(n_buffers))

        self._file = open(cache_path, "rb", buffering=0)
        # Pinned pool: one buffer per in-flight read. Round-robin guarantees a
        # buffer is not reused until n_buffers later reads.
        self._buffers: list[torch.Tensor] = [
            torch.empty(self._slab_bytes, dtype=torch.uint8, pin_memory=True)
            for _ in range(self._n_buffers)
        ]
        self._rr = 0
        self.read_count = 0
        self.read_bytes = 0
        self.cache_views = CacheViews(cache_path, self._n_layers * self._slab_bytes)

    # ---- list protocol -------------------------------------------------
    def __len__(self) -> int:
        return self._n_layers

    def __bool__(self) -> bool:
        return self._n_layers > 0

    def __getitem__(self, idx: int) -> torch.Tensor:
        if isinstance(idx, slice):
            return [self[i] for i in range(*idx.indices(self._n_layers))]
        if idx < 0:
            idx += self._n_layers
        if not (0 <= idx < self._n_layers):
            raise IndexError(idx)
        buf = self._buffers[self._rr % self._n_buffers]
        self._rr += 1
        off = idx * self._slab_bytes
        self._file.seek(off)
        view = buf.numpy().view(np.uint8)
        got = self._file.readinto(view)
        if got != self._slab_bytes:
            # The file is truncated or corrupt: fail loudly instead of
            # silently sampling zero weights.
            raise RuntimeError(
                f"[L3-Disk] short slab read at block {idx}: "
                f"got {got} / {self._slab_bytes} bytes from {self.cache_path}"
            )
        self.read_count += 1
        self.read_bytes += got
        return buf

    def __iter__(self):
        # Zero-copy mmap slices: _save_to_state_dict() may keep these views,
        # so they must NOT come from the rotating pinned pool.
        for i in range(self._n_layers):
            start = i * self._slab_bytes
            yield self.cache_views.window(start, self._slab_bytes)

    # ---- lifecycle -----------------------------------------------------
    def stats(self) -> dict[str, Any]:
        return {
            "disk_reads": self.read_count,
            "disk_gb": self.read_bytes / (1024 ** 3),
            "pool_slabs": self._n_buffers,
            "pool_mb": self._n_buffers * self._slab_bytes / (1024 ** 2),
        }

    def reset_stats(self) -> None:
        self.read_count = 0
        self.read_bytes = 0

    def close(self) -> None:
        try:
            self._file.close()
        except Exception:
            pass
        self.cache_views = None
        self._buffers = []

    @property
    def pinned(self) -> bool:
        return bool(self._buffers) and all(b.is_pinned() for b in self._buffers)

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


def pack_blocks_to_disk(
    orig_blocks: nn.ModuleList,
    entries: list[Any],
    slab_bytes: int,
    cache_path: str,
    rebuild: bool = False,
    log_every: int = 10,
) -> DiskBackedSlabs:
    """Pack all blocks into a contiguous disk file and free original weights.

    Peak host RAM during packing is a single slab (plus one temporary tensor
    per copied entry), NOT the full model. Identical bit layout to
    `StrataRingModuleList`'s pinned pack, so the GPU ring can consume it as-is.
    """
    n_layers = len(orig_blocks)
    expected = n_layers * slab_bytes
    os.makedirs(os.path.dirname(os.path.abspath(cache_path)) or ".", exist_ok=True)

    use_existing = (
        (not rebuild)
        and os.path.isfile(cache_path)
        and os.path.getsize(cache_path) == expected
    )
    t0 = time.perf_counter()

    if not use_existing:
        # Write to a temp file then atomically rename so an interrupted pack
        # never leaves a half-sized cache that looks valid next run.
        tmp_path = cache_path + ".packing"
        with open(tmp_path, "wb", buffering=0) as f:
            f.truncate(expected)
            staging = torch.empty(slab_bytes, dtype=torch.uint8, pin_memory=False)
            for i in range(n_layers):
                blk = orig_blocks[i]
                p_map = dict(blk.named_parameters())
                b_map = dict(blk.named_buffers())
                staging.zero_()
                for e in entries:
                    src = p_map[e.name].data if e.is_param else b_map[e.name]
                    _pack_entry_into_slab(staging, src, e)
                    del src
                    # Free each original weight immediately: peak RAM stays ~1 slab
                    # above whatever ComfyUI already loaded, instead of 1x model.
                    parent, leaf = _get_parent_and_leaf(blk, e.name)
                    empty = torch.empty(0, dtype=e.dtype)
                    if e.is_param:
                        setattr(parent, leaf, nn.Parameter(empty, requires_grad=False))
                    else:
                        parent._buffers[leaf] = empty
                f.seek(i * slab_bytes)
                f.write(staging.numpy().view(np.uint8))
                p_map.clear()
                b_map.clear()
                if (i + 1) % log_every == 0 or i == n_layers - 1:
                    gc.collect()
                    logger.info(
                        "[L3-Disk] packed %d/%d blocks (%.1f GB)",
                        i + 1, n_layers, ((i + 1) * slab_bytes) / (1024 ** 3),
                    )
            del staging
        os.replace(tmp_path, cache_path)
        pack_s = time.perf_counter() - t0
        action = f"packed {n_layers} blocks to {expected / (1024 ** 3):.2f} GB in {pack_s:.1f}s"
    else:
        # Cache hit: weights are still live in RAM, so free them here (same
        # block-by-block path) to reclaim the host memory.
        for i in range(n_layers):
            blk = orig_blocks[i]
            p_map = dict(blk.named_parameters())
            b_map = dict(blk.named_buffers())
            for e in entries:
                parent, leaf = _get_parent_and_leaf(blk, e.name)
                empty = torch.empty(0, dtype=e.dtype)
                if e.is_param:
                    setattr(parent, leaf, nn.Parameter(empty, requires_grad=False))
                else:
                    parent._buffers[leaf] = empty
            p_map.clear()
            b_map.clear()
            if (i + 1) % log_every == 0:
                gc.collect()
        gc.collect()
        pack_s = time.perf_counter() - t0
        action = f"reused disk cache ({expected / (1024 ** 3):.2f} GB), freed RAM weights in {pack_s:.1f}s"

    store = DiskBackedSlabs(cache_path, n_layers, slab_bytes)
    store.pack_s = pack_s
    store.action = action
    return store


class DiskRingModuleList(StrataRingModuleList):
    """StrataRingModuleList whose host slabs are disk-backed.

    Everything below the host slab layer (GPU ping-pong ring, interleaved
    resident blocks, async DMA, LoRA slot patching, cross-step lookahead,
    bit-exact activation savers) is inherited unchanged.
    """

    def __init__(
        self,
        orig_blocks: nn.ModuleList,
        cache_path: str,
        device="cuda",
        enable_timing: bool = True,
        n_buffers: int = 4,
        rebuild_cache: bool = False,
    ):
        spec = inspect_homogeneous_module_list(orig_blocks, min_blocks=2, min_total_bytes=0)
        if spec is None:
            raise TypeError("orig_blocks is not a homogeneous ModuleList")
        entries, slab_bytes, _total = spec

        # Pack to disk + free original weights BEFORE handing the emptied shells
        # to the parent constructor (which would otherwise re-pack zero weights).
        store = pack_blocks_to_disk(
            orig_blocks, entries, slab_bytes, cache_path, rebuild=rebuild_cache
        )
        self._disk_store = store

        # Parent __init__ sees host_slabs != None: it skips its own RAM packing
        # but still strips aimdo C-pointers, builds the blueprint shell and
        # initializes the GPU ring state.
        super().__init__(
            orig_blocks,
            device=device,
            enable_timing=enable_timing,
            host_slabs=store,
            n_buffers=n_buffers,
            precomputed_spec=spec,
        )

    def disk_stats(self) -> dict[str, Any]:
        st = dict(self._disk_store.stats())
        st["action"] = getattr(self._disk_store, "action", "")
        st["pack_s"] = getattr(self._disk_store, "pack_s", 0.0)
        return st

    def reset_stats(self) -> None:
        super().reset_stats()
        self._disk_store.reset_stats()

    def release_all(self) -> None:
        super().release_all()
        self._disk_store.close()
