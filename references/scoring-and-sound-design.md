# 电影级配乐、心理声学混音与点乐协议（Scoring & Sound Design）

> **核心结论**：
> 1. **配乐不是单曲循环壁纸，而是隐形叙事者**。全片按心理转折切分为多段 `Cue`（`M1 / M2 / M3`），而非拿一条 WAV `-stream_loop -1` 从头铺到尾。
> 2. **留白与频段让位决定电影感上限**：`1–4 kHz` 永远属于人声对白；高潮前 1–2 秒抽空全频（Audio Drop）比多叠三层铜管更有压迫力。
> 3. **零作曲家姓名红线**：`flowmusic`（Lyria 3.5）提示词严禁写入任何真实作曲家或电影名（必触发流式风控中止 `exit_code: 6`），一律改写为**第一性原理声学原语**（编配、音区、节奏脉冲、和声张力、空间混响与结构演进）。

---

## 一、电影配乐五大第一性原理铁律

1. **点乐进出律（Spotting & Entry/Exit Law）**：
   - **进场锚定心理转折而非单纯切镜**：音乐应在角色内心动摇、信息揭示或潜台词浮现的一拍悄然滑入（常藏在关门声、脚步声或一句关键对白之下），严禁无动机从 `0.0s` 满编齐奏。
   - **多 Cue 分段与自然收束**：短片/短剧按幕次拆为 2–4 条短 Cue（`audio_spotting.cues`），用淡入淡出或静音空拍交接，严禁跨情绪幕强行循环同一条旋律。
2. **负空间与选择性减法律（Negative Space & Audio Drop）**：
   - 旋律乐句强制保留 **20–35% 休止呼吸**；高潮落点前 **0.5–2.0 秒**做选择性减法或绝对死寂真空（`silence_bed` / `silence_window_rel`），仅留单一现实拟音刺穿空气。
   - 切停音乐必须带 **`10–20ms` 微淡出**（防止数字咔哒爆音），结尾优先保留乐器自然余韵而非生硬一刀切。
3. **对白频段让位与平滑包络律（Dialogue-Frequency Pocket & Smooth Ducking）**：
   - **先编配避让，再频段雕琢，最后增益压低**：先用 `scripts/score_spotting.py` 标出对白密集区与 `≥1.2s` 开放气口，主旋律只进气口；混音层对配乐总线切去 `<32 Hz` 无用超低频（防手机外放破音）并在 **`2.6 kHz`（`1–4 kHz` 人声清晰度核心区）温和衰减 `-3.0 dB`**；对白闪避采用 **前瞻 `0.20s` 平滑斜坡下压 + 句尾 `0.30s` 平滑回弹**，彻底根除 `0ms` 硬阶跃抽吸感。
4. **动机经济与非叠层接力律（Motif Economy & Register Handoff）**：
   - 全片锁定 **1 个核心短动机（2–6 音）**，通过音区交接（低音大提琴 → 中音钢琴 → 高音弦乐/人声气声）与织体增减推进情绪；**同音区严禁同时叠两条独立前景旋律**（避免频段与和声互搏）。
5. **感知峰值前移对位律（Perceived-Peak Sync Law）**：
   - 任何带起音坡度（Attack Ramp）的音效或重击（如滑音、金属拉响、低频重砸、门栓弹开），其感知最高点滞后于文件起点 `peak_offset_s`。在 `audio_spotting.sfx_cues` 中必须按 **`onset_s = max(0, hit_s - peak_offset_s)`** 提前落点，而非把文件 `0.0s` 死贴画面撞击帧。
   - 节奏型剪辑（如动作/预告/港式动能剪辑）用 `scripts/score_spotting.py` 的 **0.01 BPM 梳状滤波相位拟合**对齐真实切点与 `impact_beat`；文艺/心理戏优先呼吸感与自由速度（`rubato`），拒绝机械卡点。

---

## 二、六大第一性原理配乐原型（Flow / Lyria 安全 · 零真实作曲家名）

> Stage 3 选曲与 `scripts/score_spotting.py` 均按戏剧意图路由至以下 6 类纯声学原型；单条 Cue 锁定 1 个主原型，切原型须在点乐表登记转折时码。

| 原型 ID | 戏剧触发与适用场景 | 速度 / 织体 / 和声力学 | 0–100% 结构弧 | FlowMusic 纯声学提示词骨架（零人名） |
|---|---|---|---|---|
| **`additive_ostinato`**（催眠叠层压迫） | 倒计时、追逐、宏大揭示、不可逆危机 | `68–90 BPM`（4/4）；小调 4 和弦循环不转调；2–4 音短固定音型每 4/8 小节叠层 | `0–20%` 单音+低频底 → `20–55%` 弦乐脉冲叠层 → `55–85%` 低音铜管+大鼓推压 → 高潮前 1 拍抽空 → `92–100%` 孤音余震 | `dark minimalist cinematic score, slow 78 BPM, low pulsing cello ostinato over deep sub-bass drone, gradual orchestral brass and taiko percussion layering every 8 bars, tense unresolved minor harmony, wide dark hall reverb, instrumental only, no vocals` |
| **`intimate_negative_space`**（留白与贴耳） | 独白、离别、雨夜、深夜回忆、克制文艺片 | `52–68 BPM` 自由速度；小调/多利亚；七和弦/挂留和弦不彻底解决；每小节 `≤4` 音 | `0–15%` 房间空气声 → `15–65%` 近距毛毡钢琴短句+`1.5–3s` 强制留白 → `65–88%` 高八度微变+极轻大提琴 → `88–100%` 单音自然衰减 | `intimate close-mic felt piano solo, sparse slow 58 BPM rubato, long silent pauses between delicate incomplete minor seventh phrases, subtle warm room tone and soft cello sustain underneath, muted highs, melancholic understated, instrumental only` |
| **`degrading_pulse`**（劣化机械脉冲） | 科技悬疑、人性暗面、商业阴谋、高压审讯 | `76–98 BPM` 严密机械量化（零摇摆）；极简 1–2 和弦+小二度不安叠音；严控峰值天花板不爆发 | `0–25%` 看似正常的干净钢琴+极轻电流嗡鸣 → `25–65%` 机械低频脉冲进场、钢琴渐暗微失真 → `65–90%` 干冷电子敲击高压维持 → `90–100%` 骤然切断留嗡鸣 | `cold suspenseful minimalist underscore, precise mechanical 86 BPM muted analog synth pulse, slightly detuned warm piano motif gradually darkening through low-pass filter, subtle electrical hum and dry industrial clicks, sustained uneasy tension without climax, instrumental only` |
| **`lyrical_handoff`**（旋律动机接力） | 情感成长、动画短片、回忆释放、温柔治愈 | `72–104 BPM`（4/4 或 3/4）；清晰可哼唱 2 小节动机，30% 休止呼吸，第三次陈述微变 | `0–25%` 独奏钢琴立动机 → `25–60%` 木管（长笛/单簧管）接力+暖弦乐托底 → `60–82%` 弦乐高音区全奏推向单峰 → `82–100%` 回归独奏钢琴收束 | `warm expressive chamber orchestral score, 84 BPM, clear lyrical piano motif handing off to gentle woodwinds and warm legato strings, natural breathing rests, single emotional swell at 75 percent then returning to solo piano, organic acoustic hall, instrumental only` |
| **`accumulating_suspension`**（悬置下行弦乐） | 宿命悲剧、时间流逝、失落沉思、缓慢崩塌 | `60–76 BPM`；下行低音阶（Chaconne）+ 延留音（Suspension）制造持续牵引感 | `0–30%` 独奏大提琴/中提琴下行基线 → `30–70%` 弦乐声部逐层叠加挂留和弦 → `70–90%` 饱和悲怆张力 → `90–100%` 抽离至孤弦余音 | `poignant minimalist string ensemble, 66 BPM, slow descending cello bassline with accumulating viola and violin harmonic suspensions, rich dark timber, restrained sorrowful momentum, intimate concert hall decay, instrumental only` |
| **`kinetic_displaced`**（错拍动能推进） | 港式动作/警匪、高能反转、凌厉快切、冲突爆发 | `108–132 BPM`；强弱拍错位重音（Syncopation）+ 紧绷弓弦顿音 + 实体打击乐 | `0–20%` 干脆节拍引子 → `20–60%` 错拍顿音弦乐与金属/鼓皮穿插 → `60–88%` 节奏密度翻倍直冲切点 → `88–100%` 干脆刹停（Hard Stop） | `kinetic high-tension thriller cue, 118 BPM, urgent staccato bowed strings with syncopated dry percussion hits and deep resonant drum accents, tight rhythmic drive, crisp sudden stop ending, modern film mix, instrumental only` |

---

## 三、机器可执行点乐与母带协议（Stage 4 → Stage 7 → Stage 8）

1. **Stage 4 自动生成点乐表**：
   ```bash
   python3 scripts/score_spotting.py production_manifest.json --out score_spotting.json
   ```
   输出切点梳状滤波拟合出的 **BPM / `t0_s` 候选**、**对白气口区间**、**原型推荐 + Flow 安全提示词** 与 **Spot SFX 感知峰值落点表**。
2. **`production_manifest.json` 扩展 `audio_spotting` 契约**（完全向下兼容单文件 `score_file`）：
   ```json
   "audio_spotting": {
     "archetype": "degrading_pulse",
     "dialogue_eq": true,
     "speech_duck_db": -7.5,
     "duck_pre_s": 0.20,
     "duck_post_s": 0.30,
     "target_lufs": -16.0,
     "true_peak_ceiling_db": -1.5,
     "cues": [
       {"id": "M1", "file": "audio/cue_m1.wav", "start_s": 0.0, "end_s": 22.0, "gain_db": -20.0, "fade_in_s": 0.8, "fade_out_s": 1.2, "loop": false},
       {"id": "M2", "file": "audio/cue_m2.wav", "start_s": 24.0, "end_s": 48.0, "gain_db": -18.0, "fade_in_s": 0.4, "fade_out_s": 2.0, "loop": true}
     ],
     "sfx_cues": [
       {"id": "door_lock", "file": "audio/sfx_lock.wav", "hit_s": 23.2, "peak_offset_s": 0.08, "gain_db": -3.0}
     ]
   }
   ```
3. **Stage 7 母带合成与分轨导出**：
   - `scripts/assemble.py` 自动执行：多 Cue 独立淡入淡出合成 → 平滑前瞻/回弹对白闪避与 `15ms` 防咔哒静音窗 → 对白频段让位 EQ（`highpass=32Hz` + `2.6kHz -3dB`）→ Spot SFX 感知峰值前移对位 → EBU R128 响度实测（`audio_lufs` / `audio_true_peak_dbtp` / `audio_lra_lu` 写入 `timeline_ledger.json`）。
   - 传 `--export-score-stem score_master.wav` 可同步导出纯配乐分轨，供 Stage 8 独立盲审员单独听审音乐连贯性与闪避自然度。
4. **Stage 8 声学与手机兼容门禁**：
   - `scripts/audit_pack.py` 同步探针 **EBU R128 LUFS / True Peak（`> -1.0 dBTP` 标红）** 与 **单声道折叠相位损耗（`mono_fold_db < -4.5 dB` 预警手机外放相位抵消）**。
   - 若 AI 原生片段对白与残余背景乐混在一起难以保留，优先切入 Voice Rung 2 外部统一 TTS 干声；确需剥离原片人声时，可于外部环境调用本地人声分离工具（如 `audio-separator` / BS-RoFormer）后重新入轨并回听检查漏音与相位。
