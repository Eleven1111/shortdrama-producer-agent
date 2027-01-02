# 5.7 制片工具使用说明

旧 Markdown 沿用手写提示词。新版按参考文件内容和生成参数计算缓存，镜号重排不强制重拍。旧视频和关键帧缓存键会失效一次，请先查看 plan 的 MISS 清单。不要自动重提所有旧项目。

v5.7.0 新增：
- **`content_type` 四分类**（`drama` / `ad` / `branded_drama` / `mood`）：`compile_manifest.py` 保留 `brand`、`objective`、`cta`、`claims`、`disclosures` 与落版 `role`；`script_lint.py` 仅对 `drama` 严格限制旁白 >50%，对白内 `不仅是…更是` 降为警告。
- **商业广告包**（`packs/ad-creative/ad-creative-protocol.md` + `ad_gate.py`）：10 项商业简报校验、四目标路由矩阵、三道创意检验（换牌/删除/归因，含 `organic_share` 全片归因例外）及 3×2 概念矩阵（拒伪变体）。已接入 `preflight.py` 的 `script` 与 `pre-render` 阶段（支持 `--brief` / `--creative-tests`）。
- **合规检查**（`scripts/compliance_check.py`）：核查宣称台账证据绑定与适用范围、高风险词转人工复核、GB 45438-2025 AI 标识（第 0 秒起、≥2s、字高 ≥ 短边 5%、含“生成”或“合成”字样）、种草带链接“广告”身份标注、微短剧发行提醒与海外市场规则（EU / US-NY）。规则标注 `verified_on` 核实日期，不替代法律意见。
- **故事盲读校准与原创性**（`scripts/review_lab.py` + `scripts/prep_script_review.py`）：新增 10 对校准样本（`story-calibrate-export` / `story-calibrate-score`，≥9/10 方获放行权）、分段盲读与观众状态表、8 次续写原创性检查（命中 ≥3 次阻断）、≤30s 4 项最小故事标准及 `mood` 豁免。
- **创意账本与投放回流**（`scripts/runs.py`）：新增 4 个废片原因（`incomprehensible` / `no_empathy` / `unclear_brand` / `unconvincing_claim`）、`import-delivery`（支持 JSON/JSONL/CSV 原子合并）和 `concept-report`（按目标比较；样本不足或少于 2 个概念输出 `winner: "未定"`）。
- **连载双账本**（`packs/series/world_state_check.py`）：`project_meta.monetization` 改为必填四选一（`free_ad` / `paid_paywall` / `membership` / `branded_custom`）；🔥/💰 比例降为 `metrics.reference_notes`（`free_ad` 零付费告警）；新增 `suspense_debts` 悬念欠账表与防换标签重复检测。

## 可复现的离线检查

在包根目录运行下列命令。最后两条只演练并读取本地统计，不登录、不生成视频、不记录虚构结果。

```sh
python3 scripts/validate_structure.py
python3 scripts/runs.py cases --out /tmp/drama-cases
python3 scripts/render.py /tmp/drama-cases/cases.json --cap 2
python3 scripts/runs.py --log .render/runs.jsonl report
```

[二十题说明](../benchmark/README.md)列出人工判定、计费回填和授权检索命令（`--suite all|core|ad|story`，默认 20 题 = 原 10 题 `core` + 6 广告题 `ad` + 4 故事题 `story`）。每个实验单独指定固定的 --state 目录。每题各做五轮时，分别传入 --trial 1 到 --trial 5，保留同一目录。不要把不同项目混入同一组统计。构图图板不适用于真人身份验证。

## 编译

把以下内容存为 shots.json，将自己的参考图放在 build/refs/hero.png。所有任务文件里的相对路径均以输出目录为基准。

```json
{
  "cast": {"hero": {"voice_id": "demo_hero"}},
  "assets": {"hero": {"kind": "character", "path": "refs/hero.png"}},
  "shots": [{
    "id": "shot_01", "duration": 4.5,
    "subject": [{"ref": "hero", "action": "slides the folded note across the table"}],
    "framing": "eye-level medium shot",
    "camera": {"move": "static", "motivation": "keep both hands visible"},
    "light": "cool left window light",
    "beats": [[0, 2, "wait"], [2, 4, "slide the note"]],
    "dialogue": [{"who": "hero", "lang": "zh", "text": "你自己看。"}],
    "sound": ["paper rustle"], "end_state": "the note stops at the table edge"
  }]
}
```

```sh
python3 scripts/compile_manifest.py shots.json --structured --out-dir build
python3 scripts/render.py build/omni_jobs.json --state build/.render
```

将 demo_hero 换成已确认的音色 ID。查看 production_manifest.json 的 prompt_checks 和 prompts 下各方言文件。H3 画面描写需英文，中文对白保留。没有自动翻译。可在单镜 override 对象里指定 omni、h3、seedance 的手写全文。旧 sidecar 的逐镜 structured 对象也可使用。规格和复核日期位于 scripts/model_specs.json。超限提示需逐镜复核，不能把较短的后端任务视作已覆盖原时长。

## 可选的 Google Flow 执行

详见[预算、预留、断线恢复与成片归位](render.md)。默认仅离线估算授权上限。提交前先登记预留，断线后核对原任务，禁止重新创建队列。使用固定的项目目录和状态库。平台报价由 gflow 提交前核验。只有获准上传的内容可以用于生成。

## 二十题配对实验

以下步骤只编译和演练。使用空目录避免混入旧文件。运行时不要把脚本直投组误当成专业手写对照组。后者需在导出的 cases.json 中逐题补入经创作者确认的 prompt。

```sh
python3 scripts/benchmark_compile.py --out /tmp/drama-bench --suite core
python3 scripts/render.py /tmp/drama-bench/cases.json --quote --trial 1 --experiment raw
python3 scripts/render.py /tmp/drama-bench/structured_jobs.json --quote --trial 1 --experiment structured
python3 scripts/runs.py --log .render/runs.jsonl compare --backend omni-1.2-flash --baseline 5.7.0/raw --candidate 5.7.0/structured --suite core
python3 scripts/runs.py --log .render/runs.jsonl retrieval-eval
```

全部二十题含 10 道原 `core`、6 道商业广告 `ad` 与 4 道故事因果/反转/回收 `story`；不传 `--suite` 时默认运行全部 20 题（`verified_five_each` 与 `matched` 按所选套件 ×5 计算，如 `all=100`、`core=50`）。独立生成、收据、实际使用权与审片人身份另行确认。详见[基线说明](../benchmark/README.md)。

## 剪辑和审核

- assemble.py 默认兼容原混音。开启 --audio-laps 并将 post.keep_native_sfx_gain 设为正值，使用 editorial.audio_pre_lap_s 和 audio_post_lap_s 指定原声前后延展。需要素材有余量。--target-lufs -16 启用双遍响度规范化。
- 交付检查核对文件摘要、审核记录、流信息，并比对首帧和前五分钟内每秒两个抽样画面与标准测试图。test_pattern 为 null 表示未测出。非标准图、局部彩条、表演和剧情仍需人工检查。通过检查不会自动确认内容合格。
- 需签名时由外部审核者保管私钥，审核完成后运行 `openssl dgst -sha256 -sign reviewer.pem -out review.sig audit_verdict.json`。交付方在 preflight.py 的 deliver 命令添加 `--review-key trusted-public.pem --signature review.sig`。公钥从独立可信渠道获得。缺一项或验签失败均报错。使用 --require-signed-review 时，即使没有传入两个参数也会拦截，同时强制核对清单、台账与逐项证据。未指定时保留旧流程，signature_verified 为 false。签名只证明持钥方签过该文件。
- CLI 将等长长镜和表演情绪变化列为警告，--strict 仍会升级警告。edit_check.py 的 --legacy-asl 和 voice_cast_check.py 的 --lock-emotion 恢复旧限制。直接调用这两个 Python 检查函数保留原默认值。节拍拟合对同一时间跨度做 99 组随机对照，至少五个切点且经验 p 值不高于 0.05 才考虑对拍。

- 动作重叠需显式开启 --action-overlap。按后镜 editorial.overlap_frames 回溯素材入点，保持出点不变，增加对应时间线帧数。片头余量不足或紧邻字卡会报错。字幕和对白时间按新段起点计算，请复核切点。--use-manifest-lufs 读取 audio_spotting.target_lufs，显式 --target-lufs 优先。
- 并肩同向或共同看向画外时，在后镜 editorial.blocking 写 side_by_side 或 shared_look。真实折返仍需 turnaround，轴线重建用 axis_reset。换镜号时 diff-plan 的 reuse_from 只提供复用候选，需核对前后镜与旧素材。
- 阶段 4.5 默认报告纯色关键帧和未测项。pipeline.py run --stage 4.5 可用 --reject-flat-keyframes 阻断这两类。阶段 8 的 --shadow-media 会将[本地测量](media-judge.md)写入 physical_probes.json。阶段 8 可用 `pipeline.py run --stage 8 --realistic-lips <plan.json>` 挂载口型核验计划。签名裁决需逐项回看。阶段 9 可用与 preflight 相同的签名参数。
- 历史裁决兼容与分场合并收口：缺少 physical_probes.json 的旧版裁决默认阻断，需在 `preflight.py --stage deliver`、`pipeline.py verdict-check`、`pipeline.py scene-merge` 或 `pipeline.py run --stage 9` 显式传入 `--allow-legacy-verdict` 才放行。`pipeline.py scene-merge` 支持 `--active-gpu-sessions`、`--active-autopilot-jobs`、`--review-key`、`--signature`、`--require-signed-review` 与 `--allow-legacy-verdict`。
- AI 生成内容合规标识（默认关闭，不改变既有成片输出）：`assemble.py --ai-disclosure-label TEXT` 同时渲染角标并写入隐式元数据（`comment=AIGC: ...`、`aigc_disclosure` JSON 及 `-movflags +use_metadata_tags+faststart`）；`--ai-disclosure-meta` 仅写入隐式元数据（未指定标签时默认 `"AI生成内容"`）；也可在 manifest 的 `compliance.ai_disclosure` 中配置。交付时可用 `preflight.py --stage deliver --require-ai-disclosure` 或 manifest `compliance.require_ai_disclosure: true` 强制通过 `ffprobe -show_format` 核验隐式标识。

## 规则对照

```sh
python3 scripts/preflight.py --stage pre-render --manifest build/production_manifest.json --advisory-craft --rule-log hits.jsonl --json
python3 scripts/rulebook.py --log hits.jsonl
```

登记表覆盖本次重点整改的诊断族。默认保留兼容级别。--advisory-craft 将登记的经验项降为警告或建议。--mute-rule ASL01 等仅用于停用单组经验检查的实验，未登记规则和事实错误无法这样关闭。`pipeline.py run` 同样支持 `--advisory-craft`、`--mute-rule`、`--rule-log` 以及 `--state-file`（记录跨阶段输入哈希账本并提示过期下游阶段）；可随时用 `pipeline.py state --state-file <path>` 单独核查账本状态。两组分别归档输入、参数和审片记录。日志只记录阶段、命中次数、时间和停用项。last_hit 表示所选日志内最后一次未停用的命中，无法证明该规则改善质量。尚无结果依据时保留原版详表和工艺卡。
