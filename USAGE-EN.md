# ComfyUI-Z-L3 Usage Guide

Built for **MiniMax H3 BF16**: stable loading, a responsive system, and automatic optimized allocation. Applies to V13.42.0. For principles see [Concept (EN)](CONCEPT-EN.md); for full parameters see [README](README.md).

## 1. Installation

1. Unzip and copy the `ComfyUI-Z-L3` folder to `ComfyUI/custom_nodes/ComfyUI-Z-L3`.
2. Restart ComfyUI.
3. Find **Z-L3-Offload** under `model_patches/memory`.

> If `ComfyUI-StrataRing` was installed, remove it first — this package replaces it. Reconnect old `StrataRing Offload`, `Disk Stream Offload`, and `Tiered Offload` nodes to the new node.

Requires ComfyUI v0.48.1+, a CUDA GPU (falls back to pageable RAM if pinned allocation fails — correct results, slightly slower), Windows or Linux.

## 2. Node wiring

```
Base Model Loader → Z-L3-Offload → LoraLoader(s) → KSampler
```

Place the node **right after the base model loader and before any LoRA loader**, so the cache holds pure base weights and one cache works with any LoRA.

The `Z-L3-Cleanup` node is optional: connect any IMAGE output to its `images`, then its IMAGE output to downstream nodes. It works for any model and does not require the Offload node.

> **Pitfall: do not add separate low-VRAM attention or chunked feed-forward nodes.**
> Nodes such as `MiniMax H3 Low VRAM Attention` and `MiniMax H3 Chunk FeedForward` are **already built into** `Z-L3-Offload` — sequence-chunked SwiGLU feed-forward, early QKV release, and H3 MLP token chunking (4096 tokens on the 12G tier) are enabled automatically. One `Z-L3-Offload` is all you need; do not chain any separate attention or feed-forward optimization nodes. If such nodes were carried over from an old workflow or another plugin, remove them to avoid double processing.

## 3. Works with defaults

**Keep every parameter at its default — changing them is not recommended.** The node automatically measures VRAM/RAM, selects a tier, plans all three levels, and reserves a safe sampling margin. Only adjust an individual parameter when there is a concrete problem (e.g. OOM or slow disk reads).

The only thing to confirm: `cache_dir` points to a fast NVMe with enough free space (≥ model size).

## 4. Cache creation and reading

**Creation**: on the first sample, the node packs all base-model blocks into a single `.bin` cache file (named after `cache_name`) in `cache_dir`. This takes a while and needs extra temporary disk space. The cache holds pure base-model weights only — no LoRA.

**Reading**: later runs read from the cache and start near-instantly. The first input `cache_to_load` lists existing caches; selecting one auto-fills the path and name. Or set `cache_dir` and click "Refresh Cache List". Caches created after startup need a restart / node-definition refresh to appear.

**Switch LoRAs**: just swap them — no cache rebuild. LoRAs are applied as GPU-side patches at runtime.

**Rebuild only when needed**: set `rebuild_cache=True` only when changing the base model while reusing the old `cache_name`. A packed model then needs the original loader to supply raw weights; if unavailable, reload the original model rather than reusing a stale cache. Release old cache files and leave extra disk space before rebuilding.

**Note**: never bind two nodes sharing the same model to different caches at once. Cache names must match the model and precision; identical file sizes do not prove identical weights.

## 5. VRAM tiers (auto mode)

For MiniMax H3's 50-block model, the tier is chosen from total device VRAM. 12G is the single-slot low-VRAM path (saves one block of VRAM, slightly slower; H3 MLP capped at 4096 tokens per call); 16G/24G use two slots; 32G uses original conditions. Post-first/post-second sample free-RAM targets are in the [Concept doc](CONCEPT-EN.md).

Keep `free_vram_after_sampling=True`: L1 is released for VAE decode while L2/L3 stay warm. System RAM mode defaults to `auto` (28–33 GiB enables the 32 GB tier, otherwise standard).

## 6. Reading the logs

With `log_stats` on (default), each sample prints a line like:

```
[L3] MiniMaxH3Model.blocks: 13 steps in 24.9s | L1 VRAM resident=2/50 |
L2 RAM cache=20/50 (8.4 GB, hits=180) | L3 disk=9.1 GB in 90 reads |
DMA=1.2ms vs compute=95ms | hidden=98.7%
```

Higher `hidden` means PCIe transfers are better masked by compute; high `L2 hits` means RAM caching is effective; `L3 disk` is actual disk traffic. Include this line when asking for tuning help.

For RAM diagnostics search `[L3][RAM]` and compare before planning, before L2 allocation, sampling ready, and after cleanup. System available RAM, process RSS, host buffers, and pinned bytes have different meanings and overlap — **do not sum them**.

## 7. Troubleshooting

| Symptom | What to do |
|---|---|
| OOM during sampling | Raise `vram_headroom_gb`; if preview nodes OOM raise `preview_safety_gb`, lower it when no preview nodes are used; keep `free_vram_after_sampling=True` |
| Caches missing from list | Check `cache_dir` and that files are completed `.l3*.bin`; click Refresh Cache List; restart ComfyUI |
| Wrong result after LoRA swap | Ensure the node sits before LoRA loaders; LoRAs must not be baked into the cache |
| Slow due to disk reads | Raise `n_buffers`; put `cache_dir` on NVMe |
| Still OOM on 12G | Even single-slot may be tight; try native CLIPLoader `device=cpu` or a separate 12G launch config with `--cpu-vae` (unverified) |
| Cache packing fails | Check temporary disk space; confirm the original loader can supply raw weights |
| Node not showing | Confirm ComfyUI ≥ v0.48.1, restart, and correct folder name |

## 8. Caveats

- **Scope: MiniMax H3 BF16 (50-block model) only**; most testing used the 40 GB pruned model, with limited testing on the non-pruned version.
- Tested on: extensive real-machine tests with **16 GiB / 32 GiB VRAM and 64 GiB system RAM**, targeting the 40 GB BF16 pruned MiniMax H3.
- Install one version only; the 32 GiB system-RAM tier is offline-replay only.
- In-place writes to a mapped view do not update the cache file; release old weight views before rebuilding.
- On Windows, many retained mapped views consume commit charge — release old state dictionaries before rebuilding.
- Logged plans are not runtime guarantees; some 12G and 32 GB conclusions lack full real-machine evidence.
- ComfyUI's "Free model and cache" releases both L1 VRAM and pinned L2 host RAM; the on-disk cache stays reusable. Set `L3_KEEP_L2_ON_CLEANUP=1` to keep L2 warm across model unloads.
