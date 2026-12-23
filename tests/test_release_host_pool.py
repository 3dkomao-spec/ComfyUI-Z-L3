"""ON_DETACH cleanup must release pinned L3 pool slabs together with L2 cache."""
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace as NS
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
tier = import_module("ComfyUI-Z-L3.tiered_streamer")
node = import_module("ComfyUI-Z-L3.tiered_nodes")

SLAB = 1 << 20
N = 8


def make_store(tmp_path, name, l2_slabs, n_buffers=3):
    path = tmp_path / f"{name}.bin"
    with open(path, "wb") as fh:
        for i in range(N):
            fh.write(bytes([i]) * SLAB)
    budget_gb = l2_slabs * SLAB / (1024 ** 3)
    return tier.TieredSlabs(str(path), N, SLAB, ram_cache_gb=budget_gb, n_buffers=n_buffers)


def test_release_pool_keeps_l2_and_rebuilds_lazily(tmp_path):
    store = make_store(tmp_path, "lazy", 3)
    try:
        assert len(store._cache) == 3 and len(store._buffers) == 3
        before = bytes(store[N - 1].numpy())
        assert before == bytes([N - 1]) * SLAB

        assert store.release_host_pool() == 3
        assert store._buffers == [] and store._free_bufs == [] and store._in_flight == []
        assert store._host_fences == {} and store._pool_ready is False
        assert len(store._cache) == 3  # L2 untouched by pool release

        # The same store stays usable: the pool is rebuilt on demand.
        again = bytes(store[N - 1].numpy())
        assert again == before and len(store._buffers) == 3 and store._pool_ready is True
        assert store.release_host_pool() == 3
        assert store.release_host_pool() == 0
    finally:
        store.close()


def test_detach_clears_vram_helper_l2_and_pool(tmp_path, monkeypatch):
    monkeypatch.delenv("L3_KEEP_L2_ON_CLEANUP", raising=False)
    store = make_store(tmp_path, "detach", 3)
    try:
        ring = NS(slab_bytes=SLAB, _tiered_store=store)
        released = node._free_l2_on_detach(ring)
        assert released == 6  # 3 L2 + 3 L3 pool
        assert store._cache == {} and store._buffers == [] and not store._pool_ready
        assert store._allocations == {}  # every pinned owner unregistered + freed
        assert store._host_fences == {} and store._prefetch == {}
        assert store._free_bufs == [] and store._in_flight == []
        assert node._free_l2_on_detach(ring) == 0
    finally:
        store.close()


def test_detach_releases_pool_without_l2_cache(tmp_path, monkeypatch):
    monkeypatch.delenv("L3_KEEP_L2_ON_CLEANUP", raising=False)
    store = make_store(tmp_path, "nol2", 0)
    try:
        assert store._cache == {} and len(store._buffers) == 3
        ring = NS(slab_bytes=SLAB, _tiered_store=store)
        assert node._free_l2_on_detach(ring) == 3
        assert store._buffers == []
        # Still usable after cleanup via lazy rebuild.
        assert bytes(store[0].numpy()) == bytes([0]) * SLAB
        assert len(store._buffers) == 3
    finally:
        store.close()


def test_keep_l2_env_retains_cache_and_pool(tmp_path, monkeypatch):
    monkeypatch.setenv("L3_KEEP_L2_ON_CLEANUP", "1")
    store = make_store(tmp_path, "keep", 3)
    try:
        ring = NS(slab_bytes=SLAB, _tiered_store=store)
        assert node._free_l2_on_detach(ring) == 0
        assert len(store._cache) == 3 and len(store._buffers) == 3
    finally:
        store.close()


def test_close_after_pool_release(tmp_path):
    store = make_store(tmp_path, "close", 2)
    store.release_host_pool()
    store.close()
    assert store._buffers == [] and store._cache == {}
