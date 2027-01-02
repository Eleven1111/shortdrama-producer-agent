# 二十题基线（core 10 + ad 6 + story 4）

每题固定 6 秒剧本和一张原创构图示意图。PNG 是简化的色块和人物，适合复测构图与动作，不能代表真人身份保持能力。v5.7.0 起保留原 10 题为 `suite: "core"`（脚本与图片 SHA-256 不变），新增 6 道商业广告题（`suite: "ad"`）与 4 道故事因果/反转/回收题（`suite: "story"`）。运行 `python3 scripts/runs.py cases --out /tmp/drama-cases` 校验并导出全部 20 题，或传 `--suite core|ad|story` 单独子集。每轮固定后端、规则版本和脚本，保留每次生成的真实记录。先确认预算与授权，再分五轮独立生成，失败也要留档。空日志没有合格率。

从仓库根目录执行。以下命令只处理本地记录。执行器已经写入的记录无需重复导入。

```sh
python3 scripts/runs.py --log runs.jsonl record take.json
python3 scripts/runs.py --log runs.jsonl review r0001 --reviewer Lin --human-s 15 --accept 0.4 2.9
python3 scripts/runs.py --log runs.jsonl review r0002 --reviewer Lin --human-s 8 --reject lip_sync
python3 scripts/runs.py --log runs.jsonl report
python3 scripts/runs.py --log runs.jsonl search --situation 双人对话 --difficulty 口型 --backend omni-1.2-flash
```

单次记录必填 run_id、case、shot、backend、prompt_sha、refs_sha（按输入顺序的图片 SHA-256 数组）、rules_version、cost、wait_s、human_s，另可填 seed 和 result（输出路径）。无法核实费用时填 null，预留额度单列 reserved_credits。同一日志只使用一种计价单位。人工复核会累加本次耗时。废片原因依次为 identity_drift 换脸、hand_or_prop 手或道具、wrong_action 动作、lip_sync 口型、screen_text 画面文字、lighting_jump 光影、platform_block 平台拦截、flat_performance 表演、incomprehensible 看不懂、no_empathy 不在乎、unclear_brand 品牌不明、unconvincing_claim 主张不可信。

商业广告与品牌短剧还可附带可选创意账本字段（content_type、concept_id、hook_type、brand_first_appear_s、objective、placement、win_condition、min_sample_size）与投放数据 `delivery`（spend、impressions、views_2s、views_6s、retention_2s、retention_6s、conversions、cpa、brand_lift、shares、sample_size），通过 `import-delivery` 批量回流并用 `concept-report` 按商业目标比较概念；样本量不足时输出 `winner: "未定"`。

可在 review 时加 `--metadata metadata.json` 填入 situation、difficulty、prompt（与原 SHA-256 一致）、ref_types 数组、strategy、rights 或补记未确认的 cost。只有确认使用权后才填 owned 或 licensed。检索只返回有授权声明、复核结论、提示词和结果路径的样本。按情境与难点匹配后，每个模型与写法至少五条才参与推荐，建议保留 10% 试验量。不会自动提交。使用权和复核人身份由操作人负责，日志可能含敏感提示词，请留在项目本地。

## 基线与消融

报告按后端、规则版本分组。旧字段 metrics 统计全部记录，five_each 只看题号、参考图与已审数量，不能用来宣告基线完成。production_metrics 单列题库以外的生产记录。benchmark_metrics 只含核实的实验轮次。费用与工时效率基于已审样本，包含废片投入。未确认费用时相应成本指标为空。total_cost 与 human_s 包含该统计范围内的待审记录。

验收看 verified_five_each 和 verified_trials。每题须有整数 trial 1 至 5，每个位置只有一条人工已审记录，shot、duration、refs_sha 和原剧本 script_sha 与 cases.json 一致。摘要按原文 UTF-8 字节计算 SHA-256。直接用剧本作提示词时可省略 script_sha，此时核对 prompt_sha。另写提示词时同时保留原剧本摘要和实际提示词摘要。有 prompt 时也核对正文。重复轮次和重复的非空 media_id 不计入。unverified_benchmark_rows 包括待审与不符条件的记录。reserved、interrupted 须先核实恢复，不能直接判片。独立生成、原剧本到提示词的对应关系和实际计费仍须人工核对。

每次只停用一组规则，为两版指定不同 rules_version。将两组实际记录按行汇集到单独的实验日志，保留唯一 run_id。按同后端、题号、轮次配对，画幅、分辨率、种子须一致，已知相同的素材不能跨组复用。

```sh
python3 scripts/runs.py --log experiment.jsonl compare --backend omni-1.2-flash --baseline v1 --candidate v2
```

未满所选套件配对数（`all` 为 100 对，`core` 为 50 对，`ad` 为 30 对，`story` 为 20 对）时仅列出已配对指标和 unmatched，差值与结论留空。完整后 acceptance_rate_delta 为候选版减原版的合格率，observed_no_drop 只描述本批样本，不证明统计等效，也不自动删除规则。

## 中文检索盲评

[八条需求及判断条件](../docs/retrieval-eval.md)直接从文档读取。queries.json 固定对应的情境、难点检索词，复测本地授权库的排序，未覆盖独立 Agent 的翻译和选片环节。

```sh
python3 scripts/runs.py --log runs.jsonl retrieval-eval --backend omni-1.2-flash > review.json
python3 -c 'import json; print(json.dumps(json.load(open("review.json"))["label_template"], indent=2))' > labels.json
# 人工查看 review.json 中各题前三条素材后填写 labels.json
python3 scripts/runs.py --log runs.jsonl retrieval-eval --backend omni-1.2-flash --labels labels.json
```

填 reviewer，每个返回样本填布尔值 relevant 和非空 reason。保留 snapshot 和全部题号，无返回的题保留空对象并计作未命中。排名或素材记录变化后重新生成标注表。无素材或未标注时不报告达标率。完整标注后 top1_rate、top3_rate 均以八题为分母，至少六题前三条中有一条可借鉴才满足 meets_target。复核结果和日志仅在本地保存。
