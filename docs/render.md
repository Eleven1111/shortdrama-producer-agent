# 可选的 Omni 渲染与恢复

以下示例沿用同一个项目目录和状态库。只把经批准的镜头和参考图放进任务清单。离线演练需要 Python，无需登录。实际生成需要已登录的 gflow、ffprobe 和支持文件锁的本地文件系统。新版 Flow 首页已用 gflow-cli 0.126.0 的 ui_automation 通道实测，0.116.0 可能找不到新建项目按钮。自动化测试使用模拟响应，默认不提交生成。

`scripts/render.py` 当前适配器约束（gflow-cli 0.126.0）：
- 支持模型：`omni-1.2-flash`、`omni-1.2`、`veo-lite`（别名 `veo-3.1-lite`）、`veo-lite-lp`。
- 首尾帧与参考图互斥：`--initial-frame` / `--end-frame` 不可与 `--ref` 混用；`end_frame` 必须搭配 `start_frame`，且 `ingredients` 模式禁用 `end_frame`（忽略占位 `start_frame`）。
- 分辨率：Omni 必传 `--resolution`（`360p` / `720p`）；Veo 省略 `--resolution` 参数（`identity` 与 `.sd_cache` 不受未使用字段影响）。
- 不支持参数：显式拒绝 `seed` 与 `negative` / `negative_prompt` / `negativePrompt`。
- 缓存桥接：传入 `--cache-dir <dir>` 可与 `pipeline.py cache` 共享 `.sd_cache` 跨层成片缓存（演练报告 `sd_cache_hits`，任务完成或 Python `recover(..., cache_dir=..., sd_key=...)` 时自动回写；不自动跳过已有队列外缓存）。

## 预算和提交

```sh
python3 scripts/render.py build/omni_jobs.json --state build/.render --quote --cap 8
```

默认演练会读取已有队列。max_new_credits 是去重后新任务的预留上限，reserved_credits 是已有预留。未指定单价上限时新任务的金额未知。gflow 没有独立的只读视频报价命令，零上限也可能提交免费任务，因此演练不调用生成命令。在线提交由 gflow 的 --max-credits 核对 Flow 实时报价。

仅在取得明确付费授权后运行下一条命令。示例上限为每条 8 积分、累计 24 积分。

```sh
python3 scripts/render.py build/omni_jobs.json --state build/.render --authorize-spend --cap 8 --budget 24
```

每次启动前先锁定 SQLite 队列并预留整笔上限，再写 runs.jsonl。已预留的积分始终计入同一状态库的预算，发生中断也保留。实际账单由人工确认后补填，quoted_credits 仅表示服务报价。相同任务不重复提交。每镜最多尝试三次，到达上限后由人选择简化动作或改拍结果。只有与内置基准内容核对通过的题目可以用 --trial 1 至 5，每轮独立限制三次。不同项目应使用不同状态库，续跑时不要切换或删除状态库。

## 断线处理

```sh
python3 scripts/render.py build/omni_jobs.json --state build/.render --status
python3 scripts/render.py build/omni_jobs.json --state build/.render --check TASK
python3 scripts/render.py build/omni_jobs.json --state build/.render --download TASK
```

将 TASK 换成队列里的完整摘要。队列 reserved 表示结果待核实。日志会保留 reserved 或 interrupted 和已收到的素材 ID。先确认原进程已停止。查询使用 gflow data media --check，下载使用 gflow download，不提交生成。没有收到素材 ID 时，先在 gflow data list videos 或 Flow 历史中核实对应关系，再分别给查询和下载加 --media-id ID。工具不会按时间或标题猜测。已知 ID 冲突时会拒绝下载。

已有本地成片时可直接关联。核实镜头归属后执行下列命令。已有文件内容不同会停止，请先备份并检查残缺文件。

```sh
python3 scripts/render.py build/omni_jobs.json --state build/.render --recover TASK /path/to/take.mp4
python3 scripts/render.py build/omni_jobs.json --state build/.render --place
```

恢复会校验视频流并更新原记录。按原授权参数重跑可继续剩余任务。默认只保留状态目录中的 MP4。--place 单独使用只复制已完成的任务，也可以和授权提交一起使用，逐条复制到清单指定的 videos/镜号.mp4。不会覆盖剪辑师已有的不同版本。归位和可读性检查均不能替代镜头验收。

若平台已明确确认任务失败且无成片，核对账单后才使用 --confirm-failed TASK 关闭中断记录。预留和尝试次数保留，不能用此命令重新扣费或自动重试。之后由人用 runs.py review 填写拒绝原因和费用。仍不确定时继续保留 interrupted。

## 本地修复 Flow 的 AAC 尾段

新下载或恢复的镜头需要 FFmpeg 和 ffprobe。两轨从零开始、只有一条视频和一条 48 kHz AAC 音轨、音轨由完整的 1024 采样包组成，且仅比画面多出 20 毫秒以上、最多两个包时，工具会按画面结束时间截断音频并修正末包播放时长。修复使用流复制，不重新编码。队列中的原片保存在同目录的 `<任务摘要>.original.mp4`，归位使用复核后的 MP4。其他时差留给质检，不自动移动对白或补音。

已有文件可单独处理，无需任务库、网络或积分。

```sh
python3 scripts/render.py product.mp4 --align-audio product-aligned.mp4
python3 scripts/audit_pack.py product-aligned.mp4 --out-dir qa-aligned --json
```

当返回 `aligned: false` 时，输入不满足自动裁尾条件，不写输出，请检查返回的原文件。已有不同内容的输出不会被覆盖。此操作只处理轨道长度，口型同步仍需独立检查。
