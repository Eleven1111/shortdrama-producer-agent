#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""world_state_check.py — 连载短剧五维世界状态账本、BNDT 伏笔与套路反熵减校验器（零依赖）。

用法：
  python3 packs/series/world_state_check.py <world-state.json> [--outline <outline.md>] [--strict] [--json]

覆盖四类长程一致性与套路退化门禁（ConStory-Bench + DraMaze 防线）：
  1. 结构与时间线完备性：校验五维核心键与时间推进非负
  2. 角色知识边界矛盾：同一角色严禁同时把同一秘密列入 known_secrets 与 unknown_secrets
  3. 契诃夫道具 / BNDT 悖论：payoff_ep < planted_ep 报错；已毁道具（destroyed）仍留在角色可用资源中报错；超期未回收预警
  4. DraMaze 套路反熵减：连续 3 集使用相同因果推进机制（used_twist_mechanisms）直接报错拦截
  5. 可选全季商业卡点矩阵审计（--outline 或 JSON 内 season_outline）：核查 🔥(25–35%) / 💰(10–15%) 及前 10 集密度
"""
from __future__ import annotations
import argparse, difflib, json, pathlib, re, sys

REQUIRED_KEYS = (
    "project_meta",
    "timeline_clock",
    "characters_state",
    "chekhov_props",
    "used_twist_mechanisms",
)
VALID_MONETIZATION = ("free_ad", "paid_paywall", "membership", "branded_custom")
VALID_DEBT_STATUS = {"open", "paid", "abandoned"}
MONETIZATION_PROFILES = {
    "free_ad": {"paywall_applicable": False, "primary_metrics": ["连看留存", "单集完播", "追更率"]},
    "paid_paywall": {"paywall_applicable": True, "primary_metrics": ["首卡转化率", "付费留存", "追更率"]},
    "membership": {"paywall_applicable": False, "primary_metrics": ["会员首集转化", "中段续看留存", "完结率"]},
    "branded_custom": {"paywall_applicable": False, "primary_metrics": ["续看率", "品牌归因", "品牌搜索"]},
}
VALID_PROP_STATUS = {"planted", "triggered", "destroyed"}
DESTROYED_QUALIFIER_RE = re.compile(r"(?:已毁|已损毁|已消耗|破损|失效|destroyed|consumed|broken)", re.I)
STR_MECH_TAG_RE = re.compile(r"\[([^\]]{1,40})\]")
EP_PREFIX_RE = re.compile(r"^(?:ep\.?\s*\d+|第\s*\d+\s*集)\s*[:：\-|]?\s*", re.I)
NORM_STRIP_RE = re.compile(r"[\s，。、；：,.!！?？\"'“”‘’()（）\[\]【】\-_/|·•\d]+")
VALUE_TURN_SPLIT_RE = re.compile(r"\s*(?:->|→)\s*")
TURNING_DRIVER_ALIASES = {
    "action": "action",
    "行动": "action",
    "revelation": "revelation",
    "揭示": "revelation",
}
VALUE_TIER_ALIASES = {
    "positive": "positive",
    "+": "positive",
    "正面": "positive",
    "contrary": "contrary",
    "相反": "contrary",
    "contradictory": "contradictory",
    "矛盾": "contradictory",
    "negation": "negation",
    "negation_of_negation": "negation",
    "--": "negation",
    "否定之否定": "negation",
}


def _parse_value_turn(raw: object) -> tuple[str, str] | None:
    s = str(raw).strip()
    if not s:
        return None
    parts = VALUE_TURN_SPLIT_RE.split(s, maxsplit=1)
    if len(parts) != 2:
        return None
    start_v, end_v = parts[0].strip().lower(), parts[1].strip().lower()
    if not start_v or not end_v:
        return None
    return start_v, end_v


def _normalize_turning_driver(raw: object) -> str | None:
    key = str(raw).strip().lower()
    return TURNING_DRIVER_ALIASES.get(key)


def _normalize_value_tier(raw: object) -> str | None:
    key = str(raw).strip().lower()
    return VALUE_TIER_ALIASES.get(key)


def _extract_mechanism_key(item: object) -> str:
    if isinstance(item, dict):
        mech = str(item.get("mechanism") or "").strip().lower()
        if mech:
            return mech
        summary = str(item.get("summary") or "").strip().lower()
        return summary[:24]
    s = str(item).strip()
    m = STR_MECH_TAG_RE.search(s)
    if m:
        return m.group(1).strip().lower()
    # Fallback: strip leading "Ep01:" prefix
    s = re.sub(r"^(?:ep|第)\s*\d+\s*集?\s*[:：\-|]\s*", "", s, flags=re.I)
    return s.strip().lower()[:24]


def _norm_content_text(raw: object) -> str:
    s = str(raw or "").strip()
    s = STR_MECH_TAG_RE.sub("", s)
    s = EP_PREFIX_RE.sub("", s)
    return NORM_STRIP_RE.sub("", s.lower())


def _content_similarity(a: str, b: str) -> tuple[float, float]:
    """Return (2-gram Jaccard, SequenceMatcher ratio) on normalized text."""
    na, nb = _norm_content_text(a), _norm_content_text(b)
    if len(na) < 3 or len(nb) < 3:
        return 0.0, 0.0
    bg_a = {na[i:i + 2] for i in range(len(na) - 1)}
    bg_b = {nb[i:i + 2] for i in range(len(nb) - 1)}
    jac = len(bg_a & bg_b) / len(bg_a | bg_b) if (bg_a or bg_b) else 0.0
    seq = difflib.SequenceMatcher(None, na, nb).ratio()
    return jac, seq


def _is_near_dup(a: str, b: str) -> bool:
    jac, seq = _content_similarity(a, b)
    return jac >= 0.70 or seq >= 0.78


def _audit_outline_lines(lines: list[str], monetization: str) -> dict:
    ep_lines = [ln for ln in lines if re.search(r"(?:第\s*\d+\s*集|\bEp\.?\s*\d+\b)", ln, re.I)]
    total = len(ep_lines)
    if total == 0:
        return {"episodes_counted": 0, "reference_notes": []}
    fire = sum(1 for ln in ep_lines if "🔥" in ln)
    pay = sum(1 for ln in ep_lines if "💰" in ln)
    first10 = ep_lines[:10]
    first10_fire = sum(1 for ln in first10 if "🔥" in ln)
    first10_pay = sum(1 for ln in first10 if "💰" in ln)

    reference_notes: list[str] = []
    if total >= 10 and monetization != "free_ad":
        fire_ratio = fire / total
        pay_ratio = pay / total
        if not (0.25 <= fire_ratio <= 0.35):
            reference_notes.append(
                f"参考值：全季爆点集 🔥 占比 {fire}/{total}（{fire_ratio:.1%}），行业经验参考区间 25%–35%（不作硬阻断）"
            )
        if monetization == "paid_paywall":
            if not (0.10 <= pay_ratio <= 0.15):
                reference_notes.append(
                    f"参考值：付费模式卡点集 💰 占比 {pay}/{total}（{pay_ratio:.1%}），经验参考区间 10%–15%（不作硬阻断）"
                )
            if first10_fire < 3 or first10_pay < 2:
                reference_notes.append(
                    f"参考值：付费模式前 10 集当前 🔥={first10_fire}, 💰={first10_pay}（经验参考 ≥3 🔥 且 ≥2 💰，不作硬阻断）"
                )
    return {
        "episodes_counted": total,
        "fire_count": fire,
        "pay_count": pay,
        "first10_fire": first10_fire,
        "first10_pay": first10_pay,
        "reference_notes": reference_notes,
    }


def validate_world_state(state: dict, *, outline_text: str | None = None) -> dict:
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(state, dict):
        return {"errors": ["顶层 JSON 必须为对象"], "warnings": [], "metrics": {}}

    for k in REQUIRED_KEYS:
        if k not in state:
            errors.append(f"缺少必填顶层字段 `{k}`")

    meta = state.get("project_meta") if isinstance(state.get("project_meta"), dict) else {}
    current_ep = meta.get("current_ep")
    target_episodes = meta.get("target_episodes")
    monetization = str(meta.get("monetization") or "").strip()
    monetization_profile = None
    if "project_meta" in state:
        if not monetization or monetization not in VALID_MONETIZATION:
            errors.append(
                f"project_meta.monetization 必填且须四选一（{', '.join(VALID_MONETIZATION)}），当前={monetization!r}"
            )
        else:
            monetization_profile = dict(MONETIZATION_PROFILES[monetization], mode=monetization)
            if monetization == "branded_custom":
                if not (str(meta.get("brand") or "").strip() or str(meta.get("brand_role") or "").strip()):
                    warnings.append("品牌定制模式（branded_custom）建议在 project_meta 中声明 brand 与 brand_role")

    # 1. Timeline clock
    clock = state.get("timeline_clock")
    if isinstance(clock, dict):
        day = clock.get("current_day")
        elapsed = clock.get("elapsed_hours_since_inciting")
        if isinstance(day, (int, float)) and day < 1:
            errors.append(f"timeline_clock.current_day={day} 非法（必须 ≥ 1）")
        if isinstance(elapsed, (int, float)) and elapsed < 0:
            errors.append(f"timeline_clock.elapsed_hours_since_inciting={elapsed} 非法（必须 ≥ 0）")

    # 2. Characters state & knowledge boundary
    chars = state.get("characters_state")
    seen_char_ids: set[str] = set()
    active_resources: list[tuple[str, str]] = []
    if isinstance(chars, list):
        for idx, c in enumerate(chars):
            if not isinstance(c, dict):
                errors.append(f"characters_state[{idx}] 必须为对象")
                continue
            cid = str(c.get("id") or f"#{idx}")
            if cid in seen_char_ids:
                errors.append(f"角色 id 重复: `{cid}`")
            seen_char_ids.add(cid)

            known = set(c.get("known_secrets") or [])
            unknown = set(c.get("unknown_secrets") or [])
            overlap = sorted(known & unknown)
            if overlap:
                errors.append(
                    f"角色 `{cid}` 知识边界冲突：秘密 {overlap} 同时出现在 known_secrets 与 unknown_secrets"
                )
            for r in (c.get("resources") or []):
                active_resources.append((cid, str(r)))

    # 3. Chekhov props / BNDT consistency
    props = state.get("chekhov_props")
    seen_prop_ids: set[str] = set()
    if isinstance(props, list):
        for idx, p in enumerate(props):
            if not isinstance(p, dict):
                errors.append(f"chekhov_props[{idx}] 必须为对象")
                continue
            pid = str(p.get("prop_id") or f"P#{idx}")
            pname = str(p.get("name") or "").strip()
            if pid in seen_prop_ids:
                errors.append(f"道具 prop_id 重复: `{pid}`")
            seen_prop_ids.add(pid)

            planted = p.get("planted_ep")
            payoff = p.get("payoff_ep")
            status = str(p.get("status") or "").strip()
            if status not in VALID_PROP_STATUS:
                errors.append(f"道具 `{pid}` status=`{status}` 非法（允许：{sorted(VALID_PROP_STATUS)}）")
            if isinstance(planted, int) and isinstance(payoff, int) and payoff < planted:
                errors.append(
                    f"BNDT 时间悖论：道具 `{pid}`（{pname}）payoff_ep={payoff} 早于 planted_ep={planted}"
                )
            if isinstance(current_ep, int) and isinstance(payoff, int) and status == "planted" and current_ep > payoff:
                warnings.append(
                    f"未开火的契诃夫之枪：道具 `{pid}`（{pname}）原定 Ep {payoff} 回收，当前已推进至 Ep {current_ep} 仍为 planted"
                )
            if status == "destroyed" and pname:
                for cid, res in active_resources:
                    if (pname in res or pid in res) and not DESTROYED_QUALIFIER_RE.search(res):
                        errors.append(
                            f"已毁道具复现矛盾：道具 `{pid}`（{pname}）状态为 destroyed，但角色 `{cid}` 资源中仍持有 `{res}`"
                        )

    # 4. DraMaze anti-entropy: 3 consecutive identical twist mechanisms or near-identical content (anti-label-faking)
    mechs = state.get("used_twist_mechanisms")
    mech_keys: list[str] = []
    mech_texts: list[str] = []
    if isinstance(mechs, list):
        for item in mechs:
            mech_keys.append(_extract_mechanism_key(item))
            if isinstance(item, dict):
                mech_texts.append(str(item.get("summary") or item.get("event") or ""))
            else:
                mech_texts.append(str(item or ""))
        for i in range(len(mech_keys) - 2):
            k0, k1, k2 = mech_keys[i], mech_keys[i + 1], mech_keys[i + 2]
            if k0 and k0 == k1 == k2:
                errors.append(
                    f"命中 DraMaze 套路熵减红线：used_twist_mechanisms 第 {i + 1}–{i + 3} 项连续 3 集复用同类机制 `{k0}`"
                    " —— 必须实施机制变异（替换为物理博弈/心理离间/规则反噬/资源断供）"
                )
                break
        for i in range(len(mech_texts) - 2):
            t0, t1, t2 = mech_texts[i], mech_texts[i + 1], mech_texts[i + 2]
            if _is_near_dup(t0, t1) and _is_near_dup(t1, t2) and _is_near_dup(t0, t2):
                errors.append(
                    f"疑似换标签伪造反转多样性：used_twist_mechanisms 第 {i + 1}–{i + 3} 项实质内容高度雷同"
                    "（即使标签不同也视为重复剧情）"
                )
                break

    # 5. Optional episode_plan hook diversity, paywall early-cut & McKee progression audits
    ep_plan = state.get("episode_plan")
    ep_plan_count = 0
    nonevent_episodes = 0
    turning_drivers_logged = 0
    value_tiers_logged = 0
    if isinstance(ep_plan, list) and ep_plan:
        ep_plan_count = len(ep_plan)
        hook_types: list[str] = []
        turning_drivers: list[str | None] = []
        value_tiers: list[str | None] = []
        ep_texts: list[str] = []
        is_finale_from_plan = False
        for idx, ep in enumerate(ep_plan):
            if not isinstance(ep, dict):
                errors.append(f"episode_plan[{idx}] 必须为对象")
                hook_types.append("")
                turning_drivers.append(None)
                value_tiers.append(None)
                ep_texts.append("")
                continue
            ep_num = ep.get("ep", idx + 1)
            if ep.get("is_finale") is True and ep_num == current_ep:
                is_finale_from_plan = True
            ep_texts.append(str(ep.get("event") or ep.get("summary") or ep.get("synopsis") or ""))
            htype = str(ep.get("cliffhanger_type") or "").strip().lower()
            hook_types.append(htype)
            if monetization == "paid_paywall" and ep.get("is_paywall") and ep.get("stops_before_payoff") is False:
                warnings.append(
                    f"付费卡点集 Ep {ep_num} 未停在爆前一拍（stops_before_payoff=false）—— 卡点集必须早切 2 秒留悬念"
                )

            raw_turn = ep.get("value_turn")
            if raw_turn is not None and str(raw_turn).strip():
                parsed_turn = _parse_value_turn(raw_turn)
                if parsed_turn is None:
                    warnings.append(
                        f"episode_plan Ep {ep_num} 的 value_turn=`{raw_turn}` 无法解析（期望格式如 `+ -> -` 或 `-→+`）"
                    )
                elif parsed_turn[0] == parsed_turn[1]:
                    nonevent_episodes += 1
                    errors.append(
                        f"麦基废戏门禁（Nonevent）：episode_plan Ep {ep_num} 的 value_turn=`{raw_turn}` 首尾极性未变化"
                        " —— 必须制造价值翻转或合并进相邻场次"
                    )

            raw_driver = ep.get("turning_driver")
            if raw_driver is not None and str(raw_driver).strip():
                norm_driver = _normalize_turning_driver(raw_driver)
                if norm_driver is None:
                    warnings.append(
                        f"episode_plan Ep {ep_num} 的 turning_driver=`{raw_driver}` 非法（允许：action/行动、revelation/揭示）"
                    )
                    turning_drivers.append(None)
                else:
                    turning_drivers_logged += 1
                    turning_drivers.append(norm_driver)
            else:
                turning_drivers.append(None)

            raw_tier = ep.get("value_tier")
            if raw_tier is not None and str(raw_tier).strip():
                norm_tier = _normalize_value_tier(raw_tier)
                if norm_tier is None:
                    warnings.append(
                        f"episode_plan Ep {ep_num} 的 value_tier=`{raw_tier}` 非法"
                        "（允许：positive/+/正面、contrary/相反、contradictory/矛盾、negation/negation_of_negation/--/否定之否定）"
                    )
                    value_tiers.append(None)
                else:
                    value_tiers_logged += 1
                    value_tiers.append(norm_tier)
            else:
                value_tiers.append(None)

        for i in range(len(ep_texts) - 2):
            e0, e1, e2 = ep_texts[i], ep_texts[i + 1], ep_texts[i + 2]
            if _is_near_dup(e0, e1) and _is_near_dup(e1, e2) and _is_near_dup(e0, e2):
                errors.append(
                    f"疑似换标签复用重复剧情：episode_plan 第 {i + 1}–{i + 3} 集事件内容高度雷同"
                    "（即使标签不同也视为重复剧情）"
                )
                break

        for i in range(len(hook_types) - 2):
            h0, h1, h2 = hook_types[i], hook_types[i + 1], hook_types[i + 2]
            if h0 and h0 == h1 == h2:
                errors.append(
                    f"集尾钩子连续同类：episode_plan 第 {i + 1}–{i + 3} 集连续使用 `{h0}` 型悬念"
                    " —— 切换悬念类型（身份揭晓/危机突袭/倒计时/背叛反水/道具异变）"
                )
                break

        for i in range(len(turning_drivers) - 2):
            d0, d1, d2 = turning_drivers[i], turning_drivers[i + 1], turning_drivers[i + 2]
            if d0 == d1 == d2 == "revelation":
                errors.append(
                    f"麦基驱动单一红线：episode_plan 第 {i + 1}–{i + 3} 集连续 3 集为 `revelation`（揭示）驱动"
                    " —— 必须穿插 `action`（行动）驱动翻转"
                )
                break

        valid_tiers = [t for t in value_tiers if t is not None]
        if len(valid_tiers) >= 4:
            for i in range(len(value_tiers) - 3):
                t0, t1, t2, t3 = value_tiers[i : i + 4]
                if t0 is not None and t0 == t1 == t2 == t3:
                    warnings.append(
                        f"对抗层级停滞预警：episode_plan 第 {i + 1}–{i + 4} 集连续 4 集停留在 `{t0}` 阶层"
                        " —— 沿 positive → contrary → contradictory → negation 深化冲突"
                    )
                    break
            if len(set(valid_tiers)) <= 2 and "negation" not in valid_tiers:
                warnings.append(
                    f"两极乒乓疲劳预警：episode_plan 已标 {len(valid_tiers)} 集仅在 {sorted(set(valid_tiers))} "
                    "阶层间往复且从未触及 `negation`（否定之否定）—— 建议推进双重负面或自我异化"
                )

    # 6. Optional dramatic_ledger (HK Dramatic Ledger: scene_meat / power_shift / info_gap / ticking_clock)
    dramatic_ledger = state.get("dramatic_ledger")
    dramatic_scenes = 0
    if isinstance(dramatic_ledger, list) and dramatic_ledger:
        dramatic_scenes = len(dramatic_ledger)
        flat_run = 0
        for idx, sc in enumerate(dramatic_ledger):
            if not isinstance(sc, dict):
                errors.append(f"dramatic_ledger[{idx}] 必须为对象")
                continue
            sid = str(sc.get("scene_id") or f"S{idx + 1}")
            has_drive = any(
                bool(sc.get(k))
                for k in ("power_shift", "info_gap", "ticking_clock", "scene_meat")
            )
            if not has_drive:
                flat_run += 1
                if flat_run == 2:
                    warnings.append(
                        f"WARNING: Pacing Flatline（节奏平直）— dramatic_ledger 截至 `{sid}` 连续 2 场缺少"
                        " power_shift / info_gap / ticking_clock / scene_meat 推进"
                    )
            else:
                flat_run = 0
            if sc.get("is_episode_end") and sc.get("incomplete_action") is False:
                warnings.append(
                    f"集尾未满足高点截断（Cliffhanger Gate）：场 `{sid}` 标记为集尾但 incomplete_action=false"
                )

    # 6.5. Optional dual-ledger: suspense_debts (open / paid / abandoned)
    debt_stats = {"total": 0, "open": 0, "paid": 0, "abandoned": 0}
    debts = state.get("suspense_debts")
    is_finale = (
        bool(meta.get("is_finale"))
        or (type(current_ep) is int and type(target_episodes) is int and current_ep >= target_episodes)
        or (isinstance(ep_plan, list) and any(isinstance(e, dict) and e.get("is_finale") is True and e.get("ep") == current_ep for e in ep_plan))
    )
    if isinstance(debts, list):
        seen_debt_ids: set[str] = set()
        opened_by_ep: dict[int, int] = {}
        paid_by_ep: dict[int, int] = {}
        open_debts: list[str] = []
        for idx, d in enumerate(debts):
            if not isinstance(d, dict):
                errors.append(f"suspense_debts[{idx}] 必须为对象")
                continue
            debt_stats["total"] += 1
            did = str(d.get("debt_id") or "").strip()
            if not did:
                errors.append(f"suspense_debts[{idx}] 缺少 debt_id")
                did = f"D#{idx}"
            elif did in seen_debt_ids:
                errors.append(f"悬念欠账 debt_id 重复: `{did}`")
            seen_debt_ids.add(did)

            if not str(d.get("question") or "").strip():
                errors.append(f"悬念欠账 `{did}` 缺少 question 描述")

            opened_ep = d.get("opened_ep")
            if type(opened_ep) is not int or opened_ep < 1:
                errors.append(f"悬念欠账 `{did}` opened_ep={opened_ep!r} 非法（必须为正整数）")
            else:
                opened_by_ep[opened_ep] = opened_by_ep.get(opened_ep, 0) + 1

            status = str(d.get("status") or "").strip().lower()
            if status not in VALID_DEBT_STATUS:
                errors.append(f"悬念欠账 `{did}` status=`{status}` 非法（允许：{sorted(VALID_DEBT_STATUS)}）")
            else:
                debt_stats[status] += 1
                if status == "open":
                    open_debts.append(did)
                elif status == "paid":
                    paid_ep = d.get("paid_ep")
                    if type(paid_ep) is not int:
                        errors.append(f"悬念欠账 `{did}` 标记为 paid 但缺少合法整数 paid_ep")
                    elif type(opened_ep) is int and paid_ep < opened_ep:
                        errors.append(f"悬念欠账时间悖论：`{did}` paid_ep={paid_ep} 早于 opened_ep={opened_ep}")
                    else:
                        paid_by_ep[paid_ep] = paid_by_ep.get(paid_ep, 0) + 1

        all_eps = sorted(set(opened_by_ep) | set(paid_by_ep))
        if all_eps:
            streak = 0
            for ep_num in range(all_eps[0], all_eps[-1] + 1):
                if opened_by_ep.get(ep_num, 0) > 0 and paid_by_ep.get(ep_num, 0) == 0:
                    streak += 1
                    if streak == 3:
                        warnings.append(
                            f"悬念欠账只借不还预警：截至 Ep {ep_num} 连续 3 集新开悬念但未兑现任何旧账"
                        )
                        break
                elif paid_by_ep.get(ep_num, 0) > 0:
                    streak = 0

        if is_finale and open_debts:
            errors.append(
                f"完结前悬念欠账未清零：仍有 {len(open_debts)} 条 open 欠账未回收（{', '.join(open_debts)}）"
            )

    # 7. Optional outline matrix audit (ratios demoted to reference_notes, zero paywall alerts on free_ad)
    outline_metrics: dict = {"reference_notes": []}
    if outline_text:
        outline_metrics = _audit_outline_lines(outline_text.splitlines(), monetization)
    elif isinstance(state.get("season_outline"), list):
        outline_metrics = _audit_outline_lines(
            [str(x) for x in state["season_outline"]], monetization
        )

    return {
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "characters": len(seen_char_ids),
            "chekhov_props": len(seen_prop_ids),
            "twist_mechanisms_logged": len(mech_keys),
            "episode_plan_rows": ep_plan_count,
            "nonevent_episodes": nonevent_episodes,
            "turning_drivers_logged": turning_drivers_logged,
            "value_tiers_logged": value_tiers_logged,
            "dramatic_ledger_scenes": dramatic_scenes,
            "monetization_profile": monetization_profile,
            "suspense_debts": debt_stats,
            **outline_metrics,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="连载短剧五维世界状态账本与 BNDT/套路反熵减校验器")
    ap.add_argument("file", help="world-state.json 文件路径")
    ap.add_argument("--outline", help="可选：全季逐集目录 Markdown 文件（核查 🔥/💰 密度）")
    ap.add_argument("--strict", action="store_true", help="将 warning 也视为非零退出码")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    try:
        state = json.loads(pathlib.Path(a.file).read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[ERROR] JSON 解析失败: {exc}", file=sys.stderr)
        return 1

    outline_text = None
    if a.outline:
        outline_text = pathlib.Path(a.outline).read_text(encoding="utf-8", errors="replace")

    res = validate_world_state(state, outline_text=outline_text)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        for e in res["errors"]:
            print(f"[ERROR] {e}")
        for w in res["warnings"]:
            print(f"[WARN]  {w}")
        if not res["errors"] and not res["warnings"]:
            m = res["metrics"]
            print(
                f"world_state_check 通过（角色 {m['characters']} | 契诃夫道具 {m['chekhov_props']} | "
                f"已录反转机制 {m['twist_mechanisms_logged']}）"
            )
    if res["errors"] or (a.strict and res["warnings"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
