# 跨镜视听连续性协议（Visual + Voice Continuity Protocol）

> **核心结论**：
> 1. **画面一致性靠图不靠嘴**（实证：87.32% 真实多镜资产带参考图，46.8% 角色资产带 `_vN` 状态版本）。
> 2. **声音一致性靠声纹/角色实体不靠图**（实证：仅绑静帧图片跨 3 镜生成有声视频，同一角色基频随机漂移 `88Hz → 103Hz → 118Hz`，等同每镜换配音演员）。

---

## 一、视觉身份四级阶梯（优先取最高可用阶梯并登记）

| 阶梯 | 锚定方式 | 适用与纪律 |
|---|---|---|
| **Rung 1** | 平台原生角色实体（如 Flow `@Name` / Seedance 角色库 / Kling Elements） | 跨镜首选，可同时锁脸、服装与音色 |
| **Rung 2** | **三面板设定图**（正面全身 · 背面全身 · 面部特写，中性灰底、均匀平光） | 无原生实体时的标准方案；命名 `char_<剧>_<名>_v1` / `prop_*` / `loc_*` |
| **Rung 3** | 已接受镜头的真实抽帧（由 `scripts/frame_handoff.py` 抽取末帧 PNG） | 仅用于无缝接续/构图锚，警惕把上一镜裁边/伪影带入下一镜 |
| **Rung 4** | 纯文本角色卡（`<<<name>>>` 逐字复用） | **无法防跨镜换脸**，仅限单镜或无参考槽模型 |

### 1.1 状态演进与资产母板铁律（Asset SSOT + 版本隔离）
- **角色状态演进**：角色受伤、淋湿、换装时，通过图生图编辑三面板设定图生成 `_v2 / _v3`：
  - 必含 `consistently across ALL panels (front full-body, back full-body, close-up face)`；
  - 逐项列出不改项（pose / framing / 未变服装），加 `COLOUR GRADE — match reference 1:1`。
- **核心道具与高频场景母板（Asset SSOT）**：凡跨越 **`≥3` 镜**的关键道具（如包裹纸箱、核心药盒/注射笔）或高频室内墙面/窗台（如暖气片墙体、走廊门牌与电梯相对位置），**禁止各镜独立文生图抽首帧**；必须先定稿唯一母板图（`master_prop_*` / `master_loc_*`），再结合前镜实拍验证帧（`scripts/frame_handoff.py`）与母板 `--ref` 链式生成下镜首帧。
- **情绪物件渐变态锁**：承担主题回收的情绪物件（如磨损的照片、渐暗的灯芯、褪色的贴纸）须按剧情阶段预先生成渐变态母板（`master_prop_<name>_v1/_v2/_v3`），每镜显式绑定当前阶段版本，严禁全片复用同一初态或结尾突现新物件。
- **严禁跨版本混用旧底图**：项目升级或重拍（如 `v1/` → `v2/`）时，**绝对禁止**在新版本中直接复用旧版本的人脸/关键帧底图（会导致同一主角在单镜彻底换演员）；若需复用构图，必须用当前版本正典角色母板重绘新首帧。

### 1.2 用户自带素材绑定（正面枚举 `keep`，极少写 `not inherit`）
实证（61,554 条图像 prompt）：`45.4%` 逐项枚举保留项，`0.1%` 列排除项。收到用户素材先建绑定表：`标签(原样顺序) | 唯一角色 | 生效时段 | 必须保留(逐项) | 不继承(仅背景/姿势)`。人物参考图默认保留**完整可见人物**（脸/发型/身材/全部服装鞋履配饰），不擅自换装或缩窄为只看脸。参考图与首尾帧在部分平台互斥，互斥时统一走多槽参考。

### 1.3 参考图权限分层与具名 LOCK 块
- **权限分层**：参考图决定**外貌、服装与空间身份**；Prompt 正文决定**光线、色调、运动与表演**（多图按优先级排序，冲突时身份优先）。
- **具名 LOCK 块（按需从圣经摘 2–4 把）**：`FACE LOCK` / `LIGHT LOCK` / `DIALOGUE LOCK` / `HEIGHT LOCK` / `TEXT LOCK`（画内可读文字白名单 + 可读时摄影机锁定）/ `KIT OVERRIDE`。

### 1.4 未揭示态 Start Frame 协议与平台风控降级路径
- **首帧零剧透铁律**：`i2v` / `Frames` 起手帧**严禁画成双人面对面对峙/结果态**（0 秒剧透锁死演技）。首帧必须停留在未揭示态——前景遮挡（红纱/门框）、3/4 侧颜或背侧大纵深、动作发力前一瞬间。
- **平台 `prominent people` 风控降级路径**：当 Google Flow 等平台的 Video `Ingredients` 对中性灰底三面板真人图触发 `prominent people` 误杀（或正脸大特写首帧撞拦截）时，立即走标准降级：
  1. 用免费文生图/图生图（如 `nano2`）以角色+场景参考图合成**带真实场景光影的 3/4 侧脸/背侧未揭示态首帧**（规避正脸大特写）；
  2. 视频端切入 `Frames` 模式（`Start Frame`），后续相邻单元严格用 `scripts/frame_handoff.py` 抽上一单元实拍末帧接续，收尾段可叠 `End Frame (FL2V)` 精准闭合；
  3. 当平台风控迫使放弃原生声纹实体（Voice Rung 1）且多镜出现音色漂移时，不再盲目重抽视频，直接切入 **Voice Rung 2 外部统一 TTS 干声对位替换**。

---

## 二、声纹一致性三级阶梯（Voice Identity Lock · 多镜有声短剧必选）

| 阶梯 | 锁音机制 | 适配平台 / 工具 |
|---|---|---|
| **Voice Rung 1（原生声纹绑定）** | 平台角色实体预设音色，或参考音频槽绑定唯一干声样本 | Google Flow (`gflow character create --voice`) · Seedance 2.5 (`@Audio N`) · MiniMax H3 (`<Audio N>` + `(S1)`) · Kling 3/4 Elements |
| **Voice Rung 2（外部统一 TTS + 对位替换）** | 用固定 `<VOICE_ID>`（中文电影情绪戏优先 **MiniMax `speech-02-hd`**；口播/双语备选 `gemini-3.8-flash-tts` / `gflow narrate`）整片统配干声，静音原片（`-an`），按 `15–20ms` 实测开口窗与 `atempo ∈ [0.90, 1.06]` 唇动对位混音，并跑 `scripts/voice_cast_check.py` 阻断串戏 | Gemini Omni 1.2 中文对白闭环（详见 `references/dialects/gemini-omni.md` §4）或任何音色漂移的后期抢救 |
| **Voice Rung 3（纯文本音色规格块 · 兜底）** | 固定写明年龄/音区/质地/咬字/节奏规格并逐镜复制 | 仅无音频槽且不走后期配音时使用；**交付须显式标注「跨镜声线存在漂移风险」** |

### 2.1 多角色配音「一角一音色」硬绑定铁律（`scripts/voice_cast_check.py` 强制门禁）
- **全局唯一 `voice_id`**：每位说话角色必须分配独立 `voice_id`，**严禁不同角色共用同一音色靠 `pitch` 变调冒充**（如老陈与安全官共用同一音色加 `pitch=-3` 必导致串戏）。
- **同角色跨镜锁死三参数**：同一角色全片锁死 `pitch=0`、单一稳定 `emotion` 基准与紧区间语速（`speed ≤ 1.12`），严禁在 `happy / surprised / sad` 与大幅 `pitch` 间跳切；同一角色的**第一人称旁白（`_VO`）与画内对白必须共用完全一致的 `voice_id / pitch / emotion`**。
- **声场 EQ 护声线**：视频通话/暗房耳麦/大厅混响等场景声场处理须温和（如扬声器 `200–5500Hz`），严禁极端窄带滤波破坏原音色辨识度。
- **中文引擎实测优先序**：多角色情绪对白与黑色悬疑独白优先 **MiniMax `speech-02-hd`**（母语咬字与贴窗稳定）；若用 `gemini-3.8-flash-tts` 须严查慢速超窗与生僻词吞字，全片合成后必须逐条过 Gemini ASR 复检并跑 `python3 scripts/voice_cast_check.py <manifest.json> --require-asr`。

**通用声音纪律**：
- `same_pass` 模型（Seedance / Omni / H3 / Kling 3+ / Wan 2.6+）：写封闭声音时间线（对白 + 关键 SFX + 跨镜一致环境底声），**显式声明本镜无配乐**（配乐留到后期统一混音，防剪辑点硬切断拍）；
- `silent` 或弱音频模型（Runway 默认 / Pika / Vidu）：声音段写职责说明，后期统一配声；
- 中文对白预算：Seedance/H3 约 `4–5 字/秒`，Omni 实拍口播约 `3.3–3.8 字/秒`。

---

## 三、序列协议、观测终态与失败图谱

1. **三行序列头（多镜短剧必填，供 `scripts/continuity_check.py` 校验）**：
   ```text
   # shot N / total | 场 X | 衔接: <延续|时间跳跃|转场特写> from shot N-1
   # start state: <一句话起态>
   # end state: <一句话终态（下一镜承接）>
   ```
   可选附加 `# start continuity: {"prop.key":"table"}` / `# end continuity: {...}` 结构化 JSON 行，做严格状态冲突硬门禁。
2. **已接受实拍像素覆盖计划态**：续写前优先用 `scripts/frame_handoff.py` 抽取上一镜已接受 `.mp4` 的真实末帧 PNG 并目验像素终态；**未亲眼看到的像素状态不以高置信度写进 canon**。
3. **五种续写模式**：`seamless`（同镜开放运动延长）· `intentional next`（换场重开，回正典参考图）· `bridge`（首尾帧过渡）· `repair tail`（仅修尾段）· `re-anchor`（续写漂移时回到正典设定图，禁用输出帧级联）。
4. **失败快速定因表**（重抽前先定位修复变量）：
   - 续写接错起点 → 换真实末帧观测态；动作重演/提前剧透 → 查节拍桶排除项；
   - 脸/服越续越糊 → `re-anchor` 回正典图；屏幕方向翻转 → 锁轴线三件套；
   - 跨镜变声/错读 → 切入 Voice Rung 1/2（不再盲目重抽视频）。
5. **Google Flow（`ego-browser`）批量出首帧与视频实测防坑铁律**：
   - CLI 子命令为 `ego-browser nodejs < script.mjs`（非 `run`），API 用 `taskSpace()` + `page.click()` + `page.keyboard.insertText()`（非 Playwright `locator`）；
   - 清空与触发生成必须走真实指针点击 `button[aria-label="Clear prompt"]` 与 `button[aria-label="Start generation"]`（DOM 内裸 `.click()` 易被 React 吞掉）；点击生成前须显式断言当前处于目标 **Image / Video** 模式；
   - **角色首帧必绑参考图**：多镜角色首帧必须将 `char_*.jpg` 三视图上传绑定至 Flow Ingredients，**严禁仅靠文本抽卡**（必致跨镜换脸或错戴眼镜）；
   - **Start Frame 防图文串号与索引错位**：选首帧须在弹窗内用 `Search assets` + `[role="option"]` 精确选中目标卡名，下载视频前切至 `Videos` 页签并按独立完成卡片匹配（严禁仅凭列表顶部顺序拉取导致 off-by-one 错位）；筛选新成图锁定 **`naturalWidth >= 1000 && naturalHeight >= 500`**（防误抓 `528×528` 粉色加载动画）；
   - **超时与多文件下载阻塞**：遇隐性超时立即软化提示词内高敏动作词；批量下载若触发浏览器“允许多个文件下载”权限弹窗，立刻暂停交用户点允许再续跑。
6. **跨文件实体英文命名锁与防 O(n²) 浓缩上下文卡**：
   - 同一角色或核心物件在跨镜/跨文件 prompt 中必须使用**唯一英文正典名**（例如统一 `tomato sauce` 禁混用 `ketchup`），避免视频模型拆裂为不同物体；可在分镜文件顶部声明 `# entity glossary: {"tomato sauce": ["ketchup"]}`，由 `scripts/continuity_check.py` 自动扫命名漂移；
   - 长片分镜按单元产出时，向本单元仅传递**浓缩上下文卡**（风格/空间朝向/角色态/物件渐变态/上一单元终态基准），**禁止反复通读膨胀中的整份分镜全文**（防 O(n²) 上下文膨胀与超时）。
7. **工具可执行风险标记**：质检发现的生成或后期风险，直接以 `[GENERATE: ...]` / `[POST-EDIT REDLINE: ...]` 标在对应镜号或后期清单上，不回头破坏已定稿剧情。
