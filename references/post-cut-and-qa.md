# 后期精剪、零算力修补与多模态独立审片协议（Post-Cut & Multimodal QA）

> 本卡覆盖 **Stage 3（定妆与听觉圣经）→ Stage 4（`preflight` + `animatic.py`）→ Stage 5（2 镜金丝雀试拍）→ Stage 6（批量渲染 + `0.5s` Micro-QA）→ Stage 7（`assemble.py`）→ Stage 8（`audit_pack.py` + §5 分级外科修复）→ Stage 9（`preflight --stage deliver` + 停机收口）**。

## 0. Stage 3–6 前置制作与试拍护栏（先锁圣经与 2 镜小样，再全片开跑）

1. **Stage 3 美术定妆与听觉圣经**：多镜批量生成前，必须先锁齐 **角色三视图 + 核心道具/环境母板（Asset SSOT，严禁把 `v1/` 素材混入 `v2/`）+ 1 张定调图**；同步完成 **每角色 1 句试音 WAV**（锁定唯一 `voice_id`、`pitch=0` 与固定基准 `emotion`）与 `flowmusic`（Lyria 3.5）真实配乐选曲（**严禁正弦波假 BGM**，提示词禁用真实作曲家姓名）。
2. **Stage 4 渲染前总闸门与动态分镜预演**：运行 `python3 scripts/pipeline.py run --stage 4 --manifest production_manifest.json`（一次性聚合 `scripts/preflight.py` 与 `scripts/flow_batch.py` 风控扫词，0 ERROR 后出批量首帧），随后默认执行 `python3 scripts/animatic.py production_manifest.json --out animatic.mp4`（中间预演 `--encoder auto` 在 macOS 自动优先 `h264_videotoolbox` 且并行分段渲染；母带 `scripts/assemble.py` 仍保持 `libx264` 质量参数不变；仅显式传 `--skip-animatic` 时跳过）。
   - **Stage 4.5 出片前关键帧实体一致性盲审**：全部首帧落盘后、提交任何视频生成前，先运行 `python3 scripts/pipeline.py keyframe-audit production_manifest.json --out-dir keyframe_audit` 生成拼版总览图、资产对照图、日历核验与敏感词清单，交独立审片员提前拦下角色眼镜/服饰、道具贴纸/键帽错字、昼夜光影与木桌/会议桌等 C2/C3/C5 静态硬伤（零视频返工成本），并以 `scripts/pipeline.py keyframe-verdict-check` 放行。
3. **Stage 5 金丝雀试拍（2 镜 Motion Pilot）**：批量渲染全部镜头前，先抽取 **2 条最高风险镜头**（1 条正面开口对白特写 + 1 条高难度动作/道具交互镜），用 `0.5s` 间隔抽帧核验动态物理、微表演克制度（90% 静止锚）与无平台风控误杀后，再启动 Stage 6 全量渲染。
4. **Stage 6 单镜落盘即时 Micro-QA 与单波次并行核验**：批量渲染前先用 `scripts/flow_batch.py plan` 生成单波次提交计划（自动接入 `scripts/pipeline.py cache` 内容哈希缓存，返工/重跑跳过未变更 `HIT` 镜）；成片落盘后先跑 `scripts/flow_batch.py verify` 并行核查分辨率、帧率、时长与 `t=0.0s` 首帧像素 RMSE（模型仅复核异常项与 `0.5s` 抽帧），对含原生对白的 AI 片段跑 `gemini-3.5-transcribe`（或本地 ASR）核查音节口吃与吞字，趁页面/VM 还热当场触发单镜局部重抽（最多 3 次）。

---

## 1. Stage 7 EDL 精剪与电影级母带合成（`scripts/assemble.py`）

1. **强制压缩 AI 静态僵停（含广告落版自动豁免）**：AI 生成片段天生带起手停顿与结尾雕塑定格。剧情片成片送审前必须逐段裁除无信息静态持镜（单段空滞 **`≤2s`**），严禁为凑时长保留 `3–5s` 呆立/空廊/发呆尾帧。**商业广告例外**：`content_type` 为 `ad`/`branded_drama` 的尾镜 `≤4.0s` 或显式标注 `role: "end_card" | "packshot" | "cta_card" | "落版"` 时，`scripts/audit_pack.py` 自动按已申报静止落版豁免 `FREEZE_HOLD`（显式设 `allow_static_hold: false` 时仍严格报错）。
2. **下刀前先查音轨能量包络 / 20ms 音频活动窗**：任何 `[EDL_TRIM]` 裁剪、Voice Rung 2 配音替换与字幕打点前，须先按 **`15–20ms` 步长估计原声活动时间（`speech_spans.json`）** 并结合 `ffmpeg silencedetect` 对位（画外音/旁白镜须确认画面人物全程闭嘴），Gemini ASR 仅做整句逐字内容核对（避免让 LLM 输出逐字时间戳触发死循环或时间压缩），句首尾留 `≥100–150ms` 气口，**严禁按剧本字数估算硬贴导致音画口型脱节或盲剪切丢字**。
3. **多时间线字条日历算术闭环核验**：凡含倒叙、插叙或双线平行剪辑的成片，合成前必须对全部时间字条与结尾字卡做**日历算术闭环核对**（统一相对/绝对基准点，如 `10.29` → `四个月前·六月` → `三个月后·九月` → `10.29` → `10.30`），严禁相对时间与绝对月份自相矛盾。
4. **画面包装红线：禁用装饰角标 vs 单列法定 AI 标识**：严格区分「新闻/PPT 式装饰角标（`post.badge_overlay`）」与「法定 AI 生成内容标识（`compliance.ai_disclosure`）」——前者在剧情/动画/广告片中均继续禁止（`preflight.py` 硬拦截 `badge_overlay=true`）；后者作为独立必需层按 **GB 45438-2025** 校验与放行（第 0 秒起于画面边角、字高 ≥ 短边 5% 即 1080 宽竖屏 ≥54px、持续 ≥2s、含“生成”或“合成”字样），由 `scripts/compliance_check.py` 与 `scripts/assemble.py` 协同把关。时间大跨度倒叙/回跳切点仍使用 **`0.9s–1.1s` 纯黑底居中细体宽字距极简呼吸转场卡**（无边框、无色条、`0.22s` 淡入淡出）。
5. **成片封装硬指标**：由 `scripts/assemble.py` 统一输出严格 CFR（`24fps`, `VFR=0`）、零黑边（`cropdetect` 验证满幅）、音视频尾差 `<20ms`、48kHz 整数帧对齐母带及机器实测 `timeline_ledger.json`。

---

## 2. 零算力本地音画修补与电影级混音标配（优先于整条重抽 GPU）

1. **局部闪现 AI 乱码/水印**：若仅局部区域在短时段内闪现乱码或伪影，优先从**同镜相邻干净帧**裁取补丁做羽化静态 `overlay` 并 `-c:a copy`（无痕且不损原声），优于会糊画面的 `delogo` 与高成本整条重抽。
2. **电影级真配乐与 J/L-Cut 声画错位**：
   - **严禁用 Python 正弦波合成假 BGM**；短剧配乐优先调用 `flowmusic`（`Lyria 3.5` 纯器乐 WAV），且提示词**禁用真实作曲家/艺人姓名**（如会触发流式中止 `exit_code: 6` 的人名/片名，由 `scripts/preflight.py` 硬拦截），按 `references/scoring-and-sound-design.md` 的六大第一性原理声学原型编写纯器乐提示词，并通过 `scripts/score_spotting.py` 输出切点梳状滤波 BPM、对白气口地图与 Spot SFX 感知峰值落点；
   - 剪辑合成标配多 Cue 分幕配乐（`audio_spotting.cues`）、Spot SFX 感知峰值前移对位（`audio_spotting.sfx_cues`，`onset = hit_s - peak_offset_s`）、真 **J-Cut / L-Cut 音轨交错**（紧凑对白交错 `0.15s–0.45s`，Stage 4 已预留静默反应镜/环境桥接的叙事场放开至 **`1.0s–3.0s`**，`adelay + afade + amix`），对白段自动采用 **前瞻 `0.20s` / 回弹 `0.30s` 平滑闪避** + **`2.6 kHz -3.0 dB` 对白频段让位 EQ** + `<32 Hz` 超低频清理，高潮砸点前 2 秒带 `15ms` 防咔哒斜坡抽空配乐与轰鸣制造 `1–2s` 绝对死寂真空（Audio Drop），仅留单一清晰现实拟音；可传 `--export-score-stem` 同步导出纯配乐分轨供 Stage 8 独立听审。
3. **音频防双源冲突、ASR 口吃自动重试与响度收窄**：
   - 补录/叠加环境音或节拍音（如心电监护滴声、叩门声）前，先检查原片是否已有同类声源，**绝不双路叠加制造错拍**；
   - **原生语音口吃/漏字闭环重试**：对含原生对白的 AI 片段（如 `gemini-omni-1.2-flash` 偶发概率性音节口吃），渲染后用 `gemini-3.5-transcribe` 转写音轨并正则比对连续重复词或吞字漏词，命中即自动触发最多 **3 次重绘**（偶发审核误判则改写中性画面词后重试）；
   - 收敛全局响度动态：整体 `volumedetect` 目标 **`mean ≈ -20 dB`（或 `-17 ~ -16 LUFS`）、`peak ≤ -1.5 dBFS`（真峰值 `≤ -2.0 dBTP`）**，消除局部死静（`<-42 dB`）与 `0 dBFS` 爆音削波。

---

## 3. Stage 8 对抗式独立盲审、分级外科修复环与 Stage 9 交付收口

1. **禁止低清全片缩略图或 3 帧抽检替代连续动作核验**：所有新渲视频片段须先输出 `0.5s` 间隔抽帧图核验动作连贯性。
2. **一键产出高信噪比审计证据包（`scripts/audit_pack.py`）**：
   - 运行 `python3 scripts/audit_pack.py final.mp4 --out-dir audit_pack --manifest production_manifest.json --ledger final_timeline_ledger.json`（内部已对独立 FFmpeg 探针、分段抽帧与切点对照图多线程并行加速，产出与串行完全一致），自动生成：① **物理探针 `physical_probes.json`**（SHA256 / CFR / 音画尾差 / 响度与削波 / `cropdetect` 黑边 / `freezedetect >2s` / `blackdetect` 闪黑 / `voice_cast_check` / `audio_dropouts`）；② **实体聚类高清横排对比图**（按 `refs` 分组产出 `qa_char_*.png`、`qa_prop_*.png`、`qa_loc_*.png` + `[REF]` 首格，及全片总览 `qa_all_shots_hd.png`）；③ **两段式精准 Seek 切点对照图**（`cuts/cut_NN_pair_*.png`，规避 `-0.04s` 关键帧四舍五入假对齐）；④ **对抗式盲审 Prompt 模板 `blind_audit_prompt.md`** 与 `audit_verdict_template.json`。
   - 长片/多场次可追加 `python3 scripts/pipeline.py scene-audit` 按场次并行切分盲审任务，并用 `scripts/pipeline.py scene-merge` 合并结果；**任一审片员交回裁决前须先自跑 `scripts/pipeline.py verdict-check`**，避免缺 `MM:SS` 时间戳或字段导致 Stage 9 打回返工。
3. **强制独立盲审与分级外科修复环（零自审放行）**：
   - 将 `audit_pack` 交由**全新无上下文独立多模态子代理**按 C1–C5（技术响度 / 跨镜实体 / 时间线声线 / 音画切点 / 画面洁净零角标）对抗盲审，产出 `audit_verdict.json`（含 `independent_auditor: true` 与精确 `video_sha256`）。
   - 若判 **`FAIL`**：严格按序走**分级修复 + 五维降维止损**（详见 `references/continuity-av-protocol.md` §三.4）——① **Tier 1 零算力本地修补**（局部干净帧 `overlay` / 截留崩坏前的干净前段如前 3s 直接切镜 / 裁掉 >2s 静帧 / 改坏字卡 / 重换单句 TTS / 改 `timeline_ledger` 重混母带，成本 = 0 GPU）；② **Tier 2 定向单镜补拍**（仅重抽确认崩坏的 1–3 条镜头，严守单镜 3 次硬止损与结果态/遮挡/首尾帧降维）；修复重装后**必须把新版与改动摘要交回同一独立审片子代理做差异复审（Diff Re-Audit）**并更新最新 `video_sha256`，严禁无复审直接改完发货。
4. **Stage 9 交付门禁与资源停机收口**：
   - 执行 `python3 scripts/preflight.py --stage deliver --manifest production_manifest.json --video final.mp4 --verdict audit_verdict.json`，核验 `PASS` + `0 CRITICAL` + 实际成片 `SHA256` 完全匹配 + `active_gpu_sessions == 0` & `active_autopilot_jobs == 0`，全部绿灯后方可交付终片。连载竖屏剧批量导出前，叠加平台透明安全区蒙版抽检暗场噪点与 UI 遮挡。

## 4. v5.3 实剪与终版复核

### 选材先于装配

1. 剪辑者先静音看一遍生成素材。记录有效动作的首尾、反应开始的瞬间、穿模或重复动作的区间。把相同信息的镜头并排比较，允许完全舍弃。关键选择优先看被改变的人。试两种剪法，比较保留对白和仅用动作时的理解差异。长镜、节拍整齐或刻意留白都有成立的可能。
2. 在分镜里用 `# edit: {"trim_in":0.6,"trim_out":3.1,"target_duration_s":2.5,"reason":"停笔后才发现身后的人"}`。入出点是源素材秒数，目标镜长是创作意图。保留原声时用 `keep_native_sfx_gain`。标记复杂交互用 `review_motion`。用 sidecar 覆盖时，`post.trim_in/trim_out` 优先于 `editorial`。
3. 重排、舍弃、交叉剪辑请明确列出 `timeline`，例如 `[{"id":"shot_01","ss":0.5,"dur":2.2},{"id":"shot_03","ss":1,"dur":0.8,"reason":"先听见门响再看听者"},{"id":"shot_01","ss":3.1,"dur":1.2}]`。可逐段写 `target_duration_s` 和 `continuity`。显式时间线需包含需要的字卡。EDL 和 FCPXML 是源镜头顺序的粗剪参考，重剪以时间线、预演及母带账本为准。生成时长与入选时长分开核验。
4. 配音 `t0/t1` 相对裁后的首个入选片段。复用同一素材时只在首次出现安排该镜配音。跨镜声音须显式声明 `budget_extra_s` 。字幕随对白延续至反应镜，遇字卡会停止并提示复核，后续镜头需要独立对白时分配不同镜号。变速请在外部预处理素材后复核时序。`20ms` 是音量检测步长，不能据此宣称口型精准。
5. 对照 `physical_probes.json` 的 `cut_review` 复看成片。6 段以上且至少 80% 基本整段使用，或实剪超过目标一帧时，比较更短版再说明取舍，无须为降低比例硬剪。统计口径是选用片段，无法统计素材内部自动生成的切点。

### 终审顺序与交付

- **首看**只交付终版视频给独立观众。记录能复述的因果、角色选择和情绪转折，再读证据包。非叙事作品按目标体验判断。
- **画面复核**对照 `cut_review.state_checks` 的期望和 `motion_*.jpg`。接触动作、数字变化需逐帧回看原片，抽帧图只提供索引。遇到形变，优先切出问题区间，补反应或结果镜。
- **听审**对每个 `native_audio` 条目先单听保留的干声，再听对应混音。即使 ASR 报无语音也要检查意外对白、语言重叠、重复拟音。污染则替换环境底、重混。保留中间 WAV 到复核完成。
- **配音抽查**用 `scripts/dialogue_sync.py` 将首尾等距最多 5 条配音与终版波形对比，搜索排程附近 ±1.25 秒。正值表示晚。可信偏差绝对值超过 120 ms 时阻止放行。静音、缺文件、低相关、重复波形标为 `inconclusive`，须复听。另查实际字幕首尾与可见嘴形。刻意无声作品可在创作时声明 `meta.intentional_silence=true`。
- **交付**用同一清单合成和审片。依照 `blind_audit_prompt.md` 将 `audit_verdict_template.json` 另存为同目录 `audit_verdict.json`。逐项填写片中 MM:SS 与具体验证结果。独立审核者亲自确认后才把默认的 PENDING 和 false 改为 PASS 和 true。交付前在裁决的 `teardown` 中记录实际的 `active_gpu_sessions` 和 `active_autopilot_jobs`。未核实不填零。无法独立审核时按待审报告，不能自签。探针命中严重问题需修复后重跑。成片、清单、探针变更后旧裁决失效。离线检查能确认文件、时码和字段，无法鉴定审片者身份或代替审美判断。
