#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""model_specs.py — 跨模型单源规格注册表、有效镜头配置解析与负面词路由（纯 Python stdlib，零依赖）。

集中维护在役视频模型的核实日期、平台面（surface）、版本变体（variant）、时长、画幅、字符上限、
参考槽上限、退役黑名单与负面词投递策略，供 `preflight.py`、`craft_lint.py`、`omni_check.py`、
`h3_check.py`、`diagnose_prompt.py`、`compile_manifest.py`、`pipeline.py`、`flow_batch.py`
与 `validate_structure.py` 共读，消除脚本与方言卡之间的双份维护漂移。

用法：
  python3 scripts/model_specs.py          # 打印带核实日期的模型规格表
  python3 scripts/model_specs.py --json   # 机器可读 JSON 输出
"""
from __future__ import annotations

import argparse
import datetime
import pathlib
import json
import math
import re
import sys

_REGISTRY = json.loads(pathlib.Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
CHECKED_ON = _REGISTRY["checked_on"]

# 2026-12 retired / deprecated video models blacklist (single source of truth)
RETIRED_MODEL_RE = re.compile(
    r"^(?:openai[-_/ ]?)?sora(?:[-_ ]?2(?:[-_ ]?pro)?)?$"
    r"|^(?:runway[-_/ ]?)?(?:gen[-_ ]?(?:2|3(?:[-_ ]?alpha)?(?:[-_ ]?turbo)?)|act[-_ ]?one)$"
    r"|^(?:google[-_/ ]?)?veo[-_ ]?(?:2(?:\.0)?(?:[-_ ]?generate[-_ ]?\d+)?|3\.0(?:[-_ ]?generate[-_ ]?\d+)?|3\.1(?:[-_ ]?(?:fast|lite|quality|generate))*[-_ ]?preview)$"
    r"|^(?:gemini[-_/ ]?)?omni[-_ ]?1\.1(?:[-_ ]?flash)?$"
    r"|^kling[-_ ]?(?:1\.[056]|2\.[01])(?:[-_ ]?(?:master|pro|std|standard|turbo))?$"
    r"|^seedance[-_ ]?1\.5(?:[-_ ]?pro)?$"
    r"|^(?:minimax[-_/ ]?)?hailuo[-_ ]?(?:01|2\.[03])(?:[-_ ]?(?:fast|pro|std|live))?$",
    re.I,
)

# Platform surfaces that host multiple video model families
PLATFORM_SURFACES = frozenset({"flow", "google-flow", "gemini-api", "cloud", "vertex"})
PLATFORM_DEFAULT_MODELS: dict[str, str] = {
    "flow": "omni",
    "google-flow": "omni",
    "gemini-api": "omni",
    "cloud": "veo",
    "vertex": "veo",
}
PLATFORM_HOSTED_FAMILIES: dict[str, frozenset[str]] = {
    "flow": frozenset({"omni", "veo"}),
    "google-flow": frozenset({"omni", "veo"}),
    "gemini-api": frozenset({"omni", "veo"}),
    "cloud": frozenset({"veo", "omni"}),
    "vertex": frozenset({"veo", "omni"}),
}

# Negative-prompt delivery modes:
# - "field_nouns": dedicated negativePrompt field expecting bare nouns (writing "no X" makes model read "X")
# - "inline_short": inline exclusions inside prompt body (keep 3-5 high-SNR lines)
# - "drop_positive_only": model ignores negatives altogether; rewrite as positive visual framing
MODELS: dict[str, dict] = _REGISTRY["models"]
VARIANTS: dict[str, dict] = _REGISTRY["variants"]
# Keep the historical tuple-valued API for callers importing this module.
for _spec in (*MODELS.values(), *VARIANTS.values()):
    for _field, _value in _spec.items():
        if isinstance(_value, list):
            _spec[_field] = tuple(_value)


def staleness_warnings(today: datetime.date | None = None) -> list[str]:
    today = today or datetime.date.today()
    warnings = []
    for key, spec in {**MODELS, **VARIANTS}.items():
        if "checked_on" not in spec:
            continue  # A variant without a separate check inherits its family's date.
        checked = datetime.date.fromisoformat(spec["checked_on"])
        if (today - checked).days >= _REGISTRY["review_after_days"]:
            warnings.append(f"{key} 规格上次核实于 {checked}，请复核 {spec['source']}")
    return warnings


_ALIAS_MAP: dict[str, str] = {}
for _key, _spec in MODELS.items():
    _ALIAS_MAP[_key] = _key
    for _al in _spec.get("aliases") or ():
        _ALIAS_MAP[_al.lower()] = _key
for _vkey, _vspec in VARIANTS.items():
    _ALIAS_MAP[_vkey.lower()] = _vspec["family"]

NEG_PREFIX_RE = re.compile(
    r"^\s*(?:no|not|don'?t|do\s+not|without|avoid|never)\b"
    r"|^\s*(?:不要|禁止|别|避免|不能|不含|无(?=[^\s，、；,]))",
    re.I,
)
NEG_SPLIT_RE = re.compile(r"[,，、;；\n]+")
FLOW_SAFETY_NEG_RE = re.compile(
    r"\b(?:blood|bloody|gore|gory|knife|knives|blade|gun|guns|weapon|weapons|violence|violent|"
    r"nude|nudity|naked|kill|killing|murder|dead|corpse|suicide|drug|drugs|cocaine|heroin)\b"
    r"|(?:血迹|鲜血|血腥|砍杀|凶器|枪支|裸露|尸体|自杀|毒品|暴力)",
    re.I,
)


def _norm_token(raw: str | None) -> str:
    if not raw:
        return ""
    return str(raw).strip().lower().replace("_", "-")


def is_retired_model(raw: str | None) -> bool:
    if not raw:
        return False
    return bool(RETIRED_MODEL_RE.match(str(raw).strip()))


def _resolve_variant_key(norm: str) -> str | None:
    if norm in VARIANTS:
        return norm
    m = re.fullmatch(r"(veo-3\.1-(?:generate|fast|lite|quality))(?:-(?:generate))?-\d+", norm)
    if m and m.group(1) in VARIANTS:
        return m.group(1)
    return None


def resolve_model_key(raw: str | None) -> str | None:
    """Resolve raw model/backend string to canonical family key; retired/unknown returns None."""
    if not raw:
        return None
    if is_retired_model(raw):
        return None
    norm = _norm_token(raw)
    if norm in _ALIAS_MAP:
        return _ALIAS_MAP[norm]
    vkey = _resolve_variant_key(norm)
    if vkey:
        return VARIANTS[vkey]["family"]
    # Narrow versioned suffixes only (e.g. omni-1.2-flash-001)
    if re.fullmatch(r"(?:gemini-)?omni-1\.2(?:-flash)?-\d+", norm):
        return "omni"
    return None


def get_model_spec(raw: str | None) -> dict | None:
    """Return effective merged spec (family defaults + variant overrides) or None if retired/unknown."""
    key = resolve_model_key(raw)
    if not key:
        return None
    base = dict(MODELS[key])
    base["family"] = key
    norm = _norm_token(raw)
    vkey = _resolve_variant_key(norm)
    if vkey:
        base.update(VARIANTS[vkey])
        base["variant"] = vkey
    else:
        base["variant"] = key
    return base


def extract_negative(sh: dict) -> list[str] | str | None:
    """Extract negative prompt from any supported field name (negative / negative_prompt / negativePrompt)."""
    for field in ("negative", "negative_prompt", "negativePrompt"):
        val = sh.get(field)
        if val:
            return val
    return None


def normalize_negative_items(negative: list[str] | str | None) -> list[str]:
    if not negative:
        return []
    if isinstance(negative, str):
        return [t.strip() for t in NEG_SPLIT_RE.split(negative) if t.strip()]
    if isinstance(negative, (list, tuple)):
        out: list[str] = []
        for it in negative:
            if it is None:
                continue
            for part in NEG_SPLIT_RE.split(str(it)):
                if part.strip():
                    out.append(part.strip())
        return out
    return [str(negative).strip()] if str(negative).strip() else []


def adapt_negative_for_model(negative: list[str] | str | None, backend_or_model: str | None) -> list[str]:
    """Adapt negative items to target model's delivery mode (dropping safety-risk terms on Flow/Veo/Omni)."""
    items = normalize_negative_items(negative)
    if not items:
        return []
    spec = get_model_spec(backend_or_model)
    if not spec:
        return items
    mode = spec.get("negative_mode")
    family = spec.get("family")
    if mode == "drop_positive_only":
        return []
    cleaned: list[str] = []
    for it in items:
        if family in {"omni", "veo"} and FLOW_SAFETY_NEG_RE.search(it):
            continue
        if mode == "field_nouns":
            stripped = NEG_PREFIX_RE.sub("", it).strip(" :：-—")
            if stripped:
                cleaned.append(stripped)
        else:
            cleaned.append(it)
    return cleaned


def resolve_effective_shot_config(sh: dict, meta: dict | None = None) -> dict:
    """Single source of truth for merging project meta and shot-level model/platform/runtime config.

    Precedence:
      1. Explicit shot `model`
      2. Explicit shot `backend` — UNLESS it is a multi-model platform (e.g. `flow`) that already
         hosts `meta.model` (e.g. `veo-3.1-fast`), in which case `meta.model` is preserved.
      3. Project `meta.model`
      4. Effective `backend` (default `flow` -> `omni`)
    """
    m = meta or {}
    meta_backend = _norm_token(m.get("backend")) or "flow"
    shot_backend_raw = _norm_token(sh.get("backend"))
    effective_backend = shot_backend_raw or meta_backend

    shot_model_raw = str(sh.get("model") or "").strip()
    meta_model_raw = str(m.get("model") or "").strip()

    if shot_model_raw:
        raw_model = shot_model_raw
    elif shot_backend_raw:
        meta_mkey = resolve_model_key(meta_model_raw)
        hosted = PLATFORM_HOSTED_FAMILIES.get(shot_backend_raw, frozenset())
        if meta_model_raw and (
            (meta_mkey and meta_mkey in hosted)
            or (shot_backend_raw in PLATFORM_SURFACES and (is_retired_model(meta_model_raw) or not meta_mkey))
        ):
            raw_model = meta_model_raw
        else:
            raw_model = shot_backend_raw
    elif meta_model_raw:
        raw_model = meta_model_raw
    else:
        raw_model = effective_backend

    retired_hit = is_retired_model(raw_model)
    model_key = resolve_model_key(raw_model)
    spec = get_model_spec(raw_model)

    unknown_model: str | None = None
    fallback_spec_key: str | None = None
    if raw_model and not model_key and not retired_hit:
        unknown_model = raw_model
        fallback_spec_key = PLATFORM_DEFAULT_MODELS.get(effective_backend) or resolve_model_key(effective_backend)

    eff_ratio = str(sh.get("aspect_ratio") or m.get("aspect_ratio") or "").strip()
    eff_res = str(sh.get("resolution") or m.get("resolution") or "").strip()
    eff_mode = str(sh.get("mode") or m.get("mode") or "").strip().lower()
    neg = extract_negative(sh)
    chars = sh.get("characters")
    if chars is None:
        chars = []

    return {
        "backend": effective_backend,
        "surface": effective_backend if effective_backend in PLATFORM_SURFACES else (spec.get("surface") if spec else effective_backend),
        "raw_model": raw_model,
        "model_key": model_key,
        "variant": spec.get("variant") if spec else None,
        "spec": spec,
        "is_retired": retired_hit,
        "unknown_model": unknown_model,
        "fallback_spec_key": fallback_spec_key,
        "aspect_ratio": eff_ratio,
        "resolution": eff_res,
        "mode": eff_mode,
        "duration": sh.get("duration"),
        "refs": sh.get("refs"),
        "negative": neg,
        "characters": chars,
    }


def _parse_finite_positive_duration(duration: object) -> tuple[float | None, str | None]:
    if duration is None:
        return None, None
    if isinstance(duration, bool):
        return None, f"时长必须为有限正数，当前 `{duration!r}`"
    try:
        dval = float(duration)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None, f"时长必须为有限正数，当前 `{duration!r}`"
    if not math.isfinite(dval) or dval <= 0:
        return None, f"时长必须为有限正数，当前 `{duration!r}`"
    return dval, None


def _parse_ref_count(ref_count: object) -> tuple[int | None, str | None]:
    if ref_count is None:
        return None, None
    if isinstance(ref_count, bool) or not isinstance(ref_count, int):
        return None, f"参考图数量必须为非负整数，当前 `{ref_count!r}`"
    if ref_count < 0:
        return None, f"参考图数量不能为负数（当前 {ref_count}）"
    return ref_count, None


def validate_shot_spec(
    backend_or_model: str | None,
    *,
    duration: object = None,
    aspect_ratio: str | None = None,
    mode: str = "",
    resolution: str = "",
    ref_count: int | None = None,
) -> tuple[list[str], list[str]]:
    """Validate a single shot's duration, aspect ratio, mode & reference count against MODELS/VARIANTS."""
    errors: list[str] = []
    warnings: list[str] = []

    dval, d_err = _parse_finite_positive_duration(duration)
    if d_err:
        errors.append(d_err)
    rc, rc_err = _parse_ref_count(ref_count)
    if rc_err:
        errors.append(rc_err)

    if backend_or_model and is_retired_model(backend_or_model):
        errors.append(f"已停用/退市模型硬阻断: `{backend_or_model}` —— 禁止路由退役接口")
        return errors, warnings

    spec = get_model_spec(backend_or_model)
    if not spec:
        return errors, warnings

    key = spec["family"]
    label = spec["label"]
    b_mode = (mode or "").strip().lower()
    res_low = (resolution or "").strip().lower()

    if b_mode == "extend" and spec.get("supports_extend") is False:
        errors.append(f"{label} 不支持 Extend 模式（请改用 Veo 3.1 Fast/GA 或拆镜）")

    if dval is not None:
        allowed = spec.get("allowed_durations")
        if allowed is not None:
            if int(dval) != dval or int(dval) not in allowed:
                choices = "/".join(str(x) for x in allowed)
                errors.append(f"{label} 仅支持离散时长 {choices}s，当前 {dval:g}s")
            elif key == "veo":
                strict_modes = spec.get("strict_8s_modes") or ()
                strict_res = spec.get("strict_8s_resolutions") or ()
                has_refs = rc is not None and rc > 0
                if int(dval) != 8 and (b_mode in strict_modes or res_low in strict_res or has_refs):
                    errors.append(
                        f"{label} 在 1080p/4K、Ingredients 参考图或 Extend 模式下必须使用 8s（当前 {dval:g}s）"
                    )
        else:
            hi = spec["constrained_max_dur"] if b_mode in {"fl2v", "extend"} else spec["max_dur"]
            lo = spec["min_dur"]
            if dval < lo or dval > hi:
                errors.append(f"{label}({b_mode or 'default'}) 时长 {dval:g}s 越界（允许 {lo:g}–{hi:g}s）")

    if aspect_ratio:
        ar = str(aspect_ratio).strip()
        if ar and ar not in spec["aspects"]:
            msg = f"{label} 不支持画幅 `{ar}`（仅 {' / '.join(spec['aspects'])}）"
            if spec.get("aspect_enforcement") == "warn":
                warnings.append(f"{label} 非常规画幅 `{ar}`（常见 {' / '.join(spec['aspects'])}；自托管端请确认参考图比例一致）")
            else:
                errors.append(msg)

    max_refs = spec.get("max_image_refs")
    if max_refs is not None and rc is not None and rc > max_refs:
        if key == "veo":
            errors.append(
                f"{label} Ingredients 参考图上限为 {max_refs} 张，当前传入 {rc} 张（超出部分会被静默忽略；请合并配角合成母板或拆镜）"
            )
        else:
            warnings.append(f"{label} 参考图数量 {rc} 超过建议上限 {max_refs}")

    return errors, warnings


def validate_effective_shot_config(cfg: dict, *, check_aspect: bool = True) -> tuple[list[str], list[str]]:
    """Validate a resolved shot config including unknown-model fallback and refs type validation."""
    errors: list[str] = []
    warnings: list[str] = []

    raw_refs = cfg.get("refs")
    ref_count: int | None
    if raw_refs is None:
        ref_count = 0
    elif isinstance(raw_refs, (list, tuple)):
        ref_count = len(raw_refs)
    else:
        errors.append(f"refs 字段必须为列表，当前为 {type(raw_refs).__name__}")
        ref_count = None

    target: str | None = cfg.get("raw_model")
    if cfg.get("unknown_model"):
        fb = cfg.get("fallback_spec_key")
        if fb:
            warnings.append(
                f"未知模型 `{cfg['unknown_model']}` 未在单源规格表注册，已回退至后端 `{cfg['backend']}`（{fb}）最低安全门禁"
            )
            target = fb
        else:
            warnings.append(f"未知模型 `{cfg['unknown_model']}` 未在单源规格表注册，跳过模型专属时长/画幅上限校验")
            target = None

    ar = cfg.get("aspect_ratio") if check_aspect else None
    s_err, s_warn = validate_shot_spec(
        target,
        duration=cfg.get("duration"),
        aspect_ratio=ar,
        mode=cfg.get("mode") or "",
        resolution=cfg.get("resolution") or "",
        ref_count=ref_count,
    )
    errors.extend(s_err)
    warnings.extend(s_warn)
    return errors, warnings


def lint_negative_polarity(negative: list[str] | str | None, backend_or_model: str | None) -> list[str]:
    """Check negative-prompt grammar polarity & Flow safety risks against the target model's delivery mode."""
    items = normalize_negative_items(negative)
    if not items:
        return []
    spec = get_model_spec(backend_or_model)
    if not spec:
        return []
    mode = spec.get("negative_mode")
    family = spec.get("family")

    warnings: list[str] = []
    # 1. Safety check first (never advise stripping `no` from a Flow safety-banned word like `no blood`)
    if family in {"omni", "veo"}:
        risky = [it for it in items if FLOW_SAFETY_NEG_RE.search(it)]
        if risky:
            sample = ", ".join(risky[:3])
            warnings.append(
                f"{spec['label']} 负面字段含 Flow/安全风控高危词（{sample}）—— 请直接删除该词（切勿去掉否定前缀后保留原词），改用正面安全画面描述"
            )
            items = [it for it in items if it not in risky]
            if not items:
                return warnings

    # 2. Dialect polarity / budget check
    if mode == "drop_positive_only":
        warnings.append(
            f"{spec['label']} 忽略负面提示词（negative_mode=drop_positive_only），请删除负面列表并改写为正面视觉描述"
        )
    elif mode == "field_nouns":
        bad = [it for it in items if NEG_PREFIX_RE.match(it)]
        if bad:
            sample = ", ".join(bad[:3])
            warnings.append(
                f"{spec['label']} 独立 negativePrompt 字段要求纯名词短语（写 `no X` 会被模型读取 `X`），"
                f"请去掉否定前缀：{sample}"
            )
    elif mode == "inline_short":
        max_n = int(spec.get("inline_neg_max_items") or 5)
        if len(items) > max_n:
            warnings.append(
                f"{spec['label']} 正文内联负面排除项过多（{len(items)} > {max_n}），建议精简至 ≤{max_n} 条高信噪比项"
            )
    return warnings


def main() -> int:
    ap = argparse.ArgumentParser(description="shortdrama-producer 单源模型规格注册表")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    for warning in staleness_warnings():
        print(f"[WARN] {warning}", file=sys.stderr)
    if args.json:
        print(json.dumps({"checked_on": CHECKED_ON, "models": MODELS, "variants": VARIANTS}, ensure_ascii=False, indent=2))
        return 0
    print(f"shortdrama-producer Model Registry (checked_on: {CHECKED_ON})\n")
    print(f"{'key':<10} {'label':<24} {'duration':<12} {'refs':<6} {'negative_mode':<20} {'aspects'}")
    print("-" * 96)
    for k, m in MODELS.items():
        dur = "/".join(str(x) for x in m["allowed_durations"]) + "s" if m["allowed_durations"] else f"{m['min_dur']:g}-{m['max_dur']:g}s"
        refs = str(m["max_image_refs"]) if m["max_image_refs"] is not None else "-"
        print(f"{k:<10} {m['label']:<24} {dur:<12} {refs:<6} {m['negative_mode']:<20} {' '.join(m['aspects'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
