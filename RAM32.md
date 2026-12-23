## V13.42.0 · 32 GB 系统内存

L3Offload 的 system_ram_mode 默认 auto。读取 ComfyUI 启动时的系统总内存，28–33 GiB（含边界）自动启用 32 GB RAM，其他容量保持 standard。缺失时尝试 psutil，无法识别时沿用标准策略。可手动选择 standard 或 32 GB RAM。使用 MiniMaxH3Model、50 块、受支持的 CUDA 显存档，开启 dynamic_alloc、capacity_auto、free_vram_after_sampling，ram_cache_gb 设 0。系统内存选项独立于显存档，不依赖当前可用内存。

单张可见 CUDA 卡优先使用 ComfyUI 启动时记录的总显存，多卡按目标设备查询。可用内存、可用显存和实际驻留仍在运行时检查。

采样规划保留原有 8 GiB 底线。32 GB RAM 档采样后将可用系统内存目标限制为最多 16 GiB。末采目标 16 GiB，中间采样按 12/16/24/32 GiB 显存分别为 9/13/16/16 GiB。按块按需释放，全部 L2 回收后仍可能不足。无额外强制释放。16 GiB 对长视频解码是否充足尚无实机证据。

32 GB 系统内存档仅做离线回放。只安装一个版本。

