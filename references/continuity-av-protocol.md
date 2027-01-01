# 跨镜视听连续性协议（Visual + Voice Continuity Protocol）

> **核心结论**：
> 1. **画面一致性靠图不靠嘴**（实证：87.32% 真实多镜资产带参考图，46.8% 角色资产带 `_vN` 状态版本）。
> 2. **声音一致性靠声纹/角色实体不靠图**（实证：仅绑静帧图片跨 3 镜生成有声视频，同一角色基频随机漂移 `88Hz → 103Hz → 118Hz`，等同每镜换配音演员）。

---

## 一、视觉身份四级阶梯（优先取最高可用阶梯并登记）

| 阶梯 | 锚定方式 | 适用与纪律 |
|---|---|---|
| **Rung 1** | 平台原生角色实体（如 Flow `@Name` / Seedance 角色库 / Kling Elements） | 跨镜首选，可同时锁脸、服装与音色 |
| **Rung 2** | **三面板设定图**（正面全身 · 背面全身 · 面部特写，中性灰底、均匀平光） | 无原生实体时的标准方案；命名 `char_<剧>_<名>_v1` / `prop_*` / `loc_*`。**重要细分**：三面板图只用于 Stage 3 美术定妆与图像模型出各镜首帧；**喂给 Seedance / Kling 等视频参考槽时，须裁切或改用单人单态纯净参考图（防模型生成双胞胎或分屏重影）** |
| **Rung 3** | 已接受镜头的真实抽帧（由 `scripts/frame_handoff.py` 抽取末帧 PNG） | 仅用于无缝接续/构图锚，警惕把上一镜裁边/伪影带入下一镜 |
| **Rung 4** | 纯文本角色卡（`<<<name>>>` 逐字复用） | **无法防跨镜换脸**，仅限单镜或无参考槽模型 |

### 1.1 状态演进与资产母板铁律（Asset SSOT + 版本隔离）
- **角色状态演进**：角色受伤、淋湿、换装时，通过图生图编辑三面板设定图生成 `_v2 / _v3`：
  - 必含 `consistently across ALL panels (front full-body, back full-body, close-up face)`；
  - 逐项列出不改项（pose / framing / 未变服装），加 `COLOUR GRADE — match reference 1:1`。
- **核心道具与高频场景母板（Asset SSOT）**：凡跨越 **`≥3` 镜**的关键道具（如包裹纸箱、核心药盒/注射笔）或高频室内墙面/窗台（如暖气片墙体、走廊门牌与电梯相对位置），**禁止各镜独立文生图抽首帧**；必须先定稿唯一母板图（`master_prop_*` / `master_loc_*`），再结合前镜实拍验证帧（`scripts/frame_handoff.py`）与母板 `--ref` 链式生成下镜首帧。**大空间按机位站点拆分**：广角与近景缺乏共享视觉锚点的大场景须按覆盖站点拆为 `loc_<场>_<站>`；固定相对方位锚（`Fixed layout: ...`）优先用于 Stage 3 母板生成与 Stage 4 导演意图层，进入首帧 I2V/Frames 视频正文时仅保留运动过程中仍须维持的相对空间关系（与首帧减法原则保持一致）。
- **Stage 3 分层垫图链与群演合成母板**：复杂首帧按 `Pass 1 角色定妆` + `Pass 2 无人带生活痕迹空景（lived-in clutter）` → `Pass 3 [参考图]+[关系指令]+[新情境]` 合成，避开单次生图注意力互相抢占；多图参考按「高优先级槽放核心人脸与主道具、低优先级槽放氛围色调」排序（2026-12 核实：Google Flow 已公告 Nano Banana Pro 于 2026-12-22 退役，当前在役图像端点为 Nano Banana 3 / 2 Lite / 2.1，且图像生成受每日配额管理，0 积分不等于不限量，具体槽位上限以当期端点说明为准）；80% 满意的首帧优先用**无序列表（`- 改项`）局部会话编辑**而非盲目重抽。在 Veo 3.1 `Ingredients` 3 槽上限下需同框多名固定配角时，将已定妆的单人干净图（从三视图裁出单姿）拼成一张中性底 **Composite Group Plate** 占 Slot 2，保住主角独占 Slot 1，严禁用文字重捏脸。
- **情绪物件渐变态锁**：承担主题回收的情绪物件（如磨损的照片、渐暗的灯芯、褪色的贴纸）须按剧情阶段预先生成渐变态母板（`master_prop_<name>_v1/_v2/_v3`），每镜显式绑定当前阶段版本，严禁全片复用同一初态或结尾突现新物件。
- **严禁跨版本混用旧底图**：项目升级或重拍（如 `v1/` → `v2/`）时，**绝对禁止**在新版本中直接复用旧版本的人脸/关键帧底图（会导致同一主角在单镜彻底换演员）；若需复用构图，必须用当前版本正典角色母板重绘新首帧。

### 1.2 用户自带素材绑定（正面枚举 `keep`，极少写 `not inherit`）
实证（61,554 条图像 prompt）：`45.4%` 逐项枚举保留项，`0.1%` 列排除项。**真实人物授权前置**：绑定任何真人照片或肖像素材前，须先核验主体授权与使用许可边界，禁止未经授权使用公众人物或未成年人肖像。收到用户素材先建绑定表：`标签(原样顺序) | 唯一角色 | 生效时段 | 必须保留(逐项) | 不继承(仅背景/姿势)`。人物参考图默认保留**完整可见人物**（脸/发型/身材/全部服装鞋履配饰），不擅自换装或缩窄为只看脸。**真人照片 / `@me` 角色实体「少写五官词 = 更高相似度」（适用 Omni / Veo / Runway / Vidu / Wan I2V；MiniMax H3 Ref2VA 例外，须按 H3 方言卡详写与参考图一致的外貌）**：绑定真实照片或 Rung 1 角色实体后，上述模型视频正文避免再细描脸型/眼型/下颌（文字会与参考图权冲突把脸拉回大众均值），只重申服装与当前状态；写实非偶像题材可附 `Keep natural, realistic body proportions; do not slim or beautify`。参考图与首尾帧在部分平台互斥，互斥时统一走多槽参考。

### 1.3 参考图权限分层与具名 LOCK 块
- **权限分层**：参考图决定**外貌、服装与空间身份**；Prompt 正文决定**光线、色调、运动与表演**（多图按优先级排序，冲突时身份优先）。
- **具名 LOCK 块（按需从圣经摘 2–4 把）**：`FACE LOCK` / `LIGHT LOCK` / `DIALOGUE LOCK` / `HEIGHT LOCK` / `TEXT LOCK`（画内可读文字白名单 + 可读时摄影机锁定）/ `KIT OVERRIDE`。

### 1.4 未揭示态 Start Frame 协议与平台风控降级路径
- **首帧零剧透铁律**：`i2v` / `Frames` 起手帧**严禁画成双人面对面对峙/结果态**（0 秒剧透锁死演技）。首帧必须停留在未揭示态——前景遮挡（红纱/门框）、3/4 侧颜或背侧大纵深、动作发力前一瞬间。
- **平台 `prominent people` 风控核验与合规降级路径**：当 Google Flow 等平台的 Video `Ingredients` 对中性灰底三面板真人图触发 `prominent people` 拦截时，**先人工核验素材授权与合规性**——若平台明确拒绝未获授权真人素材，暂停使用并改换获准素材或原创虚构角色（切勿把技术降级等同于合规放行）。确认素材合规且仅因正面证件照构图触发风控后，再走标准降级：
  1. 用免费文生图/图生图（如 `nano2`）以角色+场景参考图合成**带真实场景光影的 3/4 侧脸/背侧未揭示态首帧**（规避正脸大特写）；
  2. 视频端切入 `Frames` 模式（`Start Frame`），后续相邻单元严格用 `scripts/frame_handoff.py` 抽上一单元实拍末帧接续，收尾段可叠 `End Frame (FL2V)` 精准闭合；
  3. 当平台风控迫使放弃原生声纹实体（Voice Rung 1）且多镜出现音色漂移时，不再盲目重抽视频，直接切入 **Voice Rung 2 外部统一 TTS 干声对位替换**。

---

## 二、声纹一致性三级阶梯（Voice Identity Lock · 多镜有声短剧必选）

| 阶梯 | 锁音机制 | 适配平台 / 工具 |
|---|---|---|
| **Voice Rung 1（原生声纹绑定）** | 平台角色实体预设音色，或参考音频槽绑定唯一干声样本 | Google Flow (`gflow character create --voice`) · Seedance 2.5 (`@Audio N`) · MiniMax H3 (`<Audio N>` + `(S1)`) · Kling 3/4 Elements |
| **Voice Rung 2（外部统一 TTS + 对位替换）** | 用固定 `<VOICE_ID>`（中文电影情绪戏优先 **MiniMax `speech-02-hd`**；口播/双语备选 `gemini-3.8-flash-tts` / `gflow narrate`）整片统配干声，静音原片（`-an`），按 `15–20ms` 音量活动窗估计与 `atempo ∈ [0.90, 1.06]` 唇动对位混音，并跑 `scripts/voice_cast_check.py` 阻断串戏 | Gemini Omni 1.2 中文对白闭环（详见 `references/dialects/gemini-omni.md` §4）或任何音色漂移的后期抢救 |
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
4. **五维低成本降维止损矩阵与单镜 3 次硬止损（取代“原地堆词盲抽”）**：
   - **单镜 3 次硬止损**：第 1 次按标准提示词生成 → 若崩坏，第 2 次按下方五维降维改写构图/时长/锚点 → 若第 3 次仍不达标，立即触发降维替代（切空镜、插特写或改音画分层），绝不为单个边缘镜头无限烧 GPU。
   - **五维降维优先序**（由低成本到高成本）：
     1. **拆镜与截留可用前段（Split & Salvage）**：单镜 `>6s` 后段漂移或双人同框“两张脸融合”→ 拆为 A/B 单人正反打并缩至 `3–5s`；**若 6s 成片在第 4s 才崩坏，直接保留前 3s 干净画面并在第 3s 切入另一机位，绝不整条重抽**。
     2. **结果态替代（Result State · 专治物理穿模与“成功偏置”）**：液体倾倒穿模、高速打斗滑冰、握手六指粘连，或模型触发“成功偏置”（写失败动作反生成成功）→ 改用**「起势镜 + 遮挡/黑帧 + 结果态镜」**硬切跳过接触过程。
     3. **遮挡与裁切（Occlusion & Reframe）**：手指融化、拥抱穿透或大角度转头换脸 → 裁切至胸以上中近景，用门框/桌沿/背影遮挡接触点，将接触点写死（`手指紧扣杯柄` 而非 `手靠近杯子`），并把**人脸转角锁在 `≤30°` 内**。
     4. **首尾帧锚定（Keyframe Anchoring）**：动作抽搐、运镜偏离终点、空间瞬移或 I2V 擅自乱切 → 图像模型先产高一致首帧+尾帧交由支持 FL2V 的模型求解路径（严守各模型 FL2V 互斥与时长红线，见 `references/dialects/other-models.md`）。
     5. **音画彻底分轨（Audio-Visual Decoupling）**：口型漂移、串嘴、音效延迟或乱码字幕 → 显式禁字幕杂字、弃用原生乱轨，切入 Voice Rung 2 统一 TTS（画外/遮挡镜）或口型覆写（正面露嘴精修），精准文字 UI 与 1–3s J/L-Cut 全部移交 Stage 7 时间轴统一合成。
   - 续写接错起点 → 换真实末帧观测态；脸/服越续越糊 → `re-anchor` 回正典图；屏幕方向翻转 → 锁轴线三件套；跨镜变声/错读 → 切入 Voice Rung 1/2。
5. **Google Flow（`ego-browser`）批量出首帧与视频实测防坑铁律**：
   - CLI 子命令为 `ego-browser nodejs < script.mjs`（非 `run`），API 用 `taskSpace()` + `page.click()` + `page.keyboard.insertText()`（非 Playwright `locator`）；
   - 清空与触发生成必须走真实指针点击 `button[aria-label="Clear prompt"]` 与 `button[aria-label="Start generation"]`（DOM 内裸 `.click()` 易被 React 吞掉）；点击生成前须显式断言当前处于目标 **Image / Video** 模式；
   - **角色首帧必绑参考图**：多镜角色首帧必须将 `char_*.jpg` 三视图上传绑定至 Flow Ingredients，**严禁仅靠文本抽卡**（必致跨镜换脸或错戴眼镜）；
   - **Start Frame 防图文串号与索引错位**：选首帧须在弹窗内用 `Search assets` + `[role="option"]` 精确选中目标卡名，下载视频前切至 `Videos` 页签并按独立完成卡片匹配（严禁仅凭列表顶部顺序拉取导致 off-by-one 错位）；筛选新成图锁定 **`naturalWidth >= 1000 && naturalHeight >= 500`**（防误抓 `528×528` 粉色加载动画）；
   - **超时与多文件下载阻塞**：遇隐性超时立即软化提示词内高敏动作词；批量下载若触发浏览器“允许多个文件下载”权限弹窗，立刻暂停交用户点允许再续跑。
6. **跨文件实体英文命名锁与防 O(n²) 浓缩上下文卡**：
   - 同一角色或核心物件在跨镜/跨文件 prompt 中必须使用**唯一英文正典名**（例如统一 `tomato sauce` 禁混用 `ketchup`），避免视频模型拆裂为不同物体；可在分镜文件顶部声明 `# entity glossary: {"tomato sauce": ["ketchup"]}`，由 `scripts/continuity_check.py` 自动扫命名漂移；
   - 长片分镜按单元产出时，向本单元仅传递**浓缩上下文卡**（风格/空间朝向/角色态/物件渐变态/上一单元终态基准），**禁止反复通读膨胀中的整份分镜全文**（防 O(n²) 上下文膨胀与超时）。
7. **工具可执行风险标记与返修重抽影响账本**：质检发现的生成或后期风险，直接以 `[GENERATE: ...]` / `[POST-EDIT REDLINE: ...]` 标在对应镜号或后期清单上，不回头破坏已定稿剧情。多轮返修前运行 `python3 scripts/flow_batch.py diff-plan --prev old_manifest.json new_manifest.json` 产出 `KEEP / CHECK / REGENERATE / GENERATE` 账本（区分“仅加固词微调/上镜终态波及只需核验”与“核心变更必须重抽”）；分镜可选声明 `# cast: [...]` 由 `scripts/continuity_check.py` 校验出镜对齐与双手动作前的道具收纳。

## 四、跨场回切与精确数据（Stage 4–8）

拍摄前把反复出现的人、物、位置和剧情数字登记到 `compile_manifest.py --sidecar` 的 `shots.<id>.post.continuity`。以下是车站与回忆之间的一次交叉剪辑。

```json
{
  "shots": {
    "shot_01": {"post": {"continuity": {
      "track": "platform.now", "start": {"bag": "bench", "gate": "open"},
      "end": {"bag": "traveller"}, "facts": {"train": "G15"},
      "decreasing": {"depart_in_s": [90, 85]}, "render": "post"
    }}},
    "shot_02": {"post": {"continuity": {
      "track": "platform.yesterday", "start": {"bag": "locker"}
    }}},
    "shot_03": {"post": {"continuity": {
      "track": "platform.now", "start": {"bag": "traveller", "gate": "open"},
      "overlay": {"train": "G15"}, "decreasing": {"depart_in_s": 70}, "render": "post"
    }}}
  }
}
```

- `track` 默认 `main`。同时空回切沿用原轨，即使隔了多镜。每个 `start` 字段与当前轨最后记录比对，`end` 只更新镜内实际变化的字段。未出现的字段沿用旧值。回忆、跨日或新一轮计时另起轨道。
- `facts` 是全片不变的口径。对白、旁白、字卡按同一键名、单位和精度登记。固定屏显用 `overlay`，与同名事实相互核对。数值变化用 `increasing` 或 `decreasing`，写单值或按时间排列的采样数组，允许持平。屏显和计数必须声明 `render: "post"`，在后期合成，勿交给视频模型绘字。
- `scripts/continuity_contract.py` 随 preflight 按剪辑顺序检查。字卡可用 `cards[].post.continuity`。自定义 `timeline` 拆分复用素材时，用每个片段的 `timeline[].continuity` 完整替换该镜约定。旧清单无声明仍可运行。
- 检查只覆盖声明。Stage 6 逐镜回看首尾和接触动作，Stage 8 独立比对终版屏显、对白和时间码。发现实拍状态与约定不符，记录具体帧，修正素材或剪辑后复核。通过声明检查不代表已完成合成、OCR 或口播识别。

### 固定机位的实拍屏幕或标牌

让模型保留正对镜头的空白平面。后期可用已有的 Pillow + FFmpeg 烧入确定的读数。给同一条 `post` 或重剪片段添加 `screen_boxes`，从对应的 `continuity` 中取值。示例为赛场记分牌。

```json
{
  "continuity": {"track": "set2", "increasing": {"score": [7, 8, 9]}, "render": "post"},
  "screen_boxes": {"score": [0.38, 0.26, 0.24, 0.12]},
  "review_motion": "查队员经过时是否遮挡计分牌"
}
```

区域按最终画幅的左、上、宽、高给出 0–1 比例。每个字段对应一个固定暗底白字区域，数列按帧等分，最多 32 个值且每值至少一帧。固定文字用 `overlay`。需要非等分变化时先按动作拆段。跟踪、斜透视或遮挡画面请使用外部合成后回看，省略 `screen_boxes` 只做声明检查。视觉检查必须核实文字、遮挡和数字的真实变化。
