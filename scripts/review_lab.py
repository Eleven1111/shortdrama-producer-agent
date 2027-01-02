"""Offline blind comparisons and labeled, per-probe evaluation. No auto-release."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import secrets
import subprocess

import preflight

STORY_CALIBRATION_PATH = Path(__file__).resolve().parents[1] / "benchmark" / "story_calibration_pairs.json"


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_story_calibration_pairs(path: Path | None = None) -> list[dict]:
    """Load and verify integrity of the 10-pair story calibration benchmark."""
    p = path or STORY_CALIBRATION_PATH
    data = json.loads(p.read_text(encoding="utf-8"))
    pairs = data.get("pairs")
    if not isinstance(pairs, list) or len(pairs) != 10:
        raise ValueError(f"期望 10 对校准样本，当前 {len(pairs) if isinstance(pairs, list) else 'invalid'}")
    seen: set[str] = set()
    for pair in pairs:
        pid = str(pair.get("pair_id") or "")
        if not pid or pid in seen:
            raise ValueError(f"校准样本 pair_id 缺失或重复: {pid!r}")
        seen.add(pid)
        for kind in ("good", "bad"):
            txt = pair.get(f"{kind}_script")
            digest = pair.get(f"{kind}_sha256")
            if not isinstance(txt, str) or not txt.strip():
                raise ValueError(f"{pid}: 缺少 {kind}_script")
            if _sha256_text(txt) != digest:
                raise ValueError(f"{pid}: {kind}_script SHA256 校验失败")
    return pairs


def _binom_tail_ge(k: int, n: int, p: float = 0.5) -> float:
    return sum(math.comb(n, i) * (p ** i) * ((1.0 - p) ** (n - i)) for i in range(k, n + 1))


def export_story_calibration(out_dir: Path, reader_id: str, *, pairs_path: Path | None = None) -> dict:
    """Create a shuffled blind calibration packet (A/B labels hidden until scoring)."""
    if not reader_id.strip():
        raise ValueError("reader_id 不能为空")
    pairs = load_story_calibration_pairs(pairs_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    pub = out_dir / "public"
    pub.mkdir(exist_ok=True)
    rng = secrets.SystemRandom()
    public_pairs = []
    private_key = {"reader_id": reader_id.strip(), "pairs": {}}
    template_answers = {}
    for pair in pairs:
        pid = pair["pair_id"]
        good_is_a = bool(rng.randint(0, 1))
        a_txt, b_txt = (pair["good_script"], pair["bad_script"]) if good_is_a else (pair["bad_script"], pair["good_script"])
        public_pairs.append({"pair_id": pid, "A": a_txt, "B": b_txt})
        private_key["pairs"][pid] = {
            "category": pair["category"],
            "better": "A" if good_is_a else "B",
            "expected_defect": pair["expected_defect"],
        }
        template_answers[pid] = {"pick": "", "reason": ""}

    (pub / "pairs.json").write_text(json.dumps({"pairs": public_pairs}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (pub / "response_template.json").write_text(
        json.dumps({"reader_id": reader_id.strip(), "answers": template_answers}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out_dir / "private_key.json").write_text(json.dumps(private_key, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"share_only": str(pub), "total_pairs": len(pairs), "status": "awaiting_blind_calibration"}


def score_story_calibration(directory: Path, response_path: Path) -> dict:
    """Score a blind calibration response; >=9/10 grants blocking authority (p≈0.0107)."""
    key = json.loads((directory / "private_key.json").read_text(encoding="utf-8"))
    resp = json.loads(response_path.read_text(encoding="utf-8"))
    answers = resp.get("answers") or {}
    expected_pairs = key.get("pairs") or {}
    if set(answers.keys()) != set(expected_pairs.keys()):
        raise ValueError("回答的 pair_id 集合与校准集不一致")

    score = 0
    by_cat: dict[str, dict[str, int]] = {}
    details = []
    for pid, meta in sorted(expected_pairs.items()):
        ans = answers[pid]
        pick = str((ans.get("pick") if isinstance(ans, dict) else ans) or "").strip().upper()
        if pick not in ("A", "B"):
            raise ValueError(f"{pid}: pick 必须为 A 或 B，当前 {pick!r}")
        correct = pick == meta["better"]
        score += int(correct)
        cat = meta["category"]
        bucket = by_cat.setdefault(cat, {"correct": 0, "total": 0})
        bucket["total"] += 1
        bucket["correct"] += int(correct)
        details.append({"pair_id": pid, "category": cat, "picked": pick, "expected": meta["better"], "correct": correct})

    total = len(expected_pairs)
    p_val = round(_binom_tail_ge(score, total, 0.5), 5)
    passed = total == 10 and score >= 9
    return {
        "schema": "story-calibration-cert-v1",
        "reader_id": str(resp.get("reader_id") or key.get("reader_id") or "").strip(),
        "score": score,
        "total": total,
        "p_value": p_val,
        "by_category": by_cat,
        "passed_calibration": passed,
        "blocking_authority": passed,
        "mode": "blocking" if passed else "advisory",
        "human_validation_note": "模型盲读评分研究显示平均比人工高出约 0.38 分；重要项目定稿前至少找 3 位目标受众看预演。",
        "details": details,
    }


def blind_pair(a, b, directory, creator):
    """Give the reviewer only public/. Withhold the key and script until recall."""
    if not creator.strip() or preflight._sha256_file(a) == preflight._sha256_file(b):
        raise ValueError("two distinct cuts and a creator identifier are required")
    public = directory / "public"
    directory.mkdir(parents=True, exist_ok=False)
    public.mkdir()
    cuts = [a, b]
    secrets.SystemRandom().shuffle(cuts)
    key = {"creator": creator.strip(), "cuts": {}}
    for label, path in zip("AB", cuts):
        dest = public / (label + ".mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path),
                        "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1",
                        "-map_chapters", "-1", "-c", "copy", str(dest)], check=True)
        key["cuts"][label] = {"source": str(path.resolve()), "sha256": preflight._sha256_file(dest)}
    (directory / "private.json").write_text(json.dumps(key, ensure_ascii=False))
    form = {"reviewer": "", "recall": {"A": "", "B": ""}, "prefer": "", "continue_watching": None,
            "reason": "", "media": {k: v["sha256"] for k,v in key["cuts"].items()}}
    if form["media"]["A"] == form["media"]["B"]:
        raise ValueError("identical cuts after removing metadata")
    (public / "response.json").write_text(json.dumps(form, indent=2))
    return {"share_only": str(public), "status": "awaiting_blind_recall"}


def unblind(directory, response, script):
    key = json.loads((directory / "private.json").read_bytes())
    form = json.loads(response.read_bytes())
    reviewer = str(form["reviewer"]).strip().casefold()
    if not reviewer or reviewer == key["creator"].casefold():
        raise ValueError("use a different reviewer")
    for label, cut in key["cuts"].items():
        media = directory / "public" / (label + ".mp4")
        if preflight._sha256_file(media) != cut["sha256"] or form["media"][label] != cut["sha256"]:
            raise ValueError("blind media changed")
        if not isinstance(form["recall"][label],str) or not form["recall"][label].strip():
            raise ValueError("recall both cuts before script comparison")
    if (form["prefer"] not in ("A","B","tie") or type(form["continue_watching"]) is not bool
            or not form["reason"].strip()):
        raise ValueError("provide preference A/B/tie, continue_watching and reason")
    return {"status": "pending_human_comparison", "response": form, "key": key["cuts"],
            "script": script.read_text(encoding="utf-8")}


def evaluate(case, base):
    """Read labels separately. Never accept submitted probe predictions."""
    import media_judge
    path = base / case["video"]
    kind = case["probe"]
    if kind == "bars":
        return preflight.detect_test_pattern(path)
    seg = dict(index=0, id="fixture", start_s=case.get("start_s", 0), duration_s=case["duration_s"])
    manifest = {"assets": case.get("assets", {}), "shots": [dict(case["shot"], id="fixture")]}
    result = media_judge.measure(path, manifest, [seg], base)["segments"][0][kind]
    if result["status"] != "measured":
        return None
    if kind == "ocr":
        if not manifest["shots"][0].get("post", {}).get("continuity", {}).get("overlay"):
            raise ValueError("OCR requires expected overlay")
        return bool(result["unmatched"])
    metric = {"motion": "peak_fraction", "speech": "character_similarity", "face": "crop_correlation"}[kind]
    return result[metric] < case["threshold"]


def calibrate(labels):
    groups = {}
    seen = set()
    for case in json.loads(labels.read_bytes()):
        kind = case["probe"]
        identity = kind, preflight._sha256_file(labels.parent / case["video"]), case.get("start_s", 0)
        if identity in seen or type(case["defect"]) is not bool:
            raise ValueError("duplicate sample or invalid label")
        seen.add(identity)
        counts = groups.setdefault(kind, dict(good=0, bad=0, detected=0, false_positive=0,
                                             unknown=0, threshold=case.get("threshold")))
        if counts["threshold"] != case.get("threshold"):
            raise ValueError("use one threshold per probe")
        bad = case["defect"]
        result = evaluate(case, labels.parent)
        counts["bad" if bad else "good"] += 1
        counts["unknown"] += result is None
        if result:
            counts["detected" if bad else "false_positive"] += 1
    for c in groups.values():
        c["recall"] = c["detected"]/c["bad"] if c["bad"] else None
        c["false_positive_rate"] = c["false_positive"]/c["good"] if c["good"] else None
        c["meets_sample_targets"] = (min(c["good"],c["bad"]) >= 10 and c["unknown"] == 0
                                     and c["recall"] >= .9 and c["false_positive_rate"] <= .1)
    return {"mode": "shadow", "probes": groups}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    pair = sub.add_parser("pair")
    for name in ("a","b","directory"):
        pair.add_argument(name,type=Path)
    pair.add_argument("--creator",required=True)
    reveal = sub.add_parser("reveal")
    for name in ("directory","response","script"):
        reveal.add_argument(name,type=Path)
    sub.add_parser("calibrate").add_argument("labels",type=Path)
    sc_exp = sub.add_parser("story-calibrate-export", help="导出 10 对打乱顺序的剧本盲读校准包")
    sc_exp.add_argument("out_dir", type=Path)
    sc_exp.add_argument("--reader", required=True)
    sc_score = sub.add_parser("story-calibrate-score", help="对 10 对盲读校准结果计分（>=9/10 获放行权）")
    sc_score.add_argument("directory", type=Path)
    sc_score.add_argument("response", type=Path)
    a = parser.parse_args()
    try:
        if a.command == "pair":
            result = blind_pair(a.a,a.b,a.directory,a.creator)
        elif a.command == "reveal":
            result = unblind(a.directory,a.response,a.script)
        elif a.command == "story-calibrate-export":
            result = export_story_calibration(a.out_dir, a.reader)
        elif a.command == "story-calibrate-score":
            result = score_story_calibration(a.directory, a.response)
        else:
            result = calibrate(a.labels)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
