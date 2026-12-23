# ComfyUI-Z-L3 V14.0.0（正式重大修复版）

**Built for MiniMax H3 BF16** — stable loading of oversized models, a responsive system, and automatic, optimized tier allocation.

**专为 BF16 版 MiniMax H3 打造**——稳定加载超显存模型，保持系统流畅，自动优化调配机制。

Three-tier (VRAM + pinned RAM + disk) model weight offloader for ComfyUI, with a **reusable disk cache named after your base model**.

面向 ComfyUI 的三级（显存 + 锁页内存 + 磁盘）模型权重卸载插件，使用**以基础模型命名的可复用磁盘缓存**。

> 使用说明 / Usage guide: [中文](USAGE-ZH.md) · [English](USAGE-EN.md)
>
> 工作原理与由来 / How it works & where it came from: [中文](CONCEPT-ZH.md) · [English](CONCEPT-EN.md)

---

## 目录 / Contents

- [简介 / Overview](#简介--overview)
- [工作原理 / How it works](#工作原理--how-it-works)
- [安装 / Installation](#安装--installation)
- [节点接线 / Node wiring](#节点接线--node-wiring)
- [缓存载入 / Cache load dropdown](#缓存载入--cache-load-dropdown)
- [参数 / Parameters](#参数--parameters)
- [自动分档 / Automatic tiering](#自动分档--automatic-tiering)
- [Z-L3-Cleanup](#z-l3-cleanup)
- [诊断 / Diagnostics](#诊断--diagnostics)
- [环境要求 / Requirements](#环境要求--requirements)
- [许可 / License](#许可--license)

---

## 简介 / Overview

**EN** — Model weights are kept as close to the GPU as the safe budget allows. The disk cache is written **once** and reused on every later run. LoRA patches are applied as GPU-side layer patches at run time, so **one cached base model works with any LoRA combination** — switching LoRAs never rebuilds the cache. This package exposes exactly **one** node: **`Z-L3-Offload`**.

**中文** — 模型权重在安全预算内尽可能贴近 GPU。磁盘缓存**只写入一次**，之后每次运行都复用。LoRA 补丁在运行时作为 GPU 侧的分层补丁应用，因此**一份缓存的基础模型可搭配任意 LoRA 组合**，切换 LoRA 无需重建缓存。本包仅提供**一个**节点：**`Z-L3-Offload`**。

---

## 工作原理 / How it works

**EN**

| Tier | Location | Role |
|------|----------|------|
| **L1** | GPU VRAM | As many interleaved blocks as fit above a safety headroom (fastest). |
| **L2** | Pinned system RAM | Remaining blocks cached in RAM; a hit avoids any disk read. |
| **L3** | Disk (`.bin` cache) | Only the overflow is read on demand, once, then reused forever. |

Why not "VRAM at 90%"? On a 16 GB card running video generation, the model plus TE/VAE already consumes most of VRAM, and sampling needs several GB for activations and attention. Forcing weight residency to 90% leaves too little for compute and causes OOM. L1 caches **as much as safely fits** above the headroom; the rest spills to L2 and L3. This is "smart tiering" — the highest safe VRAM usage without OOM.

The streaming core packs each DiT block into one 256-byte-aligned pinned slab (one coalesced `cudaMemcpyAsync` per block), uses a pre-allocated 2-slot ping-pong VRAM arena (zero `cudaMalloc`/`free` during sampling), and prefetches the next step's first block while the current step's last block computes. Output stays bit-exact with original inference.

**中文**

| 层级 | 位置 | 作用 |
|---|---|---|
| **L1** | GPU 显存 | 预留安全余量后常驻尽可能多的交错块，速度最快。 |
| **L2** | 锁页系统内存 | 剩余块缓存在 RAM，命中后无需读取磁盘。 |
| **L3** | 磁盘（`.bin` 缓存） | 仅将溢出部分按需读取一次，此后永久复用。 |

为什么不把显存用到 90%？在 16 GB 显卡上跑视频生成，模型加上 TE/VAE 已占用大部分显存，采样还需数 GB 用于激活值和注意力计算。若强行把权重占用率推到 90%，会挤压计算所需空间，导致 OOM。L1 只缓存**预留安全余量后可容纳**的块，其余溢出到 L2 与 L3——这就是"智能分档"：在不 OOM 的前提下实现最高的安全占用率。

流式核心把每个 DiT 块打包进一个 256 字节对齐的锁页块（每块只需一次合并的 `cudaMemcpyAsync`），使用预分配的双槽 ping-pong 显存缓冲区（采样期间不进行 `cudaMalloc`/`free`），并在当前步骤的最后一块计算时预取下一步骤的第一块。输出与原始推理逐位一致。

**测试环境 / Tested on**：大量实机测试在 **16 GiB / 32 GiB 显存、64 GiB 系统内存**的机器上完成，目标模型为 **40 GB BF16 剪枝版 MiniMax H3**（主要测试在剪枝版，非剪枝版仅少量测试）。这些配置是调参与稳定性验证的主要依据。
Extensive real-machine tests on **16 GiB / 32 GiB VRAM with 64 GiB system RAM**, targeting the **40 GB BF16 pruned MiniMax H3** (most testing on the pruned model, limited testing on the non-pruned version). These are the main configurations behind tuning and stability validation.

完整说明见 [中文概念文档](CONCEPT-ZH.md) / [English concept](CONCEPT-EN.md)。

---

## 安装 / Installation

1. Copy this folder to `ComfyUI/custom_nodes/ComfyUI-Z-L3`.
2. Restart ComfyUI.
3. Find the node under `model_patches/memory` → **Z-L3-Offload**.

1. 将本文件夹复制到 `ComfyUI/custom_nodes/ComfyUI-Z-L3`。
2. 重启 ComfyUI。
3. 在 `model_patches/memory` 下找到 **Z-L3-Offload** 节点。

> If you previously had `ComfyUI-StrataRing` installed, remove that folder first — this package replaces it. Old workflows using `StrataRing Offload` / `Disk Stream Offload` / `Tiered Offload` must be reconnected with the single new node.
>
> 若曾安装 `ComfyUI-StrataRing`，请先删除该文件夹——本包替代它。旧工作流中的 `StrataRing Offload` / `Disk Stream Offload` / `Tiered Offload` 节点需重新连接到新的单一节点。

---

## 节点接线 / Node wiring

```
Base Model Loader  →  Z-L3-Offload  →  LoraLoader(s)  →  KSampler
```

Place the node **right after the base model loader and BEFORE any LoRA loader**. This makes the disk/RAM cache hold pure base-model weights (no LoRA baked in), so the cache is reusable across all your LoRAs.

将节点放在**基础模型加载器之后、任何 LoRA 加载器之前**。这样磁盘/内存缓存保存的是纯基础模型权重（不含 LoRA），可被所有 LoRA 复用。

> **避坑 / Pitfall**：低显存注意力与分块前馈已内置于 `Z-L3-Offload`（按序列长度分块的 SwiGLU、提前释放 QKV、12G 档为 4096 token 分块）。工作流中**不要**再单独添加 `MiniMax H3 Low VRAM Attention` 或 `MiniMax H3 Chunk FeedForward` 节点，也无需其他注意力/前馈优化节点——只需一个 `Z-L3-Offload`。
>
> Low-VRAM attention and chunked feed-forward are **built into** `Z-L3-Offload`. Do **not** add separate `MiniMax H3 Low VRAM Attention` / `MiniMax H3 Chunk FeedForward` nodes — one `Z-L3-Offload` is sufficient.

---

## 缓存载入 / Cache load dropdown

**EN** — The first input is a load list. At node-definition load time L3 scans for existing disk caches and offers:

- `none` — ignore it, use the manual `cache_name` / `cache_dir` below (fully backward compatible).
- `<directory>|<cache_name>` — one entry per existing `*.l3*.bin`. Selecting one auto-fills `cache_dir` and `cache_name`; keep `rebuild_cache=False` to reuse it instantly.

Scan sources: the default cache folder, any directory in `L3_CACHE_SCAN_DIRS` (os.pathsep / `;` / `,` separated), and directories remembered from earlier runs (`.l3_cache_dirs.txt`). Caches created after startup appear after a restart / node-definition refresh.

**中文** — 第一个输入是载入列表。节点定义载入时 L3 扫描现有磁盘缓存并提供：

- `none` — 忽略，使用下方手动的 `cache_name` / `cache_dir`（完全向后兼容）。
- `<directory>|<cache_name>` — 每个 `*.l3*.bin` 一个条目。选中后自动填充 `cache_dir` 与 `cache_name`；保持 `rebuild_cache=False` 即可即时复用。

扫描来源：默认缓存目录、`L3_CACHE_SCAN_DIRS` 中的目录（用 `;` / `,` 分隔）、以及此前运行记住的目录（`.l3_cache_dirs.txt`）。启动后新建的缓存需重启或刷新节点定义才出现。

---

## 参数 / Parameters

> **默认即可用，不推荐修改。** 节点自动实测显存/内存、选档并规划三层。遇到 OOM 或磁盘读取瓶颈时再按需调整个别参数。缓存的生成与读取见[使用说明](USAGE-ZH.md)。
>
> **Works with defaults; changing them is not recommended.** The node measures VRAM/RAM and plans all tiers automatically. Adjust only on a concrete problem (OOM or slow disk reads). See the [usage guide](USAGE-EN.md) for cache creation and reading.

| Parameter | Default | Meaning |
|-----------|---------|---------|
| `model` | — | The MODEL output from your base model loader. |
| `cache_name` | `minimax_h3_model` | Disk cache name. Set to your base model's name; saved as `<name>.l3.bin`. |
| `cache_dir` | (node folder) | Folder for the `.bin` cache. Use a fast NVMe with ≥ model size free. |
| `vram_headroom_gb` | `8.0` | VRAM reserved for sampling/attention/VAE. Raise if OOM; lower to cache more weights. |
| `dynamic_alloc` | `True` | **Unified runtime tier planning** (recommended). Measures actual free VRAM/RAM and decides all three tiers together. `False` = legacy fixed budget. |
| `preview_safety_gb` | `1.0` | Extra VRAM kept free for preview VAEs / transient GPU mallocs. Only with `dynamic_alloc=True`. |
| `ram_cache_gb` | `0.0` | L2 pinned-RAM budget in GB. `0` = auto; `-1` = disable L2; positive = fixed GB. |
| `n_buffers` | `4` | Number of rotating pinned read buffers for L3. Raise if disk reads stall compute. |
| `rebuild_cache` | `False` | Force a cache rebuild (e.g. after switching base models with a reused `cache_name`). |
| `free_vram_after_sampling` | `True` | Release L1 GPU slabs after sampling so VAE decode gets max VRAM. L2/L3 stay warm. |
| `log_stats` | `True` | Print RAM snapshots, L1 residency, L2 hit rate, L3 disk reads and sampling statistics. |
| `unload_te` | `True` | Ask ComfyUI to release eligible text encoder weights and host buffers before sampling. |
| `unload_vae` | `True` | Ask ComfyUI to release eligible VAE weights and host buffers before sampling. |
| `l2_slabs_max` | `26` | Max L2 blocks in H3 auto tiers. `0` = auto; positive = hard limit. |
| `capacity_auto` | `True` | Cooperative planning and legacy dual unload use 12/16/24/32 GiB tiers (boundaries 14/20/28 GiB). |

**中文要点**

- `dynamic_alloc=True`（推荐）：每次生成时实测空闲显存与内存，统一决定三个层级，满足 `L1+L2+L3=总块数`。
- `vram_headroom_gb=8`：为采样、注意力和 VAE 预留的显存；出现 OOM 则调高，显存有余量时可调低以缓存更多权重。
- `ram_cache_gb=0`：自动；`-1` 关闭 L2；正数表示固定 GB 数。设成过大的固定值可能导致锁页内存超额并引发 OOM，自动模式可避免此问题。
- `n_buffers=4`：L3 轮转读取缓冲区的数量；当磁盘读取拖慢计算时可调高。
- `rebuild_cache=False`：复用缓存；更换基础模型但仍沿用 `cache_name` 时需设为 True。
- `free_vram_after_sampling=True`：采样后释放 L1，让 VAE 解码获得尽可能多的显存。
- `l2_slabs_max=26`：H3 自动档位的 L2 上限；`0` 为自动；正数为硬性限制。
- `l1_slabs_max=0`（V13.6）：自动分配；正数在动态模式下限制 L1 常驻块数。

---

## 自动分档 / Automatic tiering

**EN** — With `dynamic_alloc=True`, tier planning runs **once per generation**, in the `ON_PRE_RUN` callback after the TE/VAE memory handoff. The `ON_LOAD` callback only wires the ring and allocates a minimal GPU arena; it no longer pins L2 RAM. This prevents the earlier oscillation where load-time planning pinned ~37 L2 slabs and the pre-run plan shrank them to ~3.

For MiniMax H3's 50-block model, the tier is selected from the current CUDA device's total VRAM, then blocks are allocated from the available VRAM/RAM at that moment:

| VRAM tier | Extra Windows L1 probe | L2 auto top-up | Free RAM after 1st sample | Free RAM after 2nd sample |
|---|---|---|---|---|
| 12G | On, 1 GiB extra margin | Off | 9 GiB | 20 GiB |
| 16G | On, 2 GiB extra margin | Off | 13 GiB | 24 GiB |
| 24G | On, 2.5 GiB extra margin | Up to 27 blocks | 17 GiB | 24 GiB |
| 32G | Original probe conditions and margin | Up to 28 blocks | 22 GiB | 24 GiB |

**Last-sample detection**: H3 auto mode identifies the decode boundary from downstream connections. A single sample connected directly to VAEDecode / VAEDecodeTiled uses 20/24/24/24 GiB targets for 12/16/24/32G; if another sampler follows, it keeps 9/13/17/22 GiB. Unrecognized paths fall back to the original counter logic.

**中文** — `dynamic_alloc=True` 时，分档在每次生成中**只执行一次**，位于 TE/VAE 内存交接后的 `ON_PRE_RUN` 回调中。载入回调只负责连接环形缓冲区并分配最小的 GPU 缓冲池，不再锁定 L2，从而避免早期"载入时锁定 37 块、预运行时缩减到 3 块"的震荡问题。

H3 50 块模型按设备总显存选档，再按当时可用显存/内存分配块数（见表）。**末采判定**：单采直接连接 VAEDecode / VAEDecodeTiled 时，12/16/24/32G 档采用 20/24/24/24 GiB 目标；若后面仍有采样节点，则保持 9/13/17/22 GiB；无法识别的路径沿用原计数逻辑。

---

## Z-L3-Cleanup

**EN** — An IMAGE passthrough node for any model, no Z-L3-Offload required. Connect an IMAGE output to `images` and the node's IMAGE output to downstream/save nodes; it must be on the actual execution path. The only switch `clear_when_idle` defaults to True: it passes the image unchanged and asks ComfyUI to unload all models, reset the execution cache, and reclaim memory/VRAM when idle. Cleanup does not lower decode peak, nor delete disk caches or output files.

**中文** — 适用于任何模型的 IMAGE 透传节点，无需 Z-L3-Offload。把 IMAGE 输出接到 `images`，再把本节点输出接到后续/保存节点，且必须在执行路径上。唯一开关 `clear_when_idle` 默认开启：原样透传图像，并请求 ComfyUI 在空闲时卸载模型、重置执行缓存、回收内存/显存。清理不会降低解码峰值，也不删除磁盘缓存或输出文件。

---

## 诊断 / Diagnostics

**EN** — With `log_stats=True`, after each sample you'll see a line like:

```
[L3] MiniMaxH3Model.blocks: 13 steps in 24.9s | L1 VRAM resident=2/50 | L2 RAM cache=20/50 (8.4 GB, hits=180) | L3 disk=9.1 GB in 90 reads | DMA=1.2ms vs compute=95ms | hidden=98.7%
```

Send this line when asking for tuning help. For RAM diagnostics, search `[L3][RAM]` and compare `before_plan`, `before_L2`, `sampling_ready`, `after_cleanup`. All sizes are GiB. System available RAM, process RSS, host buffers and pinned bytes have different meanings and overlap — **do not sum them**.

**中文** — 开启 `log_stats` 后，每次采样会输出类似上面的一行；请求调参帮助时请附上。内存诊断搜索 `[L3][RAM]`，对比规划前、L2 分配前、采样就绪、清理后四个阶段。各项含义不同且有重叠，**不可相加**。

Disk cache views: cache reuse opens the file read-only; LoRA key discovery uses lazy CPU tensor wrappers. In-place writes to a mapped view do not update the file. On Windows, retaining many mapped views at once consumes substantial commit — release old state dictionaries before rebuilding.

磁盘缓存视图：复用缓存时以只读方式打开文件；枚举 LoRA 键名时使用延迟加载的 CPU 张量。修改映射张量不会写回文件。在 Windows 上同时保留大量映射视图会占用较多系统提交内存——重建前应释放旧的权重视图。

---

## 环境要求 / Requirements

- ComfyUI with `comfy.patcher_extension.CallbacksMP` (v0.48.1+).
- CUDA GPU for pinned DMA. If pinned allocation fails, the node falls back to pageable RAM (correct results, slightly slower).
- Windows / Linux.
- 支持 `comfy.patcher_extension.CallbacksMP` 的 ComfyUI（v0.48.1+）；CUDA GPU 用于锁页 DMA（失败时回退普通内存，结果正确但稍慢）；Windows / Linux。

**Windows pinned-buffer release** — `win32_pinned.py` allocates L2/L3 host slabs with `VirtualAlloc` and registers them with CUDA. The address is released by a tensor finalizer only after no tensor references it. Set `L3_WIN32_VIRTUALALLOC=0` to fall back to PyTorch's pinned allocator.

**Global cleanup / 全局清理** — ComfyUI's "Free model and cache" (`free_memory` / `unload_models`) unloads models through `ModelPatcher.detach()`. On `ON_DETACH`, Z-L3 releases both L1 VRAM and the pinned L2 host slabs, so system RAM is returned together with VRAM; the on-disk `.bin` cache remains reusable. Set `L3_KEEP_L2_ON_CLEANUP=1` to opt out and keep L2 warm across model unloads. Normal sampling and decode do not trigger this release.

**全局清理** — ComfyUI 右键菜单的「清理显存占用 / Free model and cache」通过 `ModelPatcher.detach()` 卸载模型。Z-L3 在 `ON_DETACH` 时同时释放 L1 显存与 L2 锁页主机内存，系统内存会随显存一起归还；磁盘 `.bin` 缓存仍可复用。如需在卸载模型后保留 L2 热缓存，可设置环境变量 `L3_KEEP_L2_ON_CLEANUP=1`。正常采样与解码不触发此释放。

---

## 限制 / Limitations

- **Scope: MiniMax H3 BF16 (50-block model) only.** Most testing used the 40 GB pruned model; the non-pruned version received only limited testing.
- Install only one version; the 32 GiB system-RAM tier is offline-replay only.
- Cache names must match the model and precision; identical file sizes do not prove identical weights.
- Do not bind two nodes sharing the same model to different caches at once.
- Rebuilding requires extra disk space and raw weights from the original loader.
- **适用范围：仅限 BF16 版 MiniMax H3（50 块模型）。** 主要测试基于 40 GB 剪枝版，非剪枝版仅少量测试。
- 只安装一个版本；32 GiB 系统内存档仅做离线回放；缓存名必须与模型及精度匹配；不要让两个共享同一模型的节点同时绑定不同缓存；重建需额外磁盘空间，且原加载器须能提供原始权重。

---

## 许可 / License

Apache License 2.0 — see [LICENSE](LICENSE) and [NOTICE](NOTICE).

This product includes code derived from ComfyUI-StrataRing (Copyright 2026 Alexey Volkov), licensed under the Apache License 2.0. Z-L3 additions are credited in NOTICE.

本项目按 Apache License 2.0 发布，包含衍生自 ComfyUI-StrataRing 的代码（Copyright 2026 Alexey Volkov，Apache 2.0）。Z-L3 增量改动见 NOTICE。

> 技术说明不构成法律意见。This document is technical description, not legal advice.
