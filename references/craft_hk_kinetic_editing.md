# 港式动作与情绪剪辑工艺卡（HK Kinetic Editing & Editorial Graph）

> **验证状态**：`UNVERIFIED`（剪辑文法增益待通过 `eval/render_loop/` 3–5 镜连贯粗剪序列盲测实证转正）。
> **核心理念**：真实电影工业中，仅不到 15% 的镜头靠末帧延续（`frame_handoff.py`），**85% 以上的叙事能量来自剪辑点（Cut）的碰撞**。本工艺卡将单镜串行接力升维为可被 `scripts/edit_check.py`、`scripts/compile_manifest.py` 与 `scripts/rough_cut.py` 执行的**剪辑文法图谱（Editorial Shot Graph）**。

---

## 1. 动作重叠剪辑（Action Overlap / Double-Take）— 专治 AI 动作发软

AI 生成的扇耳光、摔杯子、撞门、近身格斗往往缺乏物理重量感。借鉴成家班/洪家班“同一击在两个机位重叠 3–5 帧、打两次”的剪辑律：

- 对标记为 `impact_beat: true` 的强冲击点，自动拆分为双机位组合：
  - **机位 A（WS/MS）**：蓄力挥出 + 触碰瞬间（裁至触碰后 +2 帧）。
  - **机位 B（CU/ECU 低仰角）**：紧接回溯 **3–5 帧（`overlap_frames: 4`）** 重演触碰 + 受击甩头/瓷片炸裂，辅以脆响 SFX。
- **生成时长约束**：强冲击镜在 Prompt 中必须申请 **4–5s**（严禁仅生成 2s），以便后期裁掉 AI 前 0.4s 僵硬起幅与后 0.5s 物理崩坏，只保留最凌厉的 1.5–2.0s 打击段。

---

## 2. 动态节奏变速（Dynamic ASL & Speed Grammar）

严禁全片陷入 `5s + 5s + 5s + 5s` 的平均时长死水（会被 `edit_check.py` 拦截为 `ASL 节奏波形平直`）。采用**蓄力—碎切—留白**三段波形：

| 阶段 | 单镜成片时长 | 剪辑语法 |
|---|---|---|
| **对峙蓄力期** | `4.0–6.0s` | 稳镜压迫、90% 静止锚、前景遮挡压缩空气 |
| **冲突引爆前 3 秒（阶梯碎切）** | `2.5s → 1.2s → 0.6s` | 眼神 / 手指 / 茶杯 / 门把手极特写阶梯加速 |
| **最高潮冲击点** | `0.8–1.5s`（可 `speed: 0.75` 升格或抽格氛围） | 动作双拍重叠 + 强瞬态音效 |
| **冲击后呼吸留白** | `1.5s` | 猛切静止空镜或对手无声反应特写，释放情绪余震 |

---

## 3. J-Cut / L-Cut 声画错位剪辑 — 掩盖 AI 跨镜漂移的隐形神器

AI 视频硬切下一镜时，光影和微画风常有 ~0.3s 割裂感。用连续听觉流跨镜牵引注意力，可大幅提升观众对视觉微抖动的容忍度：

- **J-Cut（声先画后，`audio_pre_lap: 0.5–1.0`）**：下一镜的推门声、刹车声、金属摩擦声或冷笑台词，提前 0.5–1.0s 侵入当前镜尾。
- **L-Cut（画切声留，`audio_post_lap: 0.5–1.0`）**：当前角色说完狠话，画面已切到对手铁青的反应特写（Reaction Shot），狠话尾音仍在延续。

---

## 4. 轴线、景别阶梯与 AI 安全手柄预算（Trim Handles）

1. **180° 轴线与视线匹配**：双人对切必须标注 `subject` 与 `facing: L/R/C`（两人互看应一左一右）；追逐/位移必须标注 `motion_dir: L->R / R->L`，禁止无过渡突反。
2. **景别阶梯防跳切**：连续 ≥3 镜不得锁死同一景别；同主体相邻镜景别跨度应 ≥2 级（如 `WS → MCU` 或 `MS → ECU`），否则插入 **OTS / Insert / Reaction Shot** 破冰。
3. **AI 安全手柄（Trim Handles）**：AI 生成镜首尾各预留 **≥0.3–0.5s** 裁切余量（如生成 5s，标 `trim_hint: 0.5-3.5`），绝不把原始生成的首尾废帧直接拼入粗剪。

---

## 5. 全局声景与光影粘合层（`sound_bed` + `lighting_bible`）

在 `shots.md` 顶部可选声明全局声景与光影圣经，`compile_manifest.py` 会写入 `production_manifest.json` 与 `rough_cut.fcpxml`，`rough_cut.py` 可直接铺底：

```text
# sound_bed: {"name": "rain_neon_hum", "desc": "持续细雨打铁皮檐 + 远街潮湿车流 + 霓虹灯管微弱电流底噪", "gain_db": -22}
# lighting_bible: {"key": "冷青荧光灯 5600K 侧逆光", "rim": "暖红霓虹 2800K 点光勾边", "contrast": "高反差 4:1"}
```

---

## 6. 剪辑图谱序列头标准写法（兼容 `continuity_check.py` / `edit_check.py` / `compile_manifest.py`）

```text
# shot 1 / 4 | 场 1 茶餐厅卡座 | 衔接: —
# start state: 阿城坐在卡座左侧，指尖压着温热丝袜奶茶杯
# end state: 阿城把瓷杯缓缓推过桌面中线
# edit: {"scale": "MS", "facing": "R", "subject": "cheng", "cut_type": "l_cut", "trim_in": 0.5, "trim_out": 4.2, "audio_post_lap": 0.6}
# drama: {"scene_meat": "试探", "power_shift": "阿城先手施压", "info_gap": "杯底压着折叠录音纸条"}
Duration: 5 seconds. Aspect ratio: 9:16. One continuous shot.
...
```

交付前依次执行：
```bash
python3 scripts/edit_check.py shots.md --episode-end
python3 scripts/compile_manifest.py shots.md --out-dir dist/demo
python3 scripts/rough_cut.py dist/demo/production_manifest.json --videos-dir dist/demo/videos --out dist/demo/rough_cut.mp4 --dry-run
```
