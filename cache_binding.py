"""Reconfigure an already packed model without using its empty weight shells."""
import os
import tempfile
from contextlib import ExitStack
from .tiered_streamer import TieredSlabs, TieredRingModuleList
from .disk_streamer import pack_blocks_to_disk
from .ring_streamer import inspect_homogeneous_module_list


def binding(path, buffers, budget):
    return (os.path.normcase(os.path.abspath(path)), max(3, int(buffers)), max(0.0, float(budget)))


def _pack_original(loader, dm, attr, ring, target):
    fresh = loader[0](*loader[1])
    if len(loader) > 2:
        fresh = fresh[loader[2]]
    other = fresh.model.diffusion_model
    blocks = getattr(other, attr, None)
    if other is dm or type(other) is not type(dm) or blocks is None or isinstance(blocks, TieredRingModuleList):
        raise RuntimeError("[L3] Loader did not return a fresh compatible model.")
    spec = inspect_homogeneous_module_list(blocks, min_blocks=2, min_total_bytes=0)
    if not spec or len(blocks) != len(ring) or spec[1] != ring.slab_bytes or spec[0] != ring._entries:
        raise RuntimeError("[L3] Reloaded model layout changed. Reload the workflow.")
    packed = pack_blocks_to_disk(blocks, spec[0], spec[1], target, rebuild=True)
    packed.close()


def rebind(dm, attr, ring, path, buffers, budget, rebuild, loader):
    old = ring._tiered_store
    prior = getattr(ring, "_l3_binding", None)
    wanted = binding(path, buffers, budget)
    expected = len(ring)*ring.slab_bytes
    exists = os.path.isfile(path)
    if not rebuild and exists and os.path.getsize(path) != expected:
        raise RuntimeError("[L3] Incompatible cache length. Check the model or explicitly rebuild.")
    if not rebuild and prior == wanted and exists and not old._file.closed:
        return
    if prior is None:
        raise RuntimeError("[L3] Unknown cache binding. Reload the base model.")
    if (rebuild or not exists) and not loader:
        raise RuntimeError("[L3] Original weights required. Reload the base model before rebuilding this cache.")

    def install(filename, config, action):
        store = TieredSlabs(filename, len(ring), ring.slab_bytes,
                            ram_cache_gb=config[2], n_buffers=config[1])
        store.action = action
        store.pack_s = 0.0
        ring._tiered_store = ring._host_slabs = ring._disk_store = store
        ring.is_pinned_dma = store.pinned
        ring._l3_binding = config

    ring.release_gpu()
    old.clear_prefetch()
    previous_keys = sorted(old._cache)
    with ExitStack() as stack:
        staged = None
        if rebuild or not exists:
            tmp = stack.enter_context(tempfile.TemporaryDirectory(dir=os.path.dirname(path)))
            staged = os.path.join(tmp, "fresh.bin")
            old.configure_cache_indices([])
            try:
                _pack_original(loader, dm, attr, ring, staged)
            except BaseException:
                old.configure_cache_indices(previous_keys)
                raise
        # Close the old descriptors before Windows replaces a file. If another
        # consumer still maps it, replacement fails and we reopen the old cache.
        previous_path = old.cache_path
        old.close()
        try:
            if staged:
                os.replace(staged, path)
            install(path, wanted, "rebuilt" if staged else "rebound")
        except BaseException:
            install(previous_path, prior, "reopened")
            ring._tiered_store.configure_cache_indices(previous_keys)
            raise
