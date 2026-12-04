# 中长剧 / 电影生产协议（Long-form Protocol · Experimental）

> **路由提示**：若制作 **60–100 集竖屏商业微短剧**，请优先使用正式协议 [references/series-microdrama-protocol.md](../../references/series-microdrama-protocol.md)；本实验文档仅面向 ≥3 集横屏影视剧或电影规格的分层状态管理参考。

## 一、分层状态栈（每层一个载体，每层一个冻结点）

| 层 | 载体 | 生命周期 | 对应正式协议 |
|---|---|---|---|
| 项目层 | 美学圣经 + 命门句 | 全片冻结；变更=显式改版并登记 | `references/cinematography-and-blocking.md`（§2.3） |
| 集层 | 集圣经：本集命门句 + 节拍表 + 出场角色版本清单 + 集尾钩子 | 每集冻结 | `references/narrative-blueprints.md` + `references/series-microdrama-protocol.md` |
| 场景层 | 场景卡：地点/轴线/光线基调/在场角色版本 | 场景结束冻结 | `references/continuity-av-protocol.md` |
| 批次层 | ≤6 镜 + `world-state.json` 五维账本 | 每批更新 | `references/continuity-av-protocol.md` + `scripts/world_state_check.py` |
| 镜层 | 序列头 + 逐镜 prompt | 已接受 = canon | `scripts/continuity_check.py` |

**下钻规则**：写任何一镜前，五层状态必须全部可读——缺哪层先补哪层（集圣经没写就先做集拆解，场景卡没立就先立卡），不许拿镜层记忆跨层猜。

## 二、集内节奏参考与样本边界（n=2 对照，非硬性铁律）

- **四幕密度爬坡（仅作英文长片对照）**：`references/story_level/act_structure.json` 源自 **n=2 部英文动作长片**统计（Act1 铺垫长、Act4 高潮密集），**仅可作为欧美动作长片的节奏参考**，严禁作为竖屏商业微短剧的对齐标准（竖屏微短剧要求第 1 集前 5 秒出钩子、前 60 秒出爆点，详见 `references/series-microdrama-protocol.md`）。
- **跨集角色追踪**：`references/story_level/character_journeys.json` 当前为空占位（源数据未提取出有效角色轨迹），跨集角色出场、知识边界与资源状态统一以 `world-state.json` + `scripts/world_state_check.py` 维护。
- **转场模式**：`references/story_level/beat_patterns.json`（42 场动作片实测）可作转场节奏参考，具体切点以故事心理视点为准。

## 三、跨集连续性（短剧状态机的时间放大版）

1. **角色版本注册表**：`_vN` 全局唯一；每集开拍前在集圣经声明本集使用的版本清单（如 `char_v3` 为基准，`char_wet` 仅第 4 场）。
2. **道具旅程**：关键道具按 `world-state.json` 的 `chekhov_props`（`planted / triggered / destroyed`）与 `references/story_level/prop_journeys.json` 模式登记——集间状态交接写进集圣经与状态账本，不塞进单镜 prompt。
3. **剧内时间轴**：登记 `current_day` / `time_of_day` / 间隔小时；任何时间跳跃 = 显式 `TIME CUT` + 时间轴更新 + 场景卡光线基调复核。
4. **平行线**：A/B 叙事线各自独立节拍桶；交汇点必须在两线集圣经同步登记。
5. **闪回/闪前**：= `TIME CUT` + 年代风格化（禁 `sepia wash / fake film burn / sentimental score` 三件套，见 `references/cinematography-and-blocking.md` §6），闪回内角色设定图按剧情时点取。

## 四、电影先导批与预算纪律

- **风格先导批**：正片开拍前先产 3–5 镜先导批（关键帧 + 360p/Fast 金丝雀试拍），冻结调色配方、运镜词汇与表演基调；后续镜头与先导批冲突时改镜头不改先导批。
- **重拍经济学**：每批结束跑 `scripts/continuity_check.py` 全链，跨集更新后跑 `scripts/world_state_check.py`。
