"""Sibling LoRA branches and repeated prompts must not share or accumulate patches."""
from importlib import import_module
from pathlib import Path
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
node = import_module("ComfyUI-Z-L3.tiered_nodes")

ATTRS = ("blocks",)


def patch(patcher, tag):
    key = f"diffusion_model.blocks.0.fc1.weight"
    patcher.patches.setdefault(key, []).append((1.0, tag, 1.0, None, None))


def make_patcher(uuid, *tags):
    p = NS(patches_uuid=uuid, patches={})
    for t in tags:
        patch(p, t)
    return p


def test_sibling_branches_stay_isolated_across_runs():
    base = {"diffusion_model.blocks.0.norm.weight": [("base",)]}
    sets = {}
    low = make_patcher("low", "filmfeel_0.6")
    high = make_patcher("high", "filmfeel_0.4", "sweetsmile_1.0")

    k_low, p_low = node._collect_ring_patches(low, ATTRS, base, sets)
    assert k_low == "low"
    # base + own patch only; branch patches were popped from the patcher
    assert p_low["diffusion_model.blocks.0.norm.weight"] == [("base",)]
    assert p_low["diffusion_model.blocks.0.fc1.weight"] == [(1.0, "filmfeel_0.6", 1.0, None, None)]
    assert low.patches == {}

    k_high, p_high = node._collect_ring_patches(high, ATTRS, base, sets)
    assert k_high == "high" and "filmfeel_0.6" not in str(p_high)
    assert [x[1] for x in p_high["diffusion_model.blocks.0.fc1.weight"]] == ["filmfeel_0.4", "sweetsmile_1.0"]

    # Second prompt: both patchers now carry no raw patches and must reuse their own set.
    for _ in range(3):
        _, again_low = node._collect_ring_patches(low, ATTRS, base, sets)
        _, again_high = node._collect_ring_patches(high, ATTRS, base, sets)
        assert [x[1] for x in again_low["diffusion_model.blocks.0.fc1.weight"]] == ["filmfeel_0.6"]
        assert [x[1] for x in again_high["diffusion_model.blocks.0.fc1.weight"]] == ["filmfeel_0.4", "sweetsmile_1.0"]
    assert len(sets) == 2


def make_parented(uuid, parent, *tags):
    p = NS(patches_uuid=uuid, patches={}, parent=parent)
    # ModelPatcher.clone copies the parent's still-unpopped patches shallowly.
    for k, v in getattr(parent, "patches", {}).items():
        p.patches[k] = list(v)
    for t in tags:
        patch(p, t)
    return p


def tags_of(active):
    return [x[1] for x in active["diffusion_model.blocks.0.fc1.weight"]]


def test_five_stacked_lora_chain_in_exact_order():
    base = {"diffusion_model.blocks.0.norm.weight": [("base",)]}
    sets = {}
    parent = NS(patches_uuid="root", patches={}, parent=None)
    p = parent
    for i in range(1, 6):
        p = make_parented(f"step{i}", p, f"lora{i}")
    # Resolve only the final chain end, like ComfyUI pre-run on the sampler model.
    key, active = node._collect_ring_patches(p, ATTRS, base, sets)
    assert key == "step5"
    assert tags_of(active) == [f"lora{i}" for i in range(1, 6)]
    assert active["diffusion_model.blocks.0.norm.weight"] == [("base",)]
    # Re-running the same prompt must not duplicate any of the five.
    for _ in range(3):
        _, again = node._collect_ring_patches(p, ATTRS, base, sets)
        assert tags_of(again) == [f"lora{i}" for i in range(1, 6)]


def test_branch_after_shared_lora_trunk_inherits_trunk_only():
    base = {}
    sets = {}
    trunk = make_parented("trunk", NS(patches_uuid="root", patches={}, parent=None), "trunk_lora")
    # Trunk is used directly once, so its patches are popped and cached.
    _, trunk_active = node._collect_ring_patches(trunk, ATTRS, base, sets)
    assert tags_of(trunk_active) == ["trunk_lora"] and trunk.patches == {}

    # A LoRA stacked on the already-processed trunk must still inherit it.
    child_a = make_parented("branch_a", trunk, "branch_a_lora")
    _, active_a = node._collect_ring_patches(child_a, ATTRS, base, sets)
    assert tags_of(active_a) == ["trunk_lora", "branch_a_lora"]

    # A sibling branch must inherit only the trunk, never branch A.
    child_b = make_parented("branch_b", trunk, "branch_b_lora")
    _, active_b = node._collect_ring_patches(child_b, ATTRS, base, sets)
    assert tags_of(active_b) == ["trunk_lora", "branch_b_lora"]


def test_clone_taken_before_parent_processed_is_not_double_counted():
    base = {}
    sets = {}
    parent = make_parented("parent", NS(patches_uuid="root", patches={}, parent=None), "trunk_lora")
    # Child cloned while parent still carries its patches (copied shallowly).
    child = make_parented("child", parent, "child_lora")
    # Parent processed first (pops its dict); child still holds copied item refs.
    node._collect_ring_patches(parent, ATTRS, base, sets)
    _, active = node._collect_ring_patches(child, ATTRS, base, sets)
    assert tags_of(active) == ["trunk_lora", "child_lora"]
    # And again on a later prompt, no growth.
    _, active2 = node._collect_ring_patches(child, ATTRS, base, sets)
    assert tags_of(active2) == ["trunk_lora", "child_lora"]


def test_new_lora_revision_replaces_only_its_own_identity():
    base = {}
    sets = {}
    low_v1 = make_patcher("low_v1", "filmfeel_0.6")
    node._collect_ring_patches(low_v1, ATTRS, base, sets)
    low_v2 = make_patcher("low_v2", "filmfeel_0.8")  # strength changed -> new ModelPatcher uuid
    _, active = node._collect_ring_patches(low_v2, ATTRS, base, sets)
    assert [x[1] for x in active["diffusion_model.blocks.0.fc1.weight"]] == ["filmfeel_0.8"]
    # Unpatched clone inheriting the base identity keeps base-only patches.
    plain = NS(patches_uuid="base", patches={})
    _, plain_active = node._collect_ring_patches(plain, ATTRS, base, sets)
    assert plain_active == {}
