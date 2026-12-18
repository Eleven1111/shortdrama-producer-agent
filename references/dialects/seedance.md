# Seedance 2.0 / 2.5 方言与平台外壳（Seedance Dialect）

> **快照基准**：2026-12（结合 58.8 万条真实生产资产统计 + The Trigger `seedance_2_5` 实测 + 用户实测平台壳上限）。运行时如与平台 UI 冲突，**一律以 UI 为准**。

## 1. 平台外壳与能力边界

| 平台 · 版本 | 单次原生时长 | 扩展/长片 | 画幅 | 参考素材配额 | 证据分级 |
|---|---|---|---|---|---|
| Higgsfield · Seedance 2.0 | `4–15s` | — | `16:9 / 9:16 / 21:9 / 4:3 / 3:4 / 1:1` | 9 图 + 3 视频 + 3 音频 | `[实证][官方]` |
| Higgsfield · Seedance 2.5 | `≤30s` | 续写链 `≤60s` | 同上 | 扩至多模态多槽 | `[官方]` |
| Dreamina / 即梦 · Seedance 2.5 | `≤30s`（原生 4K / App 常见 720–1080p） | Long Video `5–180s`（beta，`[未验证]` 稳定性） | 同上 | **最多 50 个**（30 图 + 10 视频 + 10 音频 + 3D 白模导演台） | `[官方][报道]` |

- **默认保守值**：未知平台/版本时默认 `10–15s` + 匹配题材画幅（竖屏短剧 `9:16`，横屏 `16:9`，仅明确电影宽银幕才用 `21:9`），并标注为保守默认。
- **续写方向防歧义**：遇到「向前/向后续写」必须显式确认“新增片段放在原片之前还是之后”。

---

## 2. 字符数硬预算与压缩序（写之前先定预算）

- **Seedance 网页/平台壳硬上限：`5,000 字符`**（按 Python `len()` 字符计，不是 UTF-8 字节；严禁拿 `wc -c` 测中文）。
- **推荐正文区间**：单镜 `800–2,500 字符`，多镜单条 `2,000–4,500 字符`（绝对不超 `5,000`）。不再效仿内部工作室 API 语料的 12,000 字符巨无霸。
- **超限压缩序**（先删靠前项，以下六项**永不删**）：
  1. 先删参考图已承载的静态外貌/环境重复描写；
  2. 合并零散负面词为 3–5 条高信噪比定向约束；
  3. 精简氛围形容词堆叠；
  - **永不删**：① 规格头 ② 角色/道具/声纹锚点与权限声明 ③ 动作因果链与时间码 ④ 逐字台词 ⑤ 关键物理/文字白名单锁 ⑥ 同期声/无配乐与无字幕基线。

---

## 3. 语言、结构与实证约束基线

1. **双语原生支持（已废除旧版“100% 英文”教条）**：
   - **中文题材默认可直接写高密度中文正文**（The Trigger 实测静场 78% 全中文成立，且即梦/Seedance 2.5 对中文语境响应更准），对白用引号保留原口语语言；英文/欧美写实题材写英文正文。
2. **结构段与多镜写法**：
   - 推荐清晰段落：`STYLE` · `LIGHTING` · `SCENE CONTEXT` · `ACTIVE REFERENCES` · `OPTICS`（Seedance 原生可用视角度数 `47° / 29° / 84°`）· `CAMERA` · `ACTION TIMING` · `PHYSICS` · `AUDIO` · `NEGATIVE`。
   - 单条多镜通过 `0.0s–4.0s — ... HARD CUT at 4.0s` 控制节奏（实测平台 `multi_shots` 开关为 false，靠正文时间码切镜）；含硬切时规格头写 `Three shots, two hard cuts.`，**严禁同时写 `One continuous shot.`**。
3. **跨项目验证的 5 条基线约束**（按需选用，不机械堆砌）：
   - 同期声/禁配乐（`Diegetic sound only, no music` 或中文「同期声、无配乐」）
   - 禁屏幕文字/水印（`No on-screen text, no subtitles, no watermark`）
   - 自然 180° 快门运动模糊（`natural 180-degree shutter cadence`）
   - 方位以镜头为准（`All left/right = FROM CAMERA`）
   - 多镜头显式时间码（`0.0s–5.0s` / `HARD CUT at 5.0s`）
4. **声纹锁定与参考图纪律**：Seedance 2.5 支持最多 10 个音频参考槽（`@Audio N`），有声多镜短剧优先绑定角色干声样本（Voice Rung 1）；视频参考槽实操建议限 **4–5 个核心纯净单人/单景参考图**，**忌把多视图拼图整张传入防双胞胎重影**；强情绪特写加负面约束 `normal human eyes, no glowing pupils` 防瞳孔异常发光。
5. **禁抄源语料指纹**：严禁混入 `British spelling`、`Nothing modern beyond 2011`、源项目人名或地名。

---

## 4. 交付门禁

```bash
python3 scripts/diagnose_prompt.py <prompt.txt> --strict --max-chars 5000
python3 scripts/continuity_check.py <shots.md>   # 仅多条 prompt 短剧批次执行；单条多镜跳过
python3 packs/seedance-retrieval/seedance_search.py "<scene keywords>" 3   # 可选检索真实片场范式
```
