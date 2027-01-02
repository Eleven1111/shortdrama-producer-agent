#!/usr/bin/env python3
"""Local generation ledger. No submission, implicit review or automatic reuse."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import tempfile
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path

BENCHMARK = Path(__file__).resolve().parents[1] / "benchmark"
VALID_SUITES = ("all", "core", "ad", "story")
REASONS = ("identity_drift", "hand_or_prop", "wrong_action", "lip_sync",
           "screen_text", "lighting_jump", "platform_block", "flat_performance",
           "incomprehensible", "no_empathy", "unclear_brand", "unconvincing_claim")
VALID_CONTENT_TYPES = ("drama", "ad", "branded_drama", "mood")
VALID_OBJECTIVES = ("brand_memory", "conversion", "organic_share", "branded_drama")
DELIVERY_NONNEG_KEYS = ("spend", "impressions", "views_2s", "views_6s", "conversions", "cpa", "shares", "sample_size")
DELIVERY_RATIO_KEYS = ("retention_2s", "retention_6s")
CREATIVE_META_KEYS = {"content_type", "concept_id", "hook_type", "brand_first_appear_s",
                      "objective", "placement", "win_condition", "min_sample_size"}


def cases(out=None, suite="all"):
    if suite not in VALID_SUITES:
        raise ValueError("invalid suite: " + str(suite))
    data = json.loads((BENCHMARK / "cases.json").read_text(encoding="utf-8"))
    if out:
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
    if len(data) != 20 or len({c["case"] for c in data}) != 20:
        raise ValueError("expected twenty distinct benchmark cases")
    suite_counts = Counter(c.get("suite") for c in data)
    if suite_counts["core"] != 10 or suite_counts["ad"] != 6 or suite_counts["story"] != 4:
        raise ValueError(f"unexpected suite counts: {dict(suite_counts)}")
    selected = data if suite == "all" else [c for c in data if c.get("suite") == suite]
    for case in selected:
        if hashlib.sha256(case["script"].encode()).hexdigest() != case["script_sha"]:
            raise ValueError("changed benchmark script: " + case["case"])
        plate = (BENCHMARK / case["ref"]).read_bytes()
        if hashlib.sha256(plate).hexdigest() != case["refs_sha"][0]:
            raise ValueError("changed benchmark reference: " + case["ref"])
        if out:
            (out / case["ref"]).write_bytes(plate)
    if out:
        (out / "cases.json").write_text(json.dumps(selected, ensure_ascii=False, indent=2), encoding="utf-8")
    return selected


def number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def validate(row):
    if not isinstance(row, dict):
        raise ValueError("expected a JSON object")
    for key in ("run_id", "case", "shot", "backend", "prompt_sha", "rules_version"):
        if not isinstance(row.get(key), str) or not row[key].strip():
            raise ValueError("missing or invalid " + key)
    if "cost" not in row or (row["cost"] is not None and not number(row["cost"])):
        raise ValueError("expected non-negative cost or null")
    if not number(row.get("reserved_credits", 0)):
        raise ValueError("invalid reserved_credits")
    for key in ("wait_s", "human_s"):
        if not number(row.get(key)):
            raise ValueError("missing or invalid " + key)
    for key in ("refs_sha", "ref_types"):
        values = row.get(key, [] if key == "ref_types" else None)
        if not isinstance(values, list) or not all(isinstance(x, str) and x for x in values):
            raise ValueError("invalid " + key)
    for key in ("situation", "difficulty", "prompt", "result", "strategy"):
        if key in row and not isinstance(row[key], str):
            raise ValueError("invalid " + key)
    accepted, reason, span = (row.get(k) for k in ("accepted", "reject_reason", "used_range_s"))
    if row.get("media_id") is not None and not isinstance(row["media_id"], str):
        raise ValueError("invalid media_id")
    status = row.get("render_status", "done")
    if status not in ("reserved", "interrupted", "done", "failed"):
        raise ValueError("invalid render_status")
    if accepted is not None and status != "done" and not (status == "failed" and accepted is False):
        raise ValueError("cannot review an unfinished render")
    if accepted is None:
        if reason is not None or span is not None:
            raise ValueError("pending run cannot contain a verdict")
        return
    if type(accepted) is not bool or not isinstance(row.get("reviewer"), str) or not row["reviewer"].strip():
        raise ValueError("review requires a named human and a boolean decision")
    if accepted:
        if (reason is not None or not isinstance(span, list) or len(span) != 2
                or not all(map(number, span)) or span[0] >= span[1]):
            raise ValueError("acceptance requires a positive usable interval")
        if "duration" in row and (not number(row["duration"]) or span[1] > row["duration"]):
            raise ValueError("usable interval exceeds generated duration")
    elif reason not in REASONS or span is not None:
        raise ValueError("rejection requires one known reason and no usable interval")


def read_runs(path):
    path = Path(path)
    if not path.exists():
        return []
    rows, ids = [], set()
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        try:
            row = json.loads(line)
            validate(row)
            if row["run_id"] in ids:
                raise ValueError("duplicate run_id")
        except ValueError as exc:
            raise ValueError(f"{path}:{i}: {exc}") from exc
        ids.add(row["run_id"])
        rows.append(row)
    return rows


@contextmanager
def edit(path):
    """Keep review and concurrent executor updates serialized across atomic replacement."""
    import fcntl
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        rows = read_runs(path)
        yield rows
        with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
            try:
                for row in rows:
                    validate(row)
                    tmp.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp.close()
                os.replace(tmp.name, path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)


def append_run(path, record):
    validate(record)
    if record.get("accepted") is not None:
        raise ValueError("record pending runs first, then review")
    with edit(path) as rows:
        for row in rows:
            if row["run_id"] == record["run_id"]:
                if any(row.get(k) != record.get(k) for k in (
                        "case", "shot", "backend", "prompt_sha", "refs_sha", "rules_version",
                        "trial", "script_sha", "duration", "aspect", "resolution", "seed")):
                    raise ValueError("conflicting run_id")
                return False
        rows.append(dict({"seed": None, "accepted": None, "reject_reason": None,
                          "used_range_s": None}, **record))
    return True


def review(path, run_id, reviewer, human_s, accept=None, reject=None, metadata=None):
    allowed = {"situation", "difficulty", "prompt", "ref_types", "rights", "strategy", "cost"}
    if metadata is not None and (not isinstance(metadata, dict) or not metadata.keys() <= allowed):
        raise ValueError("invalid review metadata")
    if not number(human_s) or (accept is None) == (reject is None):
        raise ValueError("provide review seconds and exactly one decision")
    with edit(path) as rows:
        for row in rows:
            if row["run_id"] == run_id:
                if row.get("accepted") is not None:
                    raise ValueError("already reviewed")
                if metadata:
                    if "cost" in metadata and row["cost"] is not None:
                        raise ValueError("cost already recorded")
                    if "prompt" in metadata and (not isinstance(metadata["prompt"], str) or
                            hashlib.sha256(metadata["prompt"].encode()).hexdigest() != row["prompt_sha"]):
                        raise ValueError("prompt differs from the generated prompt")
                    row.update(metadata)
                row.update(reviewer=reviewer, accepted=accept is not None, used_range_s=accept,
                           reject_reason=reject, human_s=row["human_s"] + human_s)
                validate(row)
                return row
        raise ValueError("unknown run_id")


def metrics(rows):
    judged = [r for r in rows if r.get("accepted") is not None]
    good = [r for r in judged if r["accepted"]]
    seconds = sum(r["used_range_s"][1] - r["used_range_s"][0] for r in good)
    cost = None if any(r["cost"] is None for r in judged) else sum(r["cost"] for r in judged)
    unknown = sum(r["cost"] is None for r in rows)
    human = sum(r["human_s"] for r in judged)
    return dict(total=len(rows), pending=len(rows)-len(judged), reviewed=len(judged),
                accepted=len(good), accepted_s=seconds, acceptance_rate=len(good)/len(judged) if judged else None,
                total_cost=None if unknown else sum(r["cost"] for r in rows), reviewed_cost=cost,
                unconfirmed_cost_count=unknown, reserved_credits=sum(r.get("reserved_credits", 0) for r in rows),
                cost_per_accepted_s=cost/seconds if seconds and cost is not None else None,
                human_s=sum(r["human_s"] for r in rows), reviewed_human_s=human,
                accepted_s_per_human_hour=seconds*3600/human if human else None,
                reject_reasons=dict(Counter(r["reject_reason"] for r in judged if not r["accepted"])))


def verified_trials(batch, fixed):
    """Exclude ambiguous attempts instead of choosing the best reroll."""
    by_slot = defaultdict(list)
    for row in batch:
        trial = row.get("trial")
        if row["case"] in fixed and type(trial) is int and 1 <= trial <= 5:
            by_slot[row["case"], trial].append(row)
    media = Counter(r["media_id"] for r in batch if r["case"] in fixed and r.get("media_id"))
    verified = {}
    for slot, attempts in by_slot.items():
        if len(attempts) != 1:
            continue
        row, case = attempts[0], fixed[slot[0]]
        if (row.get("accepted") is None or row["shot"] != case["shot"]
                or row["refs_sha"] != case["refs_sha"]
                or row.get("duration") != case["duration_s"]
                or row.get("script_sha", row["prompt_sha"]) != case["script_sha"]
                or not re.fullmatch("[0-9a-f]{64}", row["prompt_sha"])
                or ("prompt" in row and hashlib.sha256(row["prompt"].encode()).hexdigest() != row["prompt_sha"])
                or (row.get("media_id") and media[row["media_id"]] > 1)):
            continue
        verified[slot] = row
    return verified


def report(rows, backend=None, suite="all"):
    selected = [r for r in rows if not backend or r["backend"] == backend]
    fixed = {c["case"]: c for c in cases(suite=suite)}
    expected = len(fixed) * 5
    groups = defaultdict(list)
    for r in selected:
        groups[r["backend"], r["rules_version"]].append(r)
    coverage = []
    for (model, version), batch in sorted(groups.items()):
        counts = {name: sum(r["case"] == name and r["refs_sha"] == c["refs_sha"]
                            and r.get("accepted") is not None for r in batch) for name, c in fixed.items()}
        verified = verified_trials(batch, fixed)
        trials = {name: sorted(i for key, i in verified if key == name) for name in fixed}
        coverage.append(dict(backend=model, rules_version=version, reviewed_by_case=counts,
                             five_each=min(counts.values()) >= 5, metrics=metrics(batch),
                             verified_trials=trials, verified_five_each=len(verified) == expected,
                             benchmark_metrics=metrics(list(verified.values())),
                             unverified_benchmark_rows=sum(r["case"] in fixed for r in batch)-len(verified)))
    return dict(metrics=metrics(selected), coverage=coverage, required_cases=list(fixed),
                suite=suite,
                production_metrics=metrics([r for r in selected if r["case"] not in fixed]))


def compare(rows, backend, baseline, candidate, suite="all"):
    if baseline == candidate:
        raise ValueError("choose two different rules versions")
    fixed = {c["case"]: c for c in cases(suite=suite)}
    expected = len(fixed) * 5
    a, b = [verified_trials([r for r in rows if r["backend"] == backend and
                             r["rules_version"] == version], fixed) for version in (baseline, candidate)]
    slots = sorted(a.keys() & b.keys())
    shared_media = {r.get("media_id") for r in a.values() if r.get("media_id")}
    matched = [slot for slot in slots if b[slot].get("media_id") not in shared_media and
               all(a[slot].get(k) == b[slot].get(k) for k in ("aspect", "resolution", "seed"))]
    delta = sum(int(b[s]["accepted"]) - int(a[s]["accepted"]) for s in matched)
    complete = len(matched) == expected
    return dict(backend=backend, suite=suite, baseline=baseline, candidate=candidate, matched=len(matched),
                unmatched=[[name, i] for name in fixed for i in range(1, 6) if (name, i) not in matched],
                baseline_metrics=metrics([a[s] for s in matched]),
                candidate_metrics=metrics([b[s] for s in matched]),
                acceptance_rate_delta=delta/expected if complete else None,
                observed_no_drop=delta >= 0 if complete else None)


def terms(text):
    words = re.findall(r"[a-z0-9]+|[一-鿿]+", text.lower())
    return {key for w in words for key in ([w] if w.isascii() or len(w) < 2
                                           else [w[i:i+2] for i in range(len(w)-1)])}


def search(rows, situation, difficulty, backend=None):
    ranked, history = [], defaultdict(list)
    for r in rows:
        if (r.get("rights") not in ("owned", "licensed") or r.get("accepted") is None
                or (backend and r["backend"] != backend) or not r.get("prompt") or not r.get("result")):
            continue
        scores = []
        for key, query in (("situation", situation), ("difficulty", difficulty)):
            wanted = terms(query)
            matches = wanted & terms(r.get(key, ""))
            scores.append(len(matches)/len(wanted) if wanted else 0)
        if min(scores) > 0:
            ranked.append((sum(scores), r))
            history[r["backend"], r.get("strategy") or r["prompt_sha"]].append(r)
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    examples = [next((r for _, r in ranked if r["accepted"] is verdict), None) for verdict in (True, False)]
    candidates = [dict(backend=model, strategy=strategy, samples=len(batch),
                       acceptance_rate=sum(r["accepted"] for r in batch)/len(batch))
                  for (model, strategy), batch in history.items() if len(batch) >= 5]
    best = max(candidates, key=lambda c: (c["acceptance_rate"], c["samples"]), default=None)
    return dict(success=examples[0], failure=examples[1], top3=[r for _, r in ranked[:3]],
                recommendation=best, exploration_fraction=0.1 if best else None)


def retrieval_eval(rows, backend=None, labels=None):
    queries = json.loads((BENCHMARK / "queries.json").read_text(encoding="utf-8"))
    doc = (BENCHMARK.parent / "docs/retrieval-eval.md").read_text(encoding="utf-8")
    criteria = {k: (q, c) for k, q, c in re.findall(r"^\| (ZH-\d+) \| (.*?) \| (.*?) \|", doc, re.M)}
    if set(criteria) != set(queries) or len(queries) != 8:
        raise ValueError("expected eight documented queries")
    review = []
    for key, (situation, difficulty) in queries.items():
        top = search(rows, situation, difficulty, backend)["top3"]
        question, criterion = criteria[key]
        review.append(dict(id=key, question=question, criterion=criterion,
                           situation=situation, difficulty=difficulty,
                           top3=[dict(run_id=r["run_id"], result=r["result"], prompt_sha=r["prompt_sha"])
                                 for r in top]))
    digest = hashlib.sha256(json.dumps([backend, review], sort_keys=True).encode()).hexdigest()
    template = dict(snapshot=digest, reviewer="", judgments={
        item["id"]: {r["run_id"]: dict(relevant=None, reason="") for r in item["top3"]}
        for item in review})
    result = dict(backend=backend, queries=review, label_template=template, top1_hits=None,
                  top3_hits=None, top1_rate=None, top3_rate=None, meets_target=None)
    if labels is None:
        return result
    if (not isinstance(labels, dict) or labels.get("snapshot") != digest
            or not isinstance(labels.get("reviewer"), str) or not labels["reviewer"].strip()
            or not isinstance(labels.get("judgments"), dict)
            or labels["judgments"].keys() != queries.keys()):
        raise ValueError("expected current snapshot, named reviewer and eight judgments")
    first = hits = 0
    for key, expected in template["judgments"].items():
        judgments = labels["judgments"][key]
        if not isinstance(judgments, dict) or judgments.keys() != expected.keys():
            raise ValueError("label every retrieved run for " + key)
        relevant = []
        for run_id in expected:
            label = judgments[run_id]
            if (not isinstance(label, dict) or type(label.get("relevant")) is not bool
                    or not isinstance(label.get("reason"), str) or not label["reason"].strip()):
                raise ValueError("missing relevance decision or reason for " + key)
            relevant.append(label["relevant"])
        first += bool(relevant and relevant[0])
        hits += any(relevant)
    if not any(template["judgments"].values()):
        raise ValueError("no retrieved examples to review")
    result.update(reviewer=labels["reviewer"], top1_hits=first, top3_hits=hits,
                  top1_rate=first/8, top3_rate=hits/8, meets_target=hits >= 6)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, default=Path("runs.jsonl"))
    sub = parser.add_subparsers(dest="command", required=True)
    p_cases = sub.add_parser("cases")
    p_cases.add_argument("--out", type=Path)
    p_cases.add_argument("--suite", choices=VALID_SUITES, default="all")
    sub.add_parser("record").add_argument("file", type=Path)
    p_rep = sub.add_parser("report")
    p_rep.add_argument("--backend")
    p_rep.add_argument("--suite", choices=VALID_SUITES, default="all")
    p = sub.add_parser("compare")
    for name in ("backend", "baseline", "candidate"):
        p.add_argument("--" + name, required=True)
    p.add_argument("--suite", choices=VALID_SUITES, default="all")
    p = sub.add_parser("retrieval-eval")
    p.add_argument("--backend")
    p.add_argument("--labels", type=Path)
    p = sub.add_parser("review")
    p.add_argument("run_id")
    p.add_argument("--reviewer", required=True)
    p.add_argument("--metadata", type=Path, help="optional rights, retrieval fields and confirmed cost JSON")
    p.add_argument("--human-s", type=float, required=True, help="additional review seconds")
    choice = p.add_mutually_exclusive_group(required=True)
    choice.add_argument("--accept", type=float, nargs=2, metavar=("START", "END"))
    choice.add_argument("--reject", choices=REASONS)
    p = sub.add_parser("search")
    p.add_argument("--situation", required=True)
    p.add_argument("--difficulty", required=True)
    p.add_argument("--backend")
    a = parser.parse_args()
    try:
        if a.command == "cases":
            result = cases(a.out, suite=a.suite)
        elif a.command == "record":
            result = {"added": append_run(a.log, json.loads(a.file.read_text(encoding="utf-8")))}
        elif a.command == "review":
            metadata = json.loads(a.metadata.read_text(encoding="utf-8")) if a.metadata else None
            result = review(a.log, a.run_id, a.reviewer, a.human_s, a.accept, a.reject, metadata)
        elif a.command == "compare":
            result = compare(read_runs(a.log), a.backend, a.baseline, a.candidate, suite=a.suite)
        elif a.command == "retrieval-eval":
            labels = json.loads(a.labels.read_text(encoding="utf-8")) if a.labels else None
            result = retrieval_eval(read_runs(a.log), a.backend, labels)
        elif a.command == "report":
            result = report(read_runs(a.log), a.backend, suite=a.suite)
        else:
            result = search(read_runs(a.log), a.situation, a.difficulty, a.backend)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
