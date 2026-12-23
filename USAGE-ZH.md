# ComfyUI-Z-L3 使用说明

专为 **BF16 版 MiniMax H3** 打造：稳定加载、系统流畅、自动优化调配。适用 V13.42.0。原理见 [概念文档](CONCEPT-ZH.md)，完整参数见 [README](README.md)。

## 1. 安装

1. 解压压缩包，将 `ComfyUI-Z-L3` 文件夹复制到 `ComfyUI/custom_nodes/ComfyUI-Z-L3`。
2. 重启 ComfyUI。
3. 在节点菜单 `model_patches/memory` 下找到 **Z-L3-Offload**。

> 若曾安装 `ComfyUI-StrataRing`，先删除该文件夹——本包替代它。旧工作流中的 `StrataRing Offload`、`Disk Stream Offload`、`Tiered Offload` 需重新接到新节点。

要求：ComfyUI v0.48.1+；CUDA GPU（锁页分配失败会自动回退普通内存，结果正确但稍慢）；Windows / Linux。

## 2. 接线

```
基础模型加载器 → Z-L3-Offload → LoraLoader（可多个）→ KSampler
```

节点必须**紧接基础模型加载器之后、任何 LoRA 加载器之前**。这样缓存里是纯基础模型权重，一份缓存可搭配任意 LoRA。

清理节点 `Z-L3-Cleanup` 是可选的：把任意 IMAGE 输出接到它的 `images`，再把它的 IMAGE 输出接到后续节点即可，适用于任何模型，无需 Offload 节点。

> **避坑：不要额外添加低显存注意力 / 分块前馈节点。**
> `MiniMax H3 Low VRAM Attention`、`MiniMax H3 Chunk FeedForward` 这类节点的功能**已内置**在 `Z-L3-Offload` 中——按序列长度分块的 SwiGLU 前馈、提前释放 QKV、H3 MLP 的 token 分块（12G 档为 4096 token）均由节点自动启用。工作流里只需一个 `Z-L3-Offload`，无需再串接任何单独的注意力或前馈优化节点。若从旧工作流或其他插件带入这类节点，请删除，避免重复处理。

## 3. 默认即可用

**所有参数保持默认值即可，不推荐修改。** 节点会自动实测显存与内存、选择档位、规划三层，并预留安全的采样余量。只有遇到明确问题（如 OOM、磁盘读取拖慢）才按需调整个别参数。

需要确认的只有一点：`cache_dir` 指向空间充足的快速 NVMe（剩余空间 ≥ 模型体积）。

## 4. 缓存的生成与读取

**生成**：首次采样时，节点把基础模型的全部块打包成一个 `.bin` 缓存文件（以 `cache_name` 命名）写入 `cache_dir`。此过程耗时较长，并需额外临时磁盘空间。缓存只保存纯基础模型权重，不含 LoRA。

**读取**：之后运行直接从缓存读取，启动近零耗时。第一个输入 `cache_to_load` 列出已有缓存，选中即自动填好路径与名称；也可填好 `cache_dir` 后点"刷新缓存列表"。启动后新建的缓存需重启或刷新节点定义才出现。

**切换 LoRA**：直接换即可，无需重建缓存——LoRA 在运行时以 GPU 侧补丁应用。

**需要重建时**：仅在更换基础模型且沿用旧 `cache_name` 时，把 `rebuild_cache` 设为 `True`。此时已打包模型需要原加载器提供原始权重；若无可用加载器，请重新加载原模型，不要复用旧缓存。重建前释放旧缓存文件并预留额外磁盘空间。

**注意**：不要让两个共享同一模型的节点同时绑定不同缓存；缓存名必须与模型及精度一致，同尺寸文件不能证明权重相同。

## 5. 显存档位（自动模式）

对 MiniMax H3 的 50 块模型，节点按设备总显存自动选档。12G 为单槽低显存路径（可省下一块显存，但速度略降；H3 MLP 每次最多处理 4096 token）；16G/24G 为双槽；32G 沿用原有条件。第一次和第二次采样后的系统可用内存目标见[概念文档](CONCEPT-ZH.md)中的表格。

保持 `free_vram_after_sampling=True`：采样后释放 L1 供 VAE 解码使用，L2/L3 保持热态。系统内存可用量默认为 `auto`（28–33 GiB 启用 32 GB 档，其余情况使用 standard）。

## 6. 看日志是否正常

开启 `log_stats`（默认开），每次采样后控制台会输出类似：

```
[L3] MiniMaxH3Model.blocks: 13 steps in 24.9s | L1 VRAM resident=2/50 |
L2 RAM cache=20/50 (8.4 GB, hits=180) | L3 disk=9.1 GB in 90 reads |
DMA=1.2ms vs compute=95ms | hidden=98.7%
```

关注：`hidden` 越高说明 PCIe 传输越被计算掩盖；`L2 hits` 高说明内存缓存有效；`L3 disk` 是实际磁盘读取量。请求调参帮助时请附上这一行。

内存诊断搜索 `[L3][RAM]`，对比规划前、L2 分配前、采样就绪、清理后四个阶段。注意：系统可用内存、进程 RSS、主机缓冲、锁页字节含义不同且有重叠，**不可相加**。

## 7. 常见问题

| 现象 | 处理 |
|---|---|
| 采样 OOM | 调高 `vram_headroom_gb`；若预览节点 OOM 则调高 `preview_safety_gb`，未使用预览节点时可调低该值；确认 `free_vram_after_sampling=True` |
| 缓存列表看不到文件 | 确认 `cache_dir` 正确、缓存是已完成的 `.l3*.bin`；点"刷新缓存列表"；重启 ComfyUI |
| 切换 LoRA 后结果异常 | 确认节点在 LoRA 加载器之前；LoRA 不应被烘焙进缓存 |
| 磁盘读取拖慢速度 | 调高 `n_buffers`；确认 `cache_dir` 在 NVMe 上 |
| 12G 仍 OOM | 即使启用单槽仍可能显存不足；可尝试原生 CLIPLoader 的 `device=cpu`，或使用独立的 12G 启动配置加 `--cpu-vae`（未经实机验证）|
| 打包缓存失败 | 检查临时磁盘空间；确认原加载器能提供原始权重 |
| 节点未出现 | 确认 ComfyUI ≥ v0.48.1、已重启、文件夹名正确 |

## 8. 注意事项

- **适用范围：仅限 BF16 版 MiniMax H3（50 块模型）**；主要测试为 40 GB 剪枝版，非剪枝版仅少量测试。
- 测试环境：大量实机测试在显存 **16 GiB / 32 GiB**、系统内存 **64 GiB** 的机器上完成，目标模型为 40 GB BF16 剪枝版 MiniMax H3。
- 只安装一个版本；32 GiB 系统内存档仅做离线回放。
- 修改内存映射视图不会写回缓存文件；重建前应释放旧的权重视图。
- 在 Windows 上同时保留大量映射视图会占用较多系统提交内存，重建缓存前先释放旧的状态字典。
- 日志中的规划结果不等于运行保证；12G 与 32 GB 档的部分结论尚无完整的实机验证。
- ComfyUI 右键「清理显存占用 / Free model and cache」时，L1 显存与 L2 锁页内存会一起释放，磁盘缓存仍可复用；设置 `L3_KEEP_L2_ON_CLEANUP=1` 可保留 L2 热缓存。
