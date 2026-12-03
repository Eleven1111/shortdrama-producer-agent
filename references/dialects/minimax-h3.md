# MiniMax H3 方言规范（Base / Ref2VA · ComfyUI 实测对齐）

> **依据**：`MiniMax-AI/MiniMax-H3` 官方 `h3-prompt-writing` 规范 + 2026-11-24 Colab A100 ComfyUI PRISM int8（6 步）实测。与 Omni「写少不写多」相反，**MiniMax H3（尤其 Ref2VA）需要 300–500 英文词的详尽显式描述，且正文外貌必须与 `<Picture 1>` 逐项吻合**。

## 1. 平台与硬件规格

| 承载端 | 时长与帧率 | 分辨率与参考配额 | 关键限制 |
|---|---|---|---|
| Hailuo 3.0（官方端） | `5–15s`，`24fps` | 最高 2K（`2560×1440`），最多 12 参考文件（9 图 + 3 视频 + 3 音频） | 同轨立体声（对白/SFX/环境/配乐同一推理） |
| ComfyUI / Colab 自托管（PRISM int8 6 步） | `5–15s`，`24fps`（`length = s*24+1`） | 按 `megapixels`（如 `0.4MP`）与参考图画幅比例自适应，AAC 32kHz | **需 CUDA ≥8.0 且驱动 ≥580（支持 L4 / A100 / H100，不支持 T4）**；无独立 `negative_prompt` 框 |

---

## 2. 两套官方结构（按模式二选一）

### A. Base 模式（T2VA / I2VA / FL2VA / L2VA）
首行写帧对齐指令（T2VA 省略），空一行后接固定三段：
- **I2VA 首行**：`For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.`
- **FL2VA 首行**：`How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the 0.00-second mark of the target video; Picture 2 (from Shot N) aligns with the S.SS-second mark of the target video.`
- **L2VA 首行**：`How the reference pictures align with the target video — <Picture 1> (from [Shot N]) aligns with the S.SS-second mark of the target video.`
- **固定三段**：`integrated_multimodal_description:` → `overall_soundscape:` → `non_diegetic_music:`。

### B. Ref2VA 全参考模式（固定六段顺序，全英文正文）
1. `subject_definitions:` — 逐行定义 `<Subject N>` / `<Picture N>` / `<Video N>` / `<Audio N>`（仅作外观来源的图片直接写在 `<Subject N>` 内，不单开 `<Picture N>` 行；`<Video N>` 与 `<Audio N>` 独立编号）。
2. `summary:` — 以任务前缀开头（`[reference generation]` / `[keyframe completion]` / `[video editing]` / `[video continuation]` / `[audio reuse]` / `[audio reference]`，多关系用 ` + ` 拼接）。
3. `retention_analysis:` — 标明每资产保留级别（视觉：`fully_preserved` / `partially_preserved` / `attribute_transfer` / `weak_reference`；音频：`fully_copy` / `partially_copy` / `reference` / `weak_reference`）。
4. `detailed_description:` — 1–2 句整体风格光影 + `[Shot 1]` / `[Shot 2] At MM:SS.mmm, the camera cuts to...` 时间线融合动作、运镜、声音与对白。
5. `overall_soundscape:` — 环境声、物理动作音效与人声汇总。
6. `non_diegetic_music:` — 非剧情配乐；不需要时显式写 `No non-diegetic background music; only natural diegetic ambience and speech.`。

---

## 3. 独有语法与实测红线

1. **英文正文 + 原语言对白标签**：正文必须全英文，仅对白/歌词放入 `<d>[Language] 原文</d>`（无引号、不翻译），发声角色配稳定 ID `(S1)` / `(S2)`：
   - 例：`The young woman with a low, steady voice (S1) says: <d>[Chinese] 你终于来了。</d>`
   - **旁白闭嘴锁**：必须写 `says in an off-screen voiceover` + `while his/her lips remain completely closed`。
   - **对白预算**：中日文约 **4–5 字/秒**（10s ≤45 字，12s ≤55 字），超长易句尾发糊或截断。
2. **切镜时间戳**：`[Shot 1]` **不写时间戳**；`[Shot 2+]` 必须写 `At MM:SS.mmm` 且严格递增小于总时长（禁残留 Seedance 的 `hard cut`）。
3. **运镜自然句**：将 `Push In / Pull Out / Pan / Truck / Tilt / Tracking Shot / Static Shot` + 可选幅度/速度融入英文句子，禁止写 `mm / ° / f/N` 数值。
4. **参考图贴合红线**：**必须先亲眼看 `<Picture 1>` 再写 `<Subject N>`**——正文对发型、衣服、配饰的描写若与参考图冲突，H3 会丢弃参考图按文字重画；未入画道具勿打 `<Subject N>` 标签；Ref2VA 篇幅甜点 **300–500 英文词**。
5. **正向纯净画面锁**：因 ComfyUI PRISM 无独立负面框，防字幕/水印/多出路人必须作为正面句写入 `detailed_description`。
6. **时长配额纪律（防后段幻觉）**：故事片单动作、反应、过门或插入镜**优先贴 `5–6s` 下限**；仅当同场含连贯对白或多拍调度且必须锁死同人同景时才用 `8–12s`。严禁把 3 秒就能演完的动作硬拉 `10–12s`（后半段极易触发道具瞬移/翻倍、换脸与黑屏）。

---

## 4. 校验与下游渲染桥接

```bash
python3 scripts/h3_check.py <prompts.txt> --mode ref2va -s 10
# 导出批处理清单交由下游 shortdrama-h3-render（先 --dry-run 确认算力再启动 GPU）
python3 scripts/compile_manifest.py <shots.md> --out-dir <out_dir>
```
