# Gemini Omni 1.2 Flash 方言与中文语音修复闭环（Gemini Omni Dialect）

> **上游对齐基准**：`gemini-omni-1.2-flash`（`google-genai >= 2.30.1` Interactions API，2026-12 核实）+ 多镜头中文真人口播实测闭环。

## 1. 核心能力与 API 规格（与 1.1 的关键升级）

| 能力轴 | Gemini Omni 1.2 Flash 规格 | 关键注意 |
|---|---|---|
| **单次时长** | T2V / 首帧 I2V / 图或视频参考 R2V：**`3–15s`**（默认 10s）；首尾帧插值（`--first-frame` + `--last-frame`）与视频续写（`--extend`）：**`3–10s`** | 续写累计总长上限 **`30s`**（非旧版 40s） |
| **画幅与分辨率** | 仅 **`16:9` 与 `9:16`**（无 `21:9`、无 `1:1`）；分辨率 `360p / 720p / 1080p / 4k` | 分辨率、画幅、超时均走 API 参数（`omni_jobs.json`），**不要把 `Preview at 360p` / `Seed 481923` 塞进正文噪声里** |
| **多模态参考** | `--image` 最多 **6 张**（**生成、编辑与续写均可用**）；`--video-reference` 在 3–10s 最多 3 段、11–15s 最多 1 段（仅限新生成） | 建议用 `--previous-interaction-id` 做同会话多轮编辑与续写，无需重复上传 |
| **地区限制** | 视频上传编辑/续写/参考在 EEA、瑞士、英国及部分美州不可用 | 若返回空输出（`total_output_tokens: 0`）优先排查区域限制 |

---

## 2. 写作原则：Write Less + 约束语言

Omni 继承了 Gemini 世界模型与推理能力：**不要写万字堆料长文**。漂移修复优先**补一条精准约束**，而不是拉长形容词。

1. **五维紧凑流**（推荐 80–220 英文词或等密度中文）：`[景别与运镜] + [主体] + [风格/情绪] + [光照来源与质感] + [音频与时间码]`。
2. **镜内切镜双模式（废除一刀切禁切教条）**：
   - **单拍/口播模式（`single`）**：适合口播唇形对齐或单动作覆盖镜，显式写 `Single continuous shot, no scene cuts.`，防止模型自行乱切；
   - **戏剧单元多切模式（`unit` · 剧情短剧推荐）**：单条 10–15s 声明同一时空光影（`One unified ... scene containing 2/3 purposeful film cuts with matched lighting and identical characters`），在 `[0-Xs]` 内编排 **2–3 个有叙事动机的切镜**（视线匹配切 / 声响极近景切 / 细节 Insert / 过肩反打），**严禁单条 10s 拆出 ≥4 个机械平视正反打**，亦禁裸写 `hard cut`。
3. **对白不加引号**：用冒号引出——`A woman says: 你终于来了。`（引号极易诱发模型渲染错误字幕）。中文口播每镜控制在 **24–35 字 / 8–10s（3.3–3.8 字/秒）**；剧情片留足呼吸停顿。
4. **镜内时间码**：`[0-4s] ... [4-8s] ... [8-12s] ...`。
5. **负面极简（≤3 行）**与 **文字/防徽标互斥铁律**：
   - 不想要文字时独立成行：`No music.` / `No subtitles.` / `No on-screen text or watermarks.`；
   - 若本镜要求画面出现可读文字，**必须删掉 `No text overlays`**，改写范围化正向锁（如 `The red sign is the only text in frame.`），指定汉字须先做道具图资产锁；
   - 规避诱发品牌圆标回召的场景词（如 `dealership glass facade`），改用 `minimalist architectural gallery, completely blank matte bare walls with zero wall badges`。
6. **跨镜接续**：禁止写自然语言祈使句（`must match shot 1`）；改用 `--previous-interaction-id`、或用 `scripts/frame_handoff.py` 抽取上一镜真实末帧 PNG 挂 `--first-frame` / `--image`；**换场景的镜不要串 Extend 链**。
7. **带水印参考图重绘**：先本地裁剪去角标，传 `image/jpeg` 且指定输出 `image/jpeg`；重绘词禁写 `"remove watermarks"` / `"erase text"`（易触发安全拦截），改用正向背景补全重绘。
8. **Google Flow 网页端运行 Omni 1.2 实操防雷表（2026-12 实测）**：
   - **防黑边**：竖屏 `9:16`（无论在正文声明还是由 API/Manifest `aspect_ratio` 参数传入）均严禁写 `cinematic / 35mm / film grain / anamorphic`（极易触发黑边），首句固定 `Full-frame 9:16 vertical grounded live-action ..., edge to edge, no bars, no border`；
   - **安全词与隐性风控/超时转译**：禁用人物年龄数字、`girl / 少女`、`throat / trap`、`passionate kiss ... bed`，**且负面词中亦严禁写 `no blood / no gore`（风控分类器对词元本身拦截，无论是否带 `no`）**；武侠制敌改写 `blades locked at chest-to-chin height`，亲密戏改写 `translucent crimson curtain silhouettes + rack focus to burning candles`；遇到高烈度情绪词/血色词诱发 Flow 隐性超时时，立即软化（如 `piercing crimson` → `stark red glow`、`devastating` → `heavy / stunned`、`suffocating` → `tense / hushed`）；
   - **首帧绑定 1fps 必检红线与 2 单元金丝雀**：在 Flow `Frames` 模式下批量上传/选图后，出片首步必须抽 1fps 联图核对 **`t=0.0s` 首帧与目标 `kf_NN.jpg` 完全一致**（防选择器折叠外静默绑错图），同步核验 ① 手持道具未消失 ② 零仙侠花瓣/刀光 VFX ③ 无游戏背后追尾跑图卡顿 ④ 无黑边且 A/V 同步；**首帧模式下正文只写 `t=0` 之后的运动与变化，禁重定义冲突静态景别**。
   - **防烧字/断口型/三脚架与 `NPOV` 演播室经验（2026-06/12 实测观察）**：视频正文严禁残留 `4100K` 色温值、`#RRGGBB`/`#FAB` Hex 色号、括号场景标签与机位 `tripod / locked tripod`；单句对白内部**禁写省略号（`...`/`…`）或句中句号**（易半句断口型，改用逗号或拆句）；历史实测中 Flow 对新闻主播台/频道 Logo 背景墙等布景易触发 `NPOV` 拦截（具体以当期平台政策为准，合规审查优先于包装策略），演播室包装/字条建议留给 Stage 7 后期合成干净底板。

---

## 3. 成本纪律与自检门禁

先跑 `360p`（2 镜金丝雀预览）验证构图与原声，再批量升 `1080p` / `4k`。交付前执行：

```bash
python3 scripts/omni_check.py <prompts.txt> --version 1.2-flash          # T2V/I2V/R2V (3-15s)
python3 scripts/omni_check.py <prompts.txt> --version 1.2-flash --mode fl2v   # 首尾帧/续写 (3-10s)
python3 scripts/flow_batch.py lint <prompts.txt> --json                  # 预扫 Flow 风控高敏词（资金/密钥/扫走/否定血腥等）
python3 scripts/flow_batch.py plan production_manifest.json --out flow_batch_plan.json  # 单波次全量提交计划（离线 dry-run）
python3 scripts/flow_batch.py verify production_manifest.json --clips-dir clips --json  # 并行校验分辨率/帧率/时长/首帧 RMSE
```

---

## 4. 中文口播错读与跨镜音色修复闭环（Voice Rung 2 · 实测沉淀）

当 `360p` 样片或 `1080p` 初片出现 **中英混读错字**（如 `X8 → N8`）、**跨镜变声** 或 **吞字含混** 时，**停止重抽 Omni 视频赌概率**，保留实拍嘴部动作帧，切入以下四步闭环：

1. **原片唇动窗提取与彻底静音**：按 `15–20ms` 步长计算原音 RMS（`-34` ~ `-36 dB`，合并 `≤0.14s` 碎片）输出 `speech_spans.json`；终混时原视频轨**必须彻底静音（`-an`）**，严禁留低音量原声底噪（会漏出旧错读鬼音）。
2. **统一 Voice Design 干声（`gemini-3.8-flash-tts`）**：锁死唯一 `<VOICE_ID>` 整句合成：
   - **严禁在文本首位（index 0）放 `<short pause>`**（会诱发「嗯/啊/把」前置气声杂音），仅限句中意群间使用；
   - **严禁正文写拼音**，慎用 `speech_metadata.style` 拉丁带调拼音；遇同元音并音塌缩（如「第一」读成「底」），用中文空格拆开写 **`"第 一，"`** + `read exact text verbatim with zero added filler particles`。
3. **限幅对位（`atempo ∈ [0.90, 1.06]`）与混音**：严禁 `>1.06x` 加速（挤扁介音）；略超时优先微扩尾端借入静默呼吸窗（与下一子句至少留 `0.08s` 隔离），无窗可借则重录更紧凑干声；纯器乐配乐（如 `lyria-3.5`，`-18 dB`）通过 `ffmpeg sidechaincompress` 闪避人声；导出固定 CFR `24fps`、响度 `I: -19..-17 LUFS`、`max_volume ≤ -1.5 dB`。
4. **三层语音门禁 + 新鲜上下文 C1–C5 盲审**：
   - **L1** `gemini-3.5-transcribe` 逐字词级转写（抓错漏字）→ **L2** 多模态音频理解全轨听审（抓 BGM 掩蔽与瞬态含混）→ **L3** 亲自试听终混含乐切片；
   - 终版 MP4 交由无修改记忆的独立代理核验 **C1（CFR/黑帧/静帧/响度）· C2（主体一致）· C3（语音吻合）· C4（口型与切点）· C5（全帧+4×局部放大零字幕零徽标）**，全过方可交付。
