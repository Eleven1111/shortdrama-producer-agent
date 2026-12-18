# 后期精剪、零算力修补与多模态独立审片协议（Post-Cut & Multimodal QA）

> 本卡覆盖 **Stage 3（定妆与听觉圣经）→ Stage 4（`preflight` + `animatic.py`）→ Stage 5（2 镜金丝雀试拍）→ Stage 6（批量渲染 + `0.5s` Micro-QA）→ Stage 7（`assemble.py`）→ Stage 8（`audit_pack.py` + §5 分级外科修复）→ Stage 9（`preflight --stage deliver` + 停机收口）**。

## 0. Stage 3–6 前置制作与试拍护栏（先锁圣经与 2 镜小样，再全片开跑）

1. **Stage 3 美术定妆与听觉圣经**：多镜批量生成前，必须先锁齐 **角色三视图 + 核心道具/环境母板（Asset SSOT，严禁把 `v1/` 素材混入 `v2/`）+ 1 张定调图**；同步完成 **每角色 1 句试音 WAV**（锁定唯一 `voice_id`、`pitch=0` 与固定基准 `emotion`）与 `flowmusic`（Lyria 3.5）真实配乐选曲（**严禁正弦波假 BGM**，提示词禁用真实作曲家姓名）。
2. **Stage 4 渲染前总闸门与动态分镜预演**：运行 `python3 scripts/preflight.py production_manifest.json --stage pre-render`（0 ERROR 后出批量首帧），随后默认执行 `python3 scripts/animatic.py production_manifest.json --out animatic.mp4`（0 视频 GPU，5 秒生成可读节奏预演供用户/盲审子代理验收；仅显式传 `--skip-animatic` 时跳过）。
3. **Stage 5 金丝雀试拍（2 镜 Motion Pilot）**：批量渲染全部镜头前，先抽取 **2 条最高风险镜头**（1 条正面开口对白特写 + 1 条高难度动作/道具交互镜），用 `0.5s` 间隔抽帧核验动态物理、微表演克制度（90% 静止锚）与无平台风控误杀后，再启动 Stage 6 全量渲染。
4. **Stage 6 单镜落盘即时 Micro-QA**：每条视频片段下载落盘后立即抽取 `0.5s` 帧图检查伪影/畸变；对含原生对白的 AI 片段跑 `gemini-3.5-transcribe`（或本地 ASR）核查音节口吃与吞字，趁页面/VM 还热当场触发单镜局部重抽（最多 3 次）。

---

## 1. Stage 7 EDL 精剪与电影级母带合成（`scripts/assemble.py`）

1. **强制压缩 AI 静态僵停**：AI 生成片段天生带起手停顿与结尾雕塑定格。成片送审前必须逐段裁除无信息静态持镜（单段空滞 **`≤2s`**），严禁为凑时长保留 `3–5s` 呆立/空廊/发呆尾帧。
2. **下刀前先查音轨能量包络 / 20ms 真实开口窗**：任何 `[EDL_TRIM]` 裁剪、Voice Rung 2 配音替换与字幕打点前，须先按 **`15–20ms` 步长提取原视频真实开口窗（`speech_spans.json`）** 并结合 `ffmpeg silencedetect` 对位（画外音/旁白镜须确认画面人物全程闭嘴），Gemini ASR 仅做整句逐字内容核对（避免让 LLM 输出逐字时间戳触发死循环或时间压缩），句首尾留 `≥100–150ms` 气口，**严禁按剧本字数估算硬贴导致音画口型脱节或盲剪切丢字**。
3. **多时间线字条日历算术闭环核验**：凡含倒叙、插叙或双线平行剪辑的成片，合成前必须对全部时间字条与结尾字卡做**日历算术闭环核对**（统一相对/绝对基准点，如 `10.29` → `四个月前·六月` → `三个月后·九月` → `10.29` → `10.30`），严禁相对时间与绝对月份自相矛盾。
4. **画面包装与时间交代红线（剧情/动画短片禁角标贴片）**：严格区分「新闻纪实片」与「剧情/2D 动画短片」——剧情/动画片**严禁**在画面角落叠加半透明黑盒 + 色条的新闻/PPT 式角标或剧情解说条（画面保持 100% 干净零贴片，`preflight.py` 会拦截 `badge_overlay=true`）；仅在必要的时间大跨度倒叙/回跳切点，改用 **`0.9s–1.1s` 纯黑底居中细体宽字距极简呼吸转场卡**（无边框、无色条、`0.22s` 淡入淡出，由 `scripts/assemble.py` 的 `cards` / `interstitial_before` 自动渲染）。
5. **成片封装硬指标**：由 `scripts/assemble.py` 统一输出严格 CFR（`24fps`, `VFR=0`）、零黑边（`cropdetect` 验证满幅）、音视频尾差 `<20ms`、48kHz 整数帧对齐母带及机器实测 `timeline_ledger.json`。

---

## 2. 零算力本地音画修补与电影级混音标配（优先于整条重抽 GPU）

1. **局部闪现 AI 乱码/水印**：若仅局部区域在短时段内闪现乱码或伪影，优先从**同镜相邻干净帧**裁取补丁做羽化静态 `overlay` 并 `-c:a copy`（无痕且不损原声），优于会糊画面的 `delogo` 与高成本整条重抽。
2. **电影级真配乐与 J/L-Cut 声画错位**：
   - **严禁用 Python 正弦波合成假 BGM**；短剧配乐优先调用 `flowmusic`（`Lyria 3.5` 纯器乐 WAV），且提示词**禁用真实作曲家/艺人姓名**（如 Hans Zimmer / Trent Reznor 会触发流式中止 `exit_code: 6`），只写纯器乐编排与情绪推进；
   - 剪辑合成标配真 **J-Cut / L-Cut 音轨交错**（紧凑对白交错 `0.15s–0.45s`，Stage 4 已预留静默反应镜/环境桥接的叙事场放开至 **`1.0s–3.0s`**，`adelay + afade + amix`），对白段自动压低配乐 `-7 dB`，高潮砸点前 2 秒一刀抽空配乐与轰鸣制造 `1–2s` 绝对死寂真空（Audio Drop），仅留单一清晰现实拟音。
3. **音频防双源冲突、ASR 口吃自动重试与响度收窄**：
   - 补录/叠加环境音或节拍音（如心电监护滴声、叩门声）前，先检查原片是否已有同类声源，**绝不双路叠加制造错拍**；
   - **原生语音口吃/漏字闭环重试**：对含原生对白的 AI 片段（如 `gemini-omni-1.2-flash` 偶发概率性音节口吃），渲染后用 `gemini-3.5-transcribe` 转写音轨并正则比对连续重复词或吞字漏词，命中即自动触发最多 **3 次重绘**（偶发审核误判则改写中性画面词后重试）；
   - 收敛全局响度动态：整体 `volumedetect` 目标 **`mean ≈ -20 dB`（或 `-17 ~ -16 LUFS`）、`peak ≤ -1.5 dBFS`（真峰值 `≤ -2.0 dBTP`）**，消除局部死静（`<-42 dB`）与 `0 dBFS` 爆音削波。

---

## 3. Stage 8 对抗式独立盲审、分级外科修复环与 Stage 9 交付收口

1. **禁止低清全片缩略图或 3 帧抽检替代连续动作核验**：所有新渲视频片段须先输出 `0.5s` 间隔抽帧图核验动作连贯性。
2. **一键产出高信噪比审计证据包（`scripts/audit_pack.py`）**：
   - 运行 `python3 scripts/audit_pack.py final.mp4 --out-dir audit_pack --manifest production_manifest.json --ledger final_timeline_ledger.json`，自动生成：① **物理探针 `physical_probes.json`**（SHA256 / CFR / 音画尾差 / 响度与削波 / `cropdetect` 黑边 / `freezedetect >2s` / `blackdetect` 闪黑 / `voice_cast_check` / `audio_dropouts`）；② **实体聚类高清横排对比图**（按 `refs` 分组产出 `qa_char_*.png`、`qa_prop_*.png`、`qa_loc_*.png` + `[REF]` 首格，及全片总览 `qa_all_shots_hd.png`）；③ **两段式精准 Seek 切点对照图**（`cuts/cut_NN_pair_*.png`，规避 `-0.04s` 关键帧四舍五入假对齐）；④ **对抗式盲审 Prompt 模板 `blind_audit_prompt.md`** 与 `audit_verdict_template.json`。
3. **强制独立盲审与分级外科修复环（零自审放行）**：
   - 将 `audit_pack` 交由**全新无上下文独立多模态子代理**按 C1–C5（技术响度 / 跨镜实体 / 时间线声线 / 音画切点 / 画面洁净零角标）对抗盲审，产出 `audit_verdict.json`（含 `independent_auditor: true` 与精确 `video_sha256`）。
   - 若判 **`FAIL`**：严格按序走**分级修复 + 五维降维止损**（详见 `references/continuity-av-protocol.md` §三.4）——① **Tier 1 零算力本地修补**（局部干净帧 `overlay` / 截留崩坏前的干净前段如前 3s 直接切镜 / 裁掉 >2s 静帧 / 改坏字卡 / 重换单句 TTS / 改 `timeline_ledger` 重混母带，成本 = 0 GPU）；② **Tier 2 定向单镜补拍**（仅重抽确认崩坏的 1–3 条镜头，严守单镜 3 次硬止损与结果态/遮挡/首尾帧降维）；修复重装后**必须把新版与改动摘要交回同一独立审片子代理做差异复审（Diff Re-Audit）**并更新最新 `video_sha256`，严禁无复审直接改完发货。
4. **Stage 9 交付门禁与资源停机收口**：
   - 执行 `python3 scripts/preflight.py --stage deliver --manifest production_manifest.json --video final.mp4 --verdict audit_verdict.json`，核验 `PASS` + `0 CRITICAL` + 实际成片 `SHA256` 完全匹配 + `active_gpu_sessions == 0` & `active_autopilot_jobs == 0`，全部绿灯后方可交付终片。连载竖屏剧批量导出前，叠加平台透明安全区蒙版抽检暗场噪点与 UI 遮挡。
