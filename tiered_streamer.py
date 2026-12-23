# Contains code derived from ComfyUI-StrataRing (Copyright 2026 Alexey Volkov),
# licensed under the Apache License, Version 2.0. Modified by ComfyUI-Z-L3
# contributors for three-tier (VRAM/RAM/disk) offload and dynamic scheduling.
# See LICENSE and NOTICE for attribution details.
"""Three-tier (VRAM / pinned RAM / disk) block slab store for ComfyUI-Z-L3.

Design goal (per user): keep the model as close to the GPU as the safe budget
allows, spill only the overflow to RAM, and only the RAM overflow to disk.

Tier roles
----------
* L1 VRAM  -- handled by the inherited `ensure_gpu_ready(cache_vram_gb=-1)`:
  after reserving a safe headroom for activations/attention/VAE, every block
  that fits in the spare VRAM is made GPU-resident (interleaved). This is the
  "smart" 90%-ish usage: high, but never at the cost of an OOM.
* L2 pinned RAM -- `TieredSlabs` keeps up to `ram_cache_gb` of block slabs in a
  pool of persistent pinned buffers. A hit here is served to the GPU ring
  with ZERO disk I/O (just the normal async H2D DMA).
* L3 disk -- blocks that did not fit in L2 are read from the contiguous `.bin`
  cache on demand into the rotating buffer set, then forwarded to the GPU ring.

The packed `.bin` cache is written once keyed by the base-model name and is
reused on every later run (`rebuild_cache=False`), so disk I/O only happens
for the L3 spill portion -- and repeatedly for the same blocks across steps.
LoRA patches are NOT baked into the cache: they are applied as GPU-side layer
patches at run time, so the same cache works for any LoRA stacked downstream.
"""
from __future__ import annotations

import gc
import logging
import os
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Optional

import numpy as np
import torch
import torch.nn as nn

from .disk_streamer import pack_blocks_to_disk
from .win32_pinned import alloc_pinned_slab
from .prefetch_policy import PrefetchPolicy
from .cache_views import CacheViews
from .ring_streamer import (
    StrataRingModuleList,
    _pack_entry_into_slab,
    _get_parent_and_leaf,
    inspect_homogeneous_module_list,
)

logger = logging.getLogger("ComfyUI-Z-L3-Tiered")


def _available_ram_bytes() -> int:
    """Best-effort currently-available host RAM, in bytes."""
    try:
        import psutil
        return int(psutil.virtual_memory().available)
    except Exception:
        pass
    try:
        # Linux: MemAvailable
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except Exception:
        pass
    return 0


class TieredSlabs:
    """List-like host slab store with a pinned-RAM cache in front of disk.

    ``__getitem__(idx)`` returns a pinned uint8 tensor of ``slab_bytes`` for
    block ``idx``. The first ``n_cached`` blocks (those that fit the RAM cache
    budget) are served from persistent pinned buffers (L2). The rest are read
    from the disk file into a rotating small buffer set (L3).

    Both L2 and L3 tensors are pinned and are only ever read (never rewritten
    in place while an async H2D copy may be in flight):
      * L2 buffers are written ONCE at construction and never touched again.
      * L3 buffers rotate, with a per-buffer DMA fence before each rewrite.
    """

    def __init__(
        self,
        cache_path: str,
        n_layers: int,
        slab_bytes: int,
        ram_cache_gb: float = 0.0,
        n_buffers: int = 4,
    ):
        self.cache_path = cache_path
        self._n_layers = int(n_layers)
        self._slab_bytes = int(slab_bytes)
        self._n_buffers = max(3, int(n_buffers))

        self._file = open(cache_path, "rb", buffering=0)

        # Decide how many slabs can be pinned-resident in RAM (L2).
        if ram_cache_gb and ram_cache_gb > 0:
            budget = int(ram_cache_gb * (1024 ** 3))
        else:
            budget = 0
        self._n_cached = max(0, min(self._n_layers, budget // self._slab_bytes))

        # Host slabs are allocated ADAPTIVELY to whatever the machine can give:
        #   * try pin_memory=True (true hardware DMA, best speed);
        #   * if page-lock fails -- e.g. Windows locked-page quota on a large
        #     slab -- fall back to pageable RAM (results stay bit-exact, only
        #     DMA/compute overlap is lost);
        #   * if even pageable allocation fails, reduce the L2 cache count and
        #     L3 pool size rather than aborting the whole model.
        # Nothing here is tied to a particular model size or dtype. There is no
        # fixed 36 GB / int8 assumption -- slab_bytes, n_layers and the budgets
        # are all discovered from the model at runtime.
        self._pin_available = True
        self._pin_logged = False
        self._allocations: dict[int, Any] = {}

        # Asynchronous read-ahead for L3 slabs. A single worker keeps disk I/O
        # off the sampling thread; only one slab is prefetched at a time so the
        # extra memory cost stays inside the existing n_buffers pool.
        self._io_lock = threading.Lock()
        self._disk_read_s = 0.0
        self._disk_wait_s = 0.0
        self._prefetch_policy = PrefetchPolicy()
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="L3-prefetch"
        )
        self._prefetch: dict[int, tuple[int, Future]] = {}
        self._next_order: dict[int, int] = {}
        self._free_bufs: list[int] = []
        self._in_flight: list[int] = []

        self._cache: dict[int, torch.Tensor] = {}
        target_cached = self._n_cached
        for i in range(target_cached):
            buf = self._alloc_slab()
            if buf is None:
                # Cannot hold any more slabs in RAM: shrink the L2 cache to
                # what actually fits and let the rest spill to disk.
                logger.warning(
                    "[L3] RAM cache can only hold %d/%d slabs on this machine; "
                    "remaining blocks will stream from disk.",
                    i, target_cached,
                )
                break
            off = i * self._slab_bytes
            self._file.seek(off)
            view = buf.numpy().view(np.uint8)
            got = self._file.readinto(view)
            if got != self._slab_bytes:
                raise RuntimeError(
                    f"[L3] short slab read at block {i} while filling RAM cache: "
                    f"got {got}/{self._slab_bytes} bytes from {cache_path}"
                )
            self._cache[i] = buf
        self._n_cached = len(self._cache)  # actual, may be < target

        # L3 rotating buffers for disk spill (only used when RAM cache misses).
        self._n_spill = self._n_layers - self._n_cached
        self._buffers: list[torch.Tensor] = []
        self._host_fences: dict[int, Any] = {}
        self._pool_warned = False
        self._pool_ready = False
        self._free_bufs: list[int] = []
        self._in_flight: list[int] = []
        self._alloc_pool()

        self._disk_reads = 0
        self._disk_bytes = 0
        self._ram_hits = 0
        self.cache_views = CacheViews(cache_path, self._n_layers * self._slab_bytes)

    def configure_cache_indices(self, cache_indices) -> int:
        """Re-plan which block indices are RAM-cached (L2) at run time.

        Called by the unified tier allocator after real VRAM/RAM usage is known.
        ``__getitem__`` already looks up ``_cache`` by key, so any index set is
        supported -- no contiguous-prefix assumption. Indices NOT in the set are
        served from the disk rotating pool (L3). Pin failures degrade gracefully
        via ``_alloc_slab``; L2 blocks that cannot be pinned stay on disk instead
        of aborting the run.

        Args:
            cache_indices: iterable of block indices to keep resident in RAM.

        Returns:
            The number of slabs actually cached after reconfiguration.
        """
        target = {int(i) for i in cache_indices}
        target = {i for i in target if 0 <= i < self._n_layers}
        # Keep the existing cache and read-ahead when the plan is unchanged.
        # Compare against actual allocations, since allocation can fail.
        if target == self._cache.keys():
            return len(self._cache)
        self.clear_prefetch()
        # Release buffers no longer needed in the cache. VirtualAlloc-backed
        # slabs need an explicit unregister + VirtualFree, not just GC.
        for idx in list(self._cache.keys()):
            if idx not in target:
                self._free_slab(self._cache.pop(idx))
        # Add newly requested indices, reading each slab once from disk.
        for idx in sorted(target):
            if idx in self._cache:
                continue
            buf = self._alloc_slab()
            if buf is None:
                logger.warning(
                    "[L3] RAM cache re-plan: can only hold %d of %d requested "
                    "slabs on this machine; the rest stream from disk.",
                    len(self._cache), len(target),
                )
                break
            off = idx * self._slab_bytes
            self._file.seek(off)
            got = self._file.readinto(buf.numpy().view(np.uint8))
            if got != self._slab_bytes:
                raise RuntimeError(
                    f"[L3] short slab read at block {idx} during cache re-plan: "
                    f"got {got}/{self._slab_bytes} bytes from {self.cache_path}"
                )
            self._cache[idx] = buf
        self._n_cached = len(self._cache)
        self._n_spill = self._n_layers - self._n_cached
        return self._n_cached

    def _alloc_slab(self) -> Optional[torch.Tensor]:
        """Allocate one host slab, adapting to page-lock / RAM availability.

        Returns a uint8 tensor of ``slab_bytes`` (pinned when possible), or
        ``None`` when the machine cannot allocate even pageable RAM. Never tied
        to a specific model -- the size comes from the discovered slab geometry.
        """
        if self._pin_available:
            tensor, owner = alloc_pinned_slab(self._slab_bytes)
            if tensor is not None:
                if owner is not None:
                    self._allocations[id(tensor)] = owner
                return tensor
            self._pin_available = False
            if not self._pin_logged:
                logger.warning(
                    "[L3] pinned host allocation failed; falling back to "
                    "pageable RAM for remaining slabs. Results stay "
                    "bit-exact, DMA/compute overlap is disabled."
                )
                self._pin_logged = True
        try:
            return torch.empty(self._slab_bytes, dtype=torch.uint8)
        except (RuntimeError, OSError) as exc:
            logger.warning("[L3] pageable host allocation failed (%s).", exc)
            return None

    def _free_slab(self, tensor: torch.Tensor) -> None:
        """Release a host slab, including its VirtualAlloc / CUDA registration."""
        owner = self._allocations.pop(id(tensor), None)
        if owner is not None:
            try:
                owner.release()
            except Exception:
                pass

    def _alloc_pool(self) -> None:
        """Allocate the pinned L3 streaming pool (best effort, may stay empty)."""
        self._buffers = []
        pool_n = self._n_buffers if self._n_spill else 0
        for _ in range(pool_n):
            buf = self._alloc_slab()
            if buf is None:
                # Need at least one buffer to stream from disk. If none can be
                # allocated we still keep going with an empty pool and report
                # it, instead of crashing the model.
                break
            self._buffers.append(buf)
        if self._n_spill and pool_n and not self._buffers and not self._pool_warned:
            self._pool_warned = True
            logger.warning(
                "[L3] could not allocate any host slab for disk streaming on "
                "this machine; disk tier will be unavailable.",
            )
        self._host_fences = {id(buf): None for buf in self._buffers}
        self._free_bufs = list(range(len(self._buffers)))
        self._in_flight = []
        self._rr = 0
        self._pool_ready = True

    def _ensure_pool(self) -> None:
        if not self._pool_ready:
            self._alloc_pool()

    def release_host_pool(self) -> int:
        """Release pinned L3 streaming buffers while keeping the disk file open.

        Called from ComfyUI's global cleanup (ON_DETACH) together with the L2
        cache eviction, so every pinned host slab (L2 + L3 pool) returns to the
        OS at cleanup time instead of waiting for the store to be collected.
        The pool is rebuilt lazily if the same store is used again.
        """
        self.clear_prefetch()
        for event in self._host_fences.values():
            if event is not None:
                try:
                    event.synchronize()
                except Exception:
                    pass
        released = len(self._buffers)
        for buf in self._buffers:
            self._free_slab(buf)
        self._buffers = []
        self._host_fences = {}
        self._free_bufs = []
        self._in_flight = []
        self._rr = 0
        self._pool_ready = False
        return released

    def release_host_memory(self) -> int:
        """Release every pinned host slab: the L2 cache and the L3 pool.

        The disk file stays open so the store remains reusable; the L3 pool is
        rebuilt lazily on the next disk-backed block access.
        """
        cached = len(self._cache)
        if cached:
            self.configure_cache_indices([])
        return cached + self.release_host_pool()

    def clear_prefetch(self) -> None:
        """Drop pending L3 read-ahead tasks before re-planning the cache."""
        for _idx, (buf_i, fut) in list(self._prefetch.items()):
            try:
                if not fut.cancel():
                    fut.result()
            except Exception:
                pass
            if buf_i not in self._free_bufs and buf_i not in self._in_flight:
                self._free_bufs.append(buf_i)
        self._prefetch.clear()

    def set_lookahead(self, order) -> None:
        """Teach the store the ring's stream order so read-ahead follows it."""
        order = [int(i) for i in (order or [])]
        self._next_order = {
            idx: order[(k + 1) % len(order)] for k, idx in enumerate(order)
        } if order else {}

    def record_host_copy(self, source, stream):
        # Slot events are re-recorded independently of host buffer rotation.
        key = id(source)
        if key not in self._host_fences:
            return
        event = self._host_fences[key]
        if event is None:
            event = self._host_fences[key] = torch.cuda.Event()
        event.record(stream)

    def _read_into(self, buf: torch.Tensor, idx: int) -> float:
        # Wait in the reader (normally the worker), outside the file lock.
        event = self._host_fences.get(id(buf))
        if event is not None and not event.query():
            event.synchronize()
        off = idx * self._slab_bytes
        view = buf.numpy().view(np.uint8)
        with self._io_lock:
            started = time.perf_counter()
            self._file.seek(off)
            got = self._file.readinto(view)
            elapsed = time.perf_counter() - started
            self._disk_read_s += elapsed
        if got != self._slab_bytes:
            raise RuntimeError(
                f"[L3] short slab read at block {idx}: "
                f"got {got}/{self._slab_bytes} bytes from {self.cache_path}"
            )
        return elapsed * 1000.0

    def _acquire_buf(self) -> int:
        if not self._free_bufs and self._in_flight:
            self._free_bufs.append(self._in_flight.pop(0))
        if not self._free_bufs:
            return self._rr % max(1, len(self._buffers))
        buf_i = self._free_bufs.pop(0)
        self._rr = max(self._rr, buf_i + 1)
        return buf_i

    def _hand_out(self, buf_i: int) -> None:
        self._in_flight.append(buf_i)
        # Rotation selects a candidate. Only its DMA fence authorizes a rewrite.
        if len(self._in_flight) > len(self._buffers):
            recycled = self._in_flight.pop(0)
            if recycled not in self._free_bufs:
                self._free_bufs.append(recycled)

    def _schedule_prefetch(self, idx: int) -> None:
        if not self._prefetch_policy.depth or self._prefetch or len(self._buffers) < 2:
            return
        nxt = self._next_order.get(idx, idx + 1)
        if nxt < 0 or nxt >= self._n_layers or nxt in self._cache:
            return
        buf_i = self._acquire_buf()
        fut = self._executor.submit(self._read_into, self._buffers[buf_i], nxt)
        self._prefetch[nxt] = (buf_i, fut)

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

        cached = self._cache.get(idx)
        if cached is not None:
            self._ram_hits += 1
            return cached

        off = idx * self._slab_bytes
        # If no host slab could be allocated at all, fall back to a private
        # mmap view (zero-copy, pageable). Correctness is preserved; only the
        # DMA overlap is lost. This keeps ANY model runnable on ANY machine.
        # The pool may have been released by cleanup and is rebuilt here.
        self._ensure_pool()
        if not self._buffers:
            self._disk_reads += 1
            self._disk_bytes += self._slab_bytes
            return self.cache_views.window(off, self._slab_bytes)

        pending = self._prefetch.pop(idx, None)
        if pending is not None:
            buf_i, fut = pending
            started = time.perf_counter()
            try:
                read_ms = fut.result()
            except Exception:
                read_ms = self._read_into(self._buffers[buf_i], idx)
            finally:
                self._disk_wait_s += time.perf_counter() - started
            buf = self._buffers[buf_i]
        else:
            buf_i = self._acquire_buf()
            buf = self._buffers[buf_i]
            started = time.perf_counter()
            try:
                read_ms = self._read_into(buf, idx)
            finally:
                self._disk_wait_s += time.perf_counter() - started
        self._prefetch_policy.observe(read_ms)
        self._hand_out(buf_i)
        self._disk_reads += 1
        self._disk_bytes += self._slab_bytes
        self._schedule_prefetch(idx)
        return buf

    def __iter__(self):
        for i in range(self._n_layers):
            start = i * self._slab_bytes
            yield self.cache_views.window(start, self._slab_bytes)

    # ---- lifecycle -----------------------------------------------------
    def stats(self) -> dict[str, Any]:
        per_step = max(1, self._n_layers)
        return {
            "disk_reads": self._disk_reads,
            "disk_gb": self._disk_bytes / (1024 ** 3),
            "ram_cached_slabs": self._n_cached,
            "ram_cache_gb": self._n_cached * self._slab_bytes / (1024 ** 3),
            "spill_slabs": self._n_spill,
            "pool_slabs": len(self._buffers),
            "pool_mb": len(self._buffers) * self._slab_bytes / (1024 ** 2),
            "ram_hits": self._ram_hits,
            "disk_read_ms": self._disk_read_s * 1000.0,
            "disk_wait_ms": self._disk_wait_s * 1000.0,
            "prefetch_depth": self._prefetch_policy.depth,
        }

    def reset_stats(self) -> None:
        with self._io_lock:
            self._disk_read_s = 0.0
        self._disk_wait_s = 0.0
        self._disk_reads = 0
        self._disk_bytes = 0
        self._ram_hits = 0

    def close(self) -> None:
        self.clear_prefetch()
        try:
            self._executor.shutdown(wait=True, cancel_futures=True)
        except Exception:
            pass
        for event in self._host_fences.values():
            if event is not None:
                event.synchronize()
        for tensor in list(self._cache.values()) + list(self._buffers):
            self._free_slab(tensor)
        try:
            self._file.close()
        except Exception:
            pass
        self.cache_views = None
        self._cache = {}
        self._buffers = []
        self._pool_ready = False

    @property
    def pinned(self) -> bool:
        tensors = list(self._cache.values()) + self._buffers
        return bool(tensors) and all(t.is_pinned() for t in tensors)

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


class TieredRingModuleList(StrataRingModuleList):
    """StrataRingModuleList backed by a VRAM/RAM/disk tiered slab store."""

    def __init__(
        self,
        orig_blocks: nn.ModuleList,
        cache_path: str,
        device="cuda",
        enable_timing: bool = True,
        ram_cache_gb: float = 0.0,
        n_buffers: int = 4,
        rebuild_cache: bool = False,
    ):
        spec = inspect_homogeneous_module_list(orig_blocks, min_blocks=2, min_total_bytes=0)
        if spec is None:
            raise TypeError("orig_blocks is not a homogeneous ModuleList")
        entries, slab_bytes, _total = spec

        # Pack to disk + free original weights BEFORE parent init.
        store_disk = pack_blocks_to_disk(
            orig_blocks, entries, slab_bytes, cache_path, rebuild=rebuild_cache
        )
        n_layers = len(orig_blocks)
        store = TieredSlabs(
            cache_path, n_layers, slab_bytes,
            ram_cache_gb=float(ram_cache_gb),
            n_buffers=int(n_buffers),
        )
        store.pack_s = getattr(store_disk, "pack_s", 0.0)
        store.action = getattr(store_disk, "action", "")
        # Close the pack-phase store handle (its own file handle + mmap);
        # TieredSlabs opens its own independent handle.
        store_disk.close()
        self._tiered_store = store
        self._disk_store = store  # alias for shared stats helpers

        super().__init__(
            orig_blocks,
            device=device,
            enable_timing=enable_timing,
            host_slabs=store,
            n_buffers=n_buffers,
            precomputed_spec=spec,
        )

    def tiered_stats(self) -> dict[str, Any]:
        st = dict(self._tiered_store.stats())
        st["action"] = getattr(self._tiered_store, "action", "")
        st["pack_s"] = getattr(self._tiered_store, "pack_s", 0.0)
        return st

    def reset_stats(self) -> None:
        super().reset_stats()
        self._tiered_store.reset_stats()

    def release_all(self) -> None:
        super().release_all()
        self._tiered_store.close()
