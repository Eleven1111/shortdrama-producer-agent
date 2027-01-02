# 第三方声明 · Third-party notice

## 独立项目

本项目是独立的社区工具，**与 ByteDance、Dreamina／即梦、Seedance、Higgsfield 均无
关联，未获其背书或赞助**。上述平台名称、商标、文档与服务行为的权利归各自所有者。

This is an independent community project, **not affiliated with, endorsed by, or sponsored
by ByteDance, Dreamina, Seedance, or Higgsfield**. Platform names, trademarks,
documentation, and service behaviour remain the property of their respective owners.

## 数据来源

`packs/seedance-retrieval/seedance_corpus.jsonl.gz`、`references/dialects/seedance.md`、
`references/continuity-av-protocol.md`、`references/reference_registry.json` 中的统计结论与写法规律，
来自对 Higgsfield 平台上两个**公开可访问**项目页面的资产采集与分析：

| 项目 | 采集量 |
|---|---|
| Hell Grind | 115,447 条资产 |
| Cully Hill Boys | 473,239 条资产 |

采集只经由公开页面，未使用平台账号凭据，未调用其生成接口，未消耗他人额度。

## 语料里究竟存了什么（v4.3 版权脱敏升级）

自 v4.3 起，**`packs/seedance-retrieval/seedance_corpus.jsonl.gz` 已彻底剥离第三方原始 prompt 正文**（体量由 27.7 MB 降至约 103 KB），当前仅分发两类无版权争议的内容：

- **派生结构指纹**（由公开页面 7,824 条资产的元数据汇总而来，仅保留 `scene_type`、`job_set_type`、平均字符/参考槽密度与分段计数，**不含任何原始故事、对白、歌词或角色专名**）；
- **原创竖屏微短剧与商业短剧范式卡**（本项目原创中/英文 MIT 样板，覆盖豪门退婚、遗嘱悬疑、职场反杀、银发逆袭、出海法庭/晚宴、古装武侠、年代生活流与喜剧 Match Cut）。

已从仓库中**移除且不再分发**的内容：第三方原始 prompt 正文、创作者账号标识（`user_*`）与素材直链（CloudFront URL）。`references/reference_registry.json` 只保留 `name` 与 `category` 两个字段。

> **历史归档标签说明**：仓库中早于清理完成的归档标签 `v4.0.0` 与 `archive/v4.6.0-pre-slim` 仍包含清理前的 references/character_cards_visual.json，直至维护者完成历史标签清理。当前分支与后续发布包不再分发该文件。

## 用途与边界

这些数据在本项目中的用途是**方法论研究**：统计真实生产中的结构写法、约束习惯与修订
方向，用以指导 Agent 生成**用户自己的**内容。

Agent 的运行规则明确禁止把源项目的故事、角色、道具或世界观设定搬进用户产出
（见 `references/dialects/seedance.md` §3 的指纹禁令、`references/continuity-av-protocol.md`
以及 `AGENTS.md` / `SKILL.md` 的 Boundaries）。

## 平台能力信息

`references/dialects/seedance.md` 与 `references/dialects/other-models.md` 中标注为 `[官方]` `[报道]` `[未验证]` 的条目，
是对公开文档与公开报道的独立整理与归纳，非原文转载。**运行时 UI 与本仓库冲突时，
一律以平台当前 UI 为准。**

## 权利主张与联系

若你是上述项目的权利人，认为本仓库的任何内容超出了合理的研究与互操作范围，请通过
GitHub Issue 联系，我们会及时移除或调整相关内容。

If you hold rights to any referenced material and believe its inclusion here exceeds
reasonable research or interoperability use, please open a GitHub issue and it will be
removed or adjusted promptly.

## 本项目自身的许可

本仓库的代码与文档以 MIT 许可发布，见 [LICENSE](LICENSE)。该许可适用于本项目的原创
部分，**不构成对上述第三方素材的任何权利授予**。
