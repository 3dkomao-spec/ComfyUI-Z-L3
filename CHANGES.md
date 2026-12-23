## V14.0.0 · 正式重大修复版（2026-12-24）

- 版本号由 V13.42.6 跃升至 **V14.0.0**，作为正式重大修复里程碑；代码、调度、分层、DMA 与缓存格式与 V13.42.6 完全一致（仅版本标识、文档与打包更新）。
- 正式修复汇总一：下游块级 LoRA 补丁按每个 `ModelPatcher` 的 `patches_uuid` 独立隔离缓存，支持 3–5 个及以上 LoRA 顺序堆叠与多分支；沿 `patcher.parent` 继承共享主干补丁并按对象身份去重，切换分支或重复运行不再串用/重复/漏用 LoRA，修复“首轮正常、第二轮画面内容错乱”。实机连续 8 轮画面全部正常。
- 正式修复汇总二：全局清理 `ON_DETACH` 同步释放 L1 显存驻留块、环形槽位、L2 锁页缓存块与 L3 磁盘流式读取池锁页缓冲（`release_host_memory`），全部显存与内存驻留块归还系统；磁盘 `.bin` 缓存保留、L3 池按需重建；`L3_KEEP_L2_ON_CLEANUP=1` 仅保留 L2/L3 池热缓存（显存仍释放）。
- 实机验证：RTX 4080 SUPER 32GB / ComfyUI 0.49.3 连续 8 轮无 OOM、无泄漏；清理路径进程工作集 14.6→6.9 GiB，空闲内存 27.1→35.0 GiB。

## V13.42.6


- 块级 LoRA 补丁解析支持 3–5 个及以上 LoRA 场景：同一链上的多个 LoRA 按顺序全部取出并顺序叠加；共享 LoRA 主干后再分支时沿 `patcher.parent` 继承已提取的父级补丁，并按补丁项对象身份去重，避免父级已弹出导致子分支漏用主干 LoRA，或父级未弹出时重复叠加；各分支仍按 `patches_uuid` 隔离，互不串用。
- 其余调度、分层、DMA、缓存格式与 V13.42.5 一致。

## V13.42.5

- 全局清理（`ON_DETACH`）同时释放 L1 显存驻留块、环形槽位、L2 锁页缓存块与 L3 磁盘流式读取池的锁页缓冲（`TieredSlabs.release_host_memory`），不再遗留 3–4 个整块大小的锁页内存等待 GC；清理后所有显存与内存驻留块均已归还系统，磁盘 `.bin` 缓存保留，L3 池在下次使用同一 store 时按需重建。`L3_KEEP_L2_ON_CLEANUP=1` 可保留 L2 与 L3 池热缓存（显存仍释放）。
- 下游块级 LoRA 补丁改为按每个 `ModelPatcher` 的 `patches_uuid` 独立缓存（`_collect_ring_patches`），切换同一底模的多条 LoRA 分支或重复运行同一提示词时不再把其他分支/上一轮的 LoRA 累加进当前层的编译补丁；修复首轮正常、第二轮起画面内容错乱的问题。
- 其余调度、分层、DMA、LoRA 与缓存格式与 V13.42.0 一致。

## V13.42.0

- 全局清理（ComfyUI 右键「清理显存占用 / Free model and cache」）在 `ON_DETACH` 时同步释放 L2 锁页主机内存，系统内存随显存一并归还；磁盘 `.bin` 缓存仍可复用。设置环境变量 `L3_KEEP_L2_ON_CLEANUP=1` 可恢复旧的 L2 热缓存行为。正常采样与解码不受影响。
- 其余调度、分层、DMA、LoRA 与缓存格式与 V13.41.0 一致。

## V13.41.0

系统内存默认自动分档，保留动态规划、采样前实测与末采判定。支持在同一模型上切换已有缓存、缓冲数和静态内存预算。强制重建或新建缓存时，已打包模型需要原加载器提供原始权重。若无可用加载器，请重新加载原模型，避免使用旧缓存。不要让两个共享同一模型的节点同时绑定不同缓存。缓存名必须与模型及精度匹配，同尺寸文件不能证明权重相同。重建需为临时文件预留额外磁盘空间。

## V13.41.0-rc2 · 仅离线模拟

L3Offload 的 system_ram_mode 默认 auto。读取 ComfyUI 启动时的系统总内存，28–33 GiB（含边界）自动启用 32 GB RAM，其他容量保持 standard。缺失时尝试 psutil，无法识别时沿用标准策略。可手动选择 standard 或 32 GB RAM。使用 MiniMaxH3Model、50 块、受支持的 CUDA 显存档，开启 dynamic_alloc、capacity_auto、free_vram_after_sampling，ram_cache_gb 设 0。系统内存选项独立于显存档，不依赖当前可用内存。

单张可见 CUDA 卡优先使用 ComfyUI 启动时记录的总显存，多卡按目标设备查询。可用内存、可用显存和实际驻留仍在运行时检查。

采样规划保留原有 8 GiB 底线。32 GB RAM 档采样后将可用系统内存目标限制为最多 16 GiB。末采目标 16 GiB，中间采样按 12/16/24/32 GiB 显存分别为 9/13/16/16 GiB。按块按需释放，全部 L2 回收后仍可能不足。无额外强制释放。16 GiB 对长视频解码是否充足尚无实机证据。

仅用纯 Python 调度回放，未启动 ComfyUI，未验证 UI 或实际生成。不要与正式版同时加载。

## V13.41.0-rc1

H3 自动模式按当前任务采样节点下游连接识别解码边界。单采直接接 VAEDecode 或 VAEDecodeTiled 时，12/16/24/32G 档使用 20/24/24/24 GiB 目标。仍连接后续采样时保持 9/13/17/22 GiB。无法识别的自定义路径沿用原计数逻辑。保持采样后回收开启。仅安装一个版本。

## V13.40.0 正式版 · 2026-12-21

沿用 RC7 的调度与 DMA 保护。H3 自动模式下，12G、16G、24G、32G 的一采后可用系统内存目标依次为 9、13、17、22 GiB，二采结束、解码前依次为 20、24、24、24 GiB。按需释放闲置 L2，必要时清空。保留 Z-L3-Offload 和 Z-L3-Cleanup。

## V13.40.0-rc7

12G、16G、24G 档二采结束、解码前可用系统内存目标为 20、24、24 GiB。可清空闲置 L2，仍不足时记录预计缺口。一采、32G 和 Z-L3-Cleanup 保持原配置。

## V13.40.0-rc6

仅将 12G、16G、24G 二采后可用系统内存目标调为 12、16、20 GiB。一采保持 9、13、17 GiB。32G 和其他调度不变。

## V13.40.0-rc5

12G、16G、24G 档的一采和二采后可用系统内存目标分别统一为 9、13、17 GiB。32G 仍为 22/24 GiB。其他调度及 DMA 保护不变。

## V13.40.0-rc4
- MiniMax H3 50 块自动调度。12G、16G 关闭 L2 自动补块，24G 最多补至 27 块。三个档位均启用 Windows L1 额外探测，12G 支持单槽探测并预留 1 GiB 额外余量。
- 一采和二采后可用内存目标分别为 12G 档 10/12 GiB、16G 档 14/16 GiB、24G 档 18/20 GiB。32G 保持原参数。所有档位启用主机缓冲区 DMA 保护。

## V13.40.0-rc3
- 修复 L3 磁盘预读可能覆盖尚未完成异步 H2D 传输的主机缓冲区。每个循环缓冲区独立记录完成事件，仅在准备覆盖或释放时等待。清理预读时等待正在执行的读任务退出。
- 新增 1 至 4 个实际缓冲区、计时开关和跨步复用的 CUDA 延迟回归测试。保留 RC2 分档与内存策略。

## V13.40.0-rc2
- 仅调整 12G MiniMax H3 自动配置。使用单槽、4096 token 前馈分块和 LoRA 按层传输。保留原显存计算预留及系统内存保护。详见 README。

## V13.40.0-rc1
- 增加 12G、16G、24G MiniMax H3 分档，在采样前根据 CUDA 设备总容量分派。保留 32G 正式版路径。
- 小显存档复用原有 L2 补块和回收逻辑。16G、24G 的额外显存验证采用独立余量。12G 禁用额外探测。
- 仅完成模拟与回归测试，未在三种小显存设备上验证。

## V13.38.6
- 32 GiB MiniMax H3 的 50 块自动分配在每次采样前确定 L1 后，根据实时可用内存补齐 L2。l2_slabs_max 设为默认 26 或自动 0 时，L2 目标取 28 和剩余块数中的较小值。每补一块检查 8 GiB 可用内存预留，跌破时撤回该块。未覆盖的块由 L3 读取。其他正数仍为手动上限。二采后继续以 24 GiB 可用内存为解码前回收目标。

## V13.38.5
- Windows 32 GiB（31–33 GiB）显卡使用 MiniMax H3 50 块模型且启用自动容量、自动 RAM 预算时，即使 L2 少于 26 块也可按原有 24 块目标探测 L1。仍受手动 L1 上限、计算预留、1.50 GiB 桌面余量和逐块显存实测约束。L2 仍预留 8 GiB 系统内存。沿用 V13.38.3 的 L3 Cleanup。

## V13.38.3
- L3 Cleanup 改为通用 IMAGE 透传节点，移除 MODEL 输入和 release_l2。只保留 clear_when_idle，默认开启。使用 ComfyUI 全局清理请求。
- 节点标识改为 L3Cleanup，避免旧版局部释放开关被误用为全局清理。已添加旧节点的工作流需重新添加清理节点。L3 Offload 沿用 V13.38。

## V13.38.2
- 清理节点显示名改为 L3 Cleanup，主开关由 enabled 改为 release_l2。保留节点 ID、控件顺序和默认行为。使用 API 的工作流请更新输入字段名。

## V13.38.1
- 基于 V13.38 增加可选节点 L3AfterDecode，支持解码后释放关联模型的闲置 L2，以及按需请求队列空闲后进行全局清理。沿用 V13.38 的采样策略。

## V13.38
- 二采 L2 补块时的系统内存预留从 8.5 GiB 调回 8 GiB。每次补块后若可用内存低于 8 GiB，撤回刚增加的块。
- 32 GiB 档 H3 50 块模型的自动回收目标在二采后从 22 GiB 提高至 24 GiB，一采后仍为 22 GiB。

## V13.37
- 32 GiB H3 50 块模型在容量自适应、自动内存预算及 L2 设置为 26 时，仅同一任务同一模型环的第二次采样可按余量补至 28 块。逐块复测，预留 8.5 GiB 系统内存。保留解码回收策略。

## V13.36
- 32 GiB 档（31–33 GiB）50 块模型在动态调度、容量自适应、自动内存预算且采样后释放显存时，按可用内存缺口释放闲置 L2，目标为解码前可用 22 GiB。实际余量取决于系统负载和可释放块数。采样上限及其他显卡策略不变。

## V13.35
- 仅对 31–33 GiB 的 Windows 显卡，50 块模型且 L2 实际缓存 26 块时，自动扩容优先补足 L1 至 24 块。探测时额外留 1.5 GiB，保留原有计算、预览和系统预留，遵守手动上限和逐块回退。其余档位不变。

## V13.34
- 删除显存峰值反馈开关、运行逻辑和相关模块。旧工作流需要核对协同调度开关。

## V13.33
- 12G、16G 档沿用 CUDA 预算和 L2 后复测。Windows 24G、32G 档开启容量自适应时，若整卡与进程可用量相差至少 2 GiB 且不小于两个块，才尝试额外驻留。
- 先写入验证采样预留，再逐块写入并检查整卡用量增幅。探测额外留出 24G 档的 1/8、32G 档的 1/10，最少 2 GiB。探测失败时保留已验证的块或回退到原预算。
- L2 默认上限仍为 26。动态自动内存模式且采样后释放显存时，若可用内存低于 12 GiB，按缺口释放闲置 L2 缓存，给解码留出空间。

## V13.32
- 每次动态采样在 L2 就绪后复测显存，最多调整一次 L1。保留计算、预览、系统和流式缓冲预留，遵守手动 L1 上限。已被安全检查削减的目标不会原样重试。
- L1 变动后更新 L2 索引并复用重叠缓存，L2 数量不超过本轮已成功分配的数量，默认上限仍是 26。
- 统计日志增加 after_L2 和整卡 nvml_used。NVML 仅用于诊断。最终分层以 dynamic tier plan 行末的三个块数为准，行首显存为第一次规划的预算，包含本节点已有的显存缓冲。

## V13.31
- 协同动态调度在每次采样前回收失去引用的对象，同步 CUDA 并清理空闲缓存。开启统计可查看 after_handoff、after_trim 和 sampling_ready 的分项显存读数。
- L1 按块申请显存并写入验证。可选块申请遇到 CUDA OOM 或余量不足时减少驻留，保留流式槽位，记录实际分层。基础槽位分配失败仍会报错。
- 保留 L1 自动、L2 默认上限 26 和原计算预留。未改变已有工作流参数。

## V13.30
- 新节点的 L2 默认上限从 0（自动）改为 26 块。设为 0 仍可自动分配，已有工作流保留保存值。

## V13.29

- Fix skipped VAE reclamation when ComfyUI keeps a reference to the VAE's own patcher. Synchronize prior device work before releasing those host buffers.
- 修复 VAE 自身的常驻补丁器引用导致回收开关失效的问题。释放相关主机缓冲前等待该设备已提交的工作完成。

## V13.28

- Use private copy-on-write views for disk-backed tensors. Defer state_dict mappings until weight data is accessed. Existing views remain valid after store closure.
- 磁盘缓存只读打开，按需创建私有写时复制视图。LoRA 枚举名称时不映射整份权重。关闭缓存后，已有张量仍可读取。

## V13.27

- Release TE and Release VAE independently request VRAM and host-buffer eviction before sampling. Existing keys and defaults are preserved.
- TE 和 VAE 开关分别控制采样前的显存、主机缓冲和锁页内存回收。保留原参数名、顺序和默认值。后续编码或解码可能需要重载。

## V13.26

- Add read-only RAM diagnostics for dynamic models, L2 and disk buffers under log_stats.
- 增加逐模型主机缓冲和锁页量、系统可用内存、进程驻留量及 L2 和磁盘缓冲统计。沿用原有回收策略。

## V13.25

- Honor ComfyUI's VRAM reserve once across L1 reclaim, planning and allocation. Log the system allowance separately.
- L1 回收、规划和分配共用同一份系统显存预留，日志单独显示预留量。读取失败时使用 512 MiB。

## V13.24

- Request partial TE/VAE weight eviction through ComfyUI before dynamic L1 planning. Verify actual free VRAM after each request.
- 动态规划前按需申请回收文本编码器和 VAE 的显存。每次申请后复测，继续保留计算和预览余量。

## V13.23

- Allow a 200 px minimum width and compact labels below 280 px.
- 最小宽度调至 200 像素，窄布局保留三色单行块数。

## V13.22

- Live block counts during sampling and after release in a single row.
- 单行显示采样与释放后的实际块数，支持子图节点。

## V13.21

- Display L1 in green, L2 in blue and L3 in orange on one row.
- 节点底部单行显示绿色 L1、蓝色 L2 和橙色 L3。

## V13.20

- Show L1, L2 and L3 block counts in a single row.
- 节点底部单行横排显示 L1、L2、L3 块数。

## V13.19

- Default preview reserve is 1 GiB for new nodes. Existing workflow values are preserved. Increase as needed for larger previews.
- 新节点预览余量默认 1 GiB，旧工作流保留原值。完整工作流峰值尚未验证。
- Bound each dynamic L1 plan by both torch and ComfyUI. Include preview reserve at allocation and log actual counts.
- 协同动态规划支持四档显存，逐组核算可用显存，避免重复计入缓存，显示实际驻留块数。

# ComfyUI-L3 V13 — 变更说明

基线：`ComfyUI-L3-v10-DynamicAlloc`（V10），经 V11/V12 优化
当前版本：V13.6
版本日期：2026-12-11（V13.1 预设 2026-12-14；V13.1.1 修正 2026-12-14；V13.2 载入项 2026-12-14；V13.3 容量自适应 2026-12-14；V13.4 单次规划 2026-12-14；V13.5 L2 块数控制 2026-12-14；V13.6 L2 默认 20 块 2026-12-14）

## V13.6（L2 默认 20 块）
- `l2_slabs_max` 默认值从 `0`（自动）改为 `20`：50 块模型开箱即得 L2 20/50、L3 30/50，无需手填。
- 上限语义不变：低内存机器规划值低于 20 时不会被强塞；设为 `0` 可恢复自动模式。旧工作流若已保存 `l2_slabs_max=24` 等值，加载后仍以保存值为准。
- 23/23 单元测试通过（新增默认值断言）。

## V13.5（精确控制 L2/L3 占比）
- `L3 Offload` 新增 `l2_slabs_max`（INT，默认 `0`）：dynamic 模式下限制 L2 RAM 缓存的块数上限。设为 `24` 时，50 块模型得到 L2 24 / L3 26；`0` = 自动（沿用规划器按空闲 RAM 的选择）。
- 语义是**上限而非下限**：规划器若因内存紧张只选出 20 块，设 24 不会强塞到 24；设 40 也不会超过规划值。因此低内存机器仍安全。
- 日志示例：`dynamic tier plan [pre-run, once] (... L2 cap 24, planned 26) -> L1 0/50 | L2 24/50 | L3 26/50 blocks`。
- 仅影响 RAM 缓存与磁盘流的分配比例，不触及显存安全口径（hard cap、headroom、VBAR 未改），也不改变 V13.4 的单次规划时序。
- 23/23 单元测试通过（新增 `test_l2_slabs_max_cap_semantics`：cap 语义、auto、上限不强塞、实际缓存块数）。

## V13.4（消除二次规划导致的 L2 缓存震荡）
- 根因（实机日志证实）：`_prepare_rings` 在 `ON_LOAD` 与 `ON_PRE_RUN` 各执行一次完整规划。`ON_LOAD` 用卸载前的 RAM 数字 pin 了约 37 slabs（≈26.6 GB）到 L2，`ON_PRE_RUN` 在 handoff 之后看到空闲 RAM 从 41.1 GB 暴跌到 3.5 GB，于是把 L2 从 37 砍到 3、L3 从 13 涨到 47（94% blocks 走磁盘）。
- 修复：`dynamic_alloc=True` 时，`ON_LOAD` 只建立 2-slot GPU ring arena 与 patch 连线（`force_resident_blocks=0`、不 pin L2），完整的三层规划只在 `ON_PRE_RUN` 的 handoff 之后执行一次。日志中出现 `[pre-run, once]` 标记。
- 兼容性：`dynamic_alloc=False`（legacy）的 `ON_LOAD` 行为完全不变。`L3 Offload` 新增输入 `capacity_auto` 沿用 V13.3，其余输入零改动。
- 注意：V13.3 的容量自适应 `capacity_auto` 在实机上 `capped=False`（因 VBAR 已识别可回收、headroom 本就是 8.0 GB，与卡容量无关），本版本保留该开关但不依赖它解决本次问题。
- 22/22 单元测试通过（新增 `test_deferred_then_full_plan_bit_exact`：defer 阶段不 pin L2、两阶段位精确）。
- 未触及显存安全口径：hard cap、headroom、VBAR 处理逻辑零改动；`.l3*.bin` 缓存向后兼容。

## V13.3（三档显存容量自适应 headroom）
- 新增 `capacity_auto` 开关（默认 ON）：按 GPU 总显存自动分档，对 headroom 施加容量相关的保守上限，让同一套工作流在 16G / 24G / 32G 卡上自动分配不同 L1 驻留量。
  - 分档：≤20 GB → `16g`（headroom 上限 13 GB）；20–28 GB → `24g`（上限 12 GB）；≥28 GB → `32g`（上限 11 GB）。
  - 根因：H3 上 `_auto_plan_vram` 常被已暂存的 TE/VAE（约 15.7+2.7=18.4 GB）顶到 18.4 GB，与卡容量无关，导致 32G 卡仅用约 14 GB、L1 偏少。
  - 效果（典型 H3、均未回收）：32G 卡 headroom 18.4→11 GB、24G→12 GB、16G→13 GB；大卡释放更多 VRAM 给 L1，减少 L3 磁盘流式。
- 安全护栏（默认即生效，不改变已有安全语义）：
  1. 只有 `unload_te` 与 `unload_vae` **同时为 ON** 时才启用容量上限；否则退回 V13.2 原 headroom。
  2. 手动 `vram_headroom_gb` 高值始终优先，不会被下调（用户意图保留）。
  3. 激活安全下限（视频 8 GB / 其他 4 GB）永不被突破。
  4. aimdo VBAR 已识别为可回收时，不重复扣减，headroom 自然回落到下限。
  5. `capacity_auto=OFF` = 与 V13.2 **逐位一致**的旧行为。
- 实现位置：`tier_allocator.py` 新增纯函数 `plan_capacity_headroom` / `detect_vram_tier` / `capacity_cap_for_tier`（无 torch/CUDA 依赖，可单测）；`nodes.py` 的 `_auto_plan_vram` 以可选参数接入（旧调用签名不变）；`tiered_nodes.py` 新增节点输入与传参。
- 日志：`[L3] auto_config: tier 32g / total 32.0 GB / ... legacy 18.4 GB -> headroom 11.0 GB (cap 11.0, capped=True)`。
- 21/21 单元测试通过（原 17 + 新增 4：档位识别、三档 headroom、安全护栏、大卡 L1 提升）。
- 三层调度、DMA、LoRA、激活节省、缓存格式零改动；`.l3*.bin` 缓存向后兼容。

## V13.2（缓存载入项）
- `preset` 下拉改为 `cache_to_load` 载入项：启动时扫描已有磁盘缓存，列出 `none` + 所有 `*.l3*.bin`（编码为 `目录|cache_name`）。选中即同时回填 `cache_dir` 与 `cache_name`，配合 `rebuild_cache=False` 直接复用缓存。
- 扫描目录来源：默认缓存目录、环境变量 `L3_CACHE_SCAN_DIRS`（分号/逗号分隔）、历史运行记忆 `.l3_cache_dirs.txt`（apply() 自动记录每次使用的 cache_dir）。
- `none` = 忽略载入项，沿用手动 `cache_name`/`cache_dir`。新缓存需重启/刷新 ComfyUI 才会出现在列表。
- 三层调度、DMA、LoRA、激活节省等核心逻辑零改动。

## V13.1.1（预设修正 — 修复固定 L2 预算导致的 OOM）
- 撤回 V13.1 预设中对 `headroom` / `ram_cache_gb` / `n_buffers` 的覆盖：
  - `headroom` 对 H3（video DiT）被 `_auto_plan_vram` 的 8.0GB floor 覆盖，手动低值无效。
  - 固定 `ram_cache_gb=42` 让 `plan_tiers()` 忽略实测空闲 RAM，规划出 47 slabs ≈ 34.6GB pinned（当时仅 ~16GB 可用），触发 host OOM → 继而 CUDA OOM（见 2026-12-14 11:13 日志）。
- 现在两档**只设置独立 cache_name**（`..._full` / `..._pruned`），其余参数全部走控件默认值 = 自动调优，恢复 V13 原本的动态分配行为。
- `custom`（默认）= 沿用全部手动参数，旧工作流 100% 向后兼容。

## V13.1（预设档，仅新增输入，不改核心逻辑）
- 新增 `preset` 下拉输入，两个 MiniMax-H3 BF16 缓存档（cache_name 隔离 + 参数覆盖；参数覆盖已在 V13.1.1 撤回）。
- 覆盖仅发生在 `apply()` 入口，三层调度、DMA、LoRA、激活节省等核心逻辑零改动。

## V13 相对 V12（崩溃修复）

- 修复 V12 的 TE/VAE 筛选错误：原先取到 `ModelPatcher` 外壳类名，匹配不到 `TEModel`，导致 TE 未卸载；现在同时检查底层模型与 patcher 的类名。
- `ensure_gpu_ready` 的 hard cap 增加 raw 显存兜底：`free_bytes_override` 中包含的 aimdo 可回收显存不再被计入可立即分配显存，避免 L1 超额分配触发 CUDA 中止。
- 17/17 测试通过。

## V12 相对 V11

- TE 与 VAE 自动卸载拆为两个独立开关 `unload_te`、`unload_vae`，默认均为 `True`。
- 卸载按 ComfyUI 模型类名筛选，仅卸载选中的 TE/VAE；其他模型（放大器等）始终保留。
- 卸载与工作集回收仍在每轮 `ON_PRE_RUN` 前执行。

## 变更内容

### A. 内存交接

- `L3 Offload` 新增 `unload_te` / `unload_vae` 两个输入（默认均为 `True`，V11 原为单一 `handoff_memory`）。
- 打包完成后卸载除当前 DiT 之外的模型（文本编码器、VAE），并回收 Windows 工作集，使分层规划看到真实可用内存。
- VAE 解码时由 ComfyUI 按需重新加载；如其他分支需要 TE/VAE 常驻，设为 `False`。
- 卸载与工作集回收在每一轮运行的 `ON_PRE_RUN` 前重复执行，避免上一轮 VAE 解码重新加载的 TE/VAE 在下一轮推高占用。

### B. 可归还 pinned 缓冲与 SSD 异步预读

- 新增 `win32_pinned.py`：L2/L3 主机 slab 使用 `VirtualAlloc` + `cudaHostRegister` 分配，通过张量 finalizer 在安全时机归还地址。
- L3 磁盘层增加单后台线程预读，复用现有 `n_buffers` 缓冲池，不额外占用主机内存。
- 环境变量 `L3_WIN32_VIRTUALALLOC=0` 可回退到 PyTorch pinned 分配器。

### C. 显存口径统一

- 自动规划时扣除可回收的 aimdo VBAR，避免与 ComfyUI 可用显存统计重复扣除 TE/VAE。
- 规划前清理陈旧的 PyTorch 显存缓存。
- 显存硬上限复用规划阶段的同一份测量，避免 L1 被误裁剪为 0。

## 验证

全量 17 组单元测试通过，包含位精确 parity、LoRA 切换、量化张量、pinned 失败降级、三层分配守恒与中断恢复。

## 安装

1. 若已安装旧版，先删除 `custom_nodes/ComfyUI-L3`。
2. 将本压缩包中的 `ComfyUI-L3` 目录放入 `ComfyUI/custom_nodes/`。
3. 重启 ComfyUI。
4. 若曾安装 `ComfyUI-StrataRing`，先删除该目录；旧工作流需改用 `L3 Offload` 节点重新连线。

## V13.7

- Add optional L1 resident-block ceiling, with 0 for automatic allocation.
- Report disk read and wait times and GPU DMA and compute totals.
- Preserve unchanged L2 cache plans and account for reusable RAM.
- Add bounded adaptive read-ahead and experimental, opt-in VRAM peak feedback.
- CPU policy tests passed. GPU performance and feedback require hardware validation.

## V13.8
- Default to cooperative scheduling with ComfyUI.
- Skip forced global handoff, allocator cache clearing and H3 hooks in cooperative mode.
- Include existing L3 GPU allocations in the next planning budget.
- Suppress global peak counter resets in cooperative mode.

## V13.9
- Show L1 block limit immediately above L2.
- Add short Chinese explanations after English node tooltips.
- Check saved widget values after loading older workflows.

## V13.10
- Add Refresh Cache List to scan the current cache_dir.
- Allow refreshed selections during ComfyUI input validation.
- 增加刷新缓存列表按钮，按当前目录更新下拉选项。

## V13.11
- Capitalize L1 and L2 widget display labels. Internal parameter names remain unchanged.
- L1 和 L2 参数显示名称使用大写 L，内部参数名保持兼容。

## V13.12
- Clarify cache_name as the name of the generated cache file.
- 明确 cache_name 为生成缓存的名称。

## V13.13
- Clarify cache_to_load behavior when set to none.
- 说明 none 时自动生成并载入或复用本轮缓存。

## V13.14
- Refresh cache options automatically when a workflow loads.
- 工作流载入时自动刷新缓存列表，保留手动刷新按钮。

## V13.16
- Automatic L2 planning prioritizes 8 GiB available system RAM.
- 自动 L2 分配优先预留 8 GiB 系统可用内存。

## V13.17
- Default l2_slabs_max to 0. Automatic allocation caches all remaining
  blocks that fit after the 8 GiB RAM reserve. Positive values remain ceilings.
- L2 默认自动，预留 8 GiB 后尽量缓存全部剩余块。手填值仍限制最大块数。

## V13.18
- Show actual L1, L2 and L3 block counts at the bottom of the node
  when sampling starts. Counts reflect the latest allocation.
- 节点底部显示最近一次采样的实际 L1、L2、L3 块数。


