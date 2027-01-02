"""Optional synchronous gflow driver. A ledger reservation always precedes launch."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from fractions import Fraction
import sqlite3
import shutil
import tempfile
import os
import subprocess
import time

if __package__:
    from . import common_io, flow_batch, runs
else:
    import common_io
    import flow_batch
    import runs

MODEL = "omni-1.2-flash"
GFLOW_MODELS = {
    "omni-1.2-flash": ("omni-1.2-flash", "omni"),
    "omni-1.2": ("omni-1.2", "omni"),
    "veo-3.1-lite": ("veo-lite", "veo-3.1-lite"),
    "veo-lite": ("veo-lite", "veo-3.1-lite"),
    "veo-lite-lp": ("veo-lite-lp", "veo-3.1-lite"),
}
VERSION = json.loads((Path(__file__).resolve().parents[1] / "manifest.json").read_text())["version"]


def _pipeline_module():
    if __package__:
        from . import pipeline
    else:
        import pipeline
    return pipeline


def _sd_key(job, root, record):
    eff_res = record["resolution"] if record["resolution"] != "default" else "720p"
    norm_job = job
    if record["resolution"] == "default":
        norm_job = dict(job)
        norm_job.pop("resolution", None)
    return flow_batch.shot_cache_key(norm_job, root, resolution=eff_res)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def prepare(job, root):
    prompt = job["prompt"].strip()
    raw_refs = job.get("refs", [])
    if not isinstance(raw_refs, list):
        raise ValueError("refs must be a list")
    if not prompt or any(f["severity"] == "ERROR" for f in flow_batch.scan_safety_words(prompt)):
        raise ValueError("missing or blocked prompt")
    raw_model = str(MODEL if job.get("model") is None else job.get("model")).strip().lower().replace("_", "-")
    if raw_model not in GFLOW_MODELS:
        raise ValueError(
            f"gflow CLI supports only omni-1.2-flash, omni-1.2, veo-lite, veo-lite-lp (got {raw_model!r})"
        )
    gflow_model, spec_key = GFLOW_MODELS[raw_model]
    if job.get("seed") is not None or any(job.get(k) for k in ("negative", "negative_prompt", "negativePrompt")):
        raise ValueError("gflow CLI does not support seed or negativePrompt flags")
    mode = str(job.get("mode") or "").strip().lower()
    sf_raw = job.get("start_frame")
    ef_raw = job.get("end_frame")
    sf_path = None
    ef_path = None
    if mode == "ingredients":
        if ef_raw:
            raise ValueError("end_frame is not supported in ingredients mode")
        refs = [(root / path).resolve() for path in raw_refs]
    else:
        if ef_raw and not sf_raw:
            raise ValueError("end_frame requires start_frame")
        if sf_raw:
            if raw_refs:
                raise ValueError("gflow CLI cannot combine start_frame (--initial-frame) with refs (--ref)")
            sf_path = (root / sf_raw).resolve()
            if not sf_path.is_file():
                raise ValueError(f"start_frame file not found: {sf_raw}")
            if ef_raw:
                ef_path = (root / ef_raw).resolve()
                if not ef_path.is_file():
                    raise ValueError(f"end_frame file not found: {ef_raw}")
            refs = []
        else:
            refs = [(root / path).resolve() for path in raw_refs]
    duration, aspect = job["duration"], job["aspect_ratio"]
    if type(duration) is not int:
        raise ValueError("duration must be an integer")
    raw_resolution = job.get("resolution")
    resolution = str(raw_resolution).strip().lower() if raw_resolution is not None else ""
    val_mode = "fl2v" if ef_path is not None else mode
    spec_errors, _ = flow_batch.model_specs.validate_shot_spec(
        spec_key,
        duration=duration,
        aspect_ratio=aspect,
        mode=val_mode,
        resolution=resolution,
        ref_count=len(refs),
    )
    if spec_errors:
        raise ValueError("; ".join(spec_errors))
    spec = flow_batch.model_specs.get_model_spec(spec_key) or {}
    max_refs = spec.get("max_image_refs")
    if max_refs is not None and len(refs) > max_refs:
        raise ValueError(f"{spec.get('label') or spec_key} reference count {len(refs)} exceeds limit {max_refs}")
    is_omni = gflow_model.startswith("omni-")
    if is_omni:
        if resolution not in ("360p", "720p"):
            raise ValueError("Omni gflow CLI requires resolution in ('360p', '720p')")
        rec_resolution = resolution
    else:
        rec_resolution = "default"
    record = dict(trial=job.get("trial", 1), case=job.get("case","production"), shot=job["id"], backend=gflow_model,
                  prompt=prompt, prompt_sha=digest(prompt.encode()), rules_version=VERSION,
                  refs_sha=[common_io.sha256_file(p) for p in refs], seed=None,
                  duration=duration, aspect=aspect, resolution=rec_resolution,
                  situation=job.get("situation",""), difficulty=job.get("difficulty",""),
                  strategy=job.get("strategy",""), ref_types=job.get("ref_types",[]))
    identity_keys = ["case", "shot", "trial", "backend", "prompt_sha",
                     "refs_sha", "duration", "aspect", "resolution"]
    if sf_path is not None:
        record["start_frame_sha"] = common_io.sha256_file(sf_path)
        identity_keys.append("start_frame_sha")
        if ef_path is not None:
            record["end_frame_sha"] = common_io.sha256_file(ef_path)
            identity_keys.append("end_frame_sha")
    if job.get("refs_sha") is not None and record["refs_sha"] != job["refs_sha"]:
        raise ValueError("benchmark reference digest mismatch")
    trial = record["trial"]
    if type(trial) is not int or not 1 <= trial <= 5:
        raise ValueError("invalid trial")
    if "script" in job:
        fixed = next((c for c in runs.cases() if c["case"] == record["case"]), None)
        if (not fixed or fixed["script"] != job["script"] or fixed["shot"] != record["shot"]
                or fixed["refs_sha"] != record["refs_sha"] or fixed["duration_s"] != duration):
            raise ValueError("unrecognized benchmark case")
        record["script_sha"] = digest(job["script"].encode())
        if job.get("experiment"):
            record["rules_version"] = VERSION + "/" + job["experiment"]
    elif trial != 1:
        raise ValueError("trial only applies to benchmark cases")
    # Metadata edits must not cause a new paid submission.
    identity = {k: record[k] for k in identity_keys}
    key = digest(json.dumps(identity, sort_keys=True).encode())
    runs.validate(dict(record, run_id=key, cost=None, wait_s=0, human_s=0))
    args = ["gflow","video","gen","--model",gflow_model,"--duration",str(duration),
            "--aspect",aspect]
    if is_omni:
        args.extend(["--resolution", resolution])
    args.extend(["--count","1","--json"])
    if sf_path is not None:
        args.extend(["--initial-frame", str(sf_path)])
        if ef_path is not None:
            args.extend(["--end-frame", str(ef_path)])
    else:
        for ref in refs:
            args.extend(["--ref",str(ref)])
    return key, record, args


def playable(path):
    if not path.is_file():
        return False
    result = subprocess.run(["ffprobe","-v","error","-select_streams","v:0",
                             "-show_entries","stream=codec_name","-of","csv=p=0",str(path)],
                            capture_output=True,timeout=30)
    return result.returncode == 0 and bool(result.stdout.strip())


def quote(prepared, state, cap, cache_dir=None, sd_keys=None):
    """Offline reservation ceiling. gflow's zero-cap generation can still submit."""
    previous, spent = {}, 0
    if (state / "queue.sqlite").exists():
        with sqlite3.connect((state / "queue.sqlite").resolve().as_uri()+"?mode=ro", uri=True) as db:
            previous = dict(db.execute("SELECT key,status FROM queue"))
            spent = db.execute("SELECT coalesce(sum(cap),0) FROM queue").fetchone()[0]
    keys = [k for k, _, _ in prepared]
    fresh = len(set(keys) - previous.keys())
    result = dict(mode="dry-run", count=len(keys), tasks=keys, new_tasks=fresh,
                  reserved_credits=spent, max_new_credits=fresh*cap if cap or not fresh else None,
                  provider_quote=None, existing={k: previous[k] for k in keys if k in previous})
    if cache_dir is not None:
        pipe = _pipeline_module()
        cdir = Path(cache_dir)
        result["sd_cache_hits"] = sum(1 for k in (sd_keys or []) if pipe.cache_get(cdir, k) is not None)
    return result


def update_log(state, key, status, started, payload=None):
    with runs.edit(state / "runs.jsonl") as rows:
        for row in rows:
            if row["run_id"] != key:
                continue
            if row.get("render_status") == "done":
                return
            row.update(render_status=status, wait_s=max(0, time.time()-started))
            if status == "done":
                row["result"] = str(state / (key + ".mp4"))
            if payload:
                if payload.get("media_id"):
                    row["media_id"] = payload["media_id"]
                if runs.number(payload.get("quoted_credits")):
                    row["quoted_credits"] = payload["quoted_credits"]
            runs.validate(row)
            return


def response(process):
    try:
        payload = json.loads(getattr(process, "stdout", None) or "{}")
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def destination(root, job):
    name = job["id"] + ".mp4"
    if (Path(name).name != name or job.get("output") != "videos/" + name
            or (root / "videos").is_symlink()):
        raise ValueError("placement requires a local videos/<shot>.mp4 output")
    return root / "videos" / name


def place(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise ValueError("refusing symlink output")
    if target.exists():
        if common_io.sha256_file(target) != common_io.sha256_file(source):
            raise ValueError(f"refusing to overwrite {target}")
        return
    with tempfile.NamedTemporaryFile(dir=target.parent) as tmp:
        with source.open("rb") as src:
            shutil.copyfileobj(src, tmp)
        tmp.flush()
        os.link(tmp.name, target)


def _streams(path):
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json",
                            str(path.resolve())], capture_output=True, check=True, timeout=30)
    return json.loads(probe.stdout)["streams"]


def align_audio(source, target):
    """Trim only a short, whole-packet AAC overhang on zero-based Flow clips."""
    streams = _streams(source)
    if len(streams) != 2 or {s["codec_type"] for s in streams} != {"video", "audio"}:
        return False
    audio, video = sorted(streams, key=lambda s: s["codec_type"])
    if (audio["codec_name"] != "aac" or audio.get("sample_rate") != "48000"
            or audio["time_base"] != "1/48000" or any(s.get("start_pts") != 0 for s in streams)
            or not all(s.get("duration_ts") and s.get("nb_frames") for s in streams)
            or audio["duration_ts"] != 1024 * int(audio["nb_frames"])):
        return False
    duration = video["duration_ts"] * Fraction(video["time_base"])
    samples = duration * 48000
    # Only fix a whole number of samples and at most two trailing AAC packets.
    if samples.denominator != 1 or not 960 < audio["duration_ts"] - samples <= 2048:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        fixed = Path(folder) / "aligned.mp4"
        # -t excludes packets starting past the cut. Shorten the last packet's
        # presentation duration without re-encoding its payload or moving its PTS.
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(source.resolve()),
                        "-map", "0", "-c", "copy", "-t", f"{float(duration):.9f}",
                        "-bsf:a", rf"setts=duration=min(DURATION\,{samples}-PTS)",
                        "-movie_timescale", "48000", "-movflags", "+faststart", str(fixed)],
                       check=True, timeout=120)
        a, v = sorted(_streams(fixed), key=lambda s: s["codec_type"])
        if (v["nb_frames"] != video["nb_frames"] or any(
                s["start_pts"] != 0 or s["duration_ts"] * Fraction(s["time_base"]) != duration
                for s in (a, v))):
            raise ValueError("AAC alignment failed verification")
        place(fixed, target)
    return True


def _align_download(path):
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        fixed = Path(folder) / "take.mp4"
        if align_audio(path, fixed):
            place(path, path.with_suffix(".original.mp4"))
            os.replace(fixed, path)


def execute(jobs, root, state, *, authorize=False, budget=0, cap=0, launch=subprocess.run,
            place_outputs=False, cache_dir=None):
    prepared = [prepare(job, root) for job in jobs]
    sd_keys = [_sd_key(job, root, record) for job, (_, record, _) in zip(jobs, prepared)] if cache_dir is not None else None
    if type(cap) is not int or cap < 0 or type(budget) is not int or budget < 0:
        raise ValueError("expected nonnegative integer credits")
    if not authorize and not place_outputs:
        return quote(prepared, state, cap, cache_dir=cache_dir, sd_keys=sd_keys)
    if authorize and not 0 < cap <= budget:
        raise ValueError("explicit positive per-job cap and total credit budget required")
    targets = [destination(root, j) for j in jobs] if place_outputs else []
    if targets and len(set(targets)) != len(targets):
        raise ValueError("duplicate output paths")
    if not authorize and not (state / "queue.sqlite").exists():
        raise ValueError("no completed tasks to place")
    state.mkdir(parents=True, exist_ok=True)
    results = []
    with sqlite3.connect(state / "queue.sqlite", timeout=30) as db:
        db.execute("CREATE TABLE IF NOT EXISTS queue (key TEXT PRIMARY KEY, shot TEXT, cap INTEGER, started REAL, status TEXT)")
        for i, (key, record, args) in enumerate(prepared):
            out = state / (key + ".mp4")
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT started,status,cap FROM queue WHERE key=?", (key,)).fetchone()
            if row:
                started, status, reserved = row
                db.commit()
                if status != "done" or not playable(out):
                    raise RuntimeError(f"{key}: reconcile with gflow data before recovery; never resubmit")
            else:
                if not authorize:
                    raise ValueError("placement requires completed tasks")
                if out.exists() or (targets and (targets[i].exists() or targets[i].is_symlink())):
                    raise ValueError("output exists before submission")
                shot = json.dumps([record["case"],record["shot"],record["trial"]])
                if db.execute("SELECT count(*) FROM queue WHERE shot=?", (shot,)).fetchone()[0] >= 3:
                    raise ValueError("three attempts reached; simplify to a single action or show its end state")
                if db.execute("SELECT coalesce(sum(cap),0) FROM queue").fetchone()[0] + cap > budget:
                    raise ValueError("credit budget exhausted")
                started, reserved = time.time(), cap
                db.execute("INSERT INTO queue VALUES (?,?,?,?,?)",(key,shot,cap,started,"reserved"))
                db.commit()
            log = state / "runs.jsonl"
            if not any(r["run_id"] == key for r in runs.read_runs(log)):
                runs.append_run(log, dict(record, run_id=key, reserved_credits=reserved,
                                          cost=None, human_s=0, wait_s=0, render_status="reserved"))
            payload = {}
            if not row:
                try:
                    if prepare(jobs[i], root)[0] != key:
                        raise ValueError("reference changed while waiting in queue")
                    proc = launch(args + ["--out-file",str(out),"--max-credits",str(cap),"--",record["prompt"]],
                                  check=True, capture_output=True, timeout=3600)
                    payload = response(proc)
                    if payload.get("succeeded") is False or not playable(out):
                        raise RuntimeError(f"{key}: missing or unreadable output; reservation retained")
                    _align_download(out)
                except BaseException as exc:
                    update_log(state, key, "interrupted", started, payload or response(exc))
                    raise
                db.execute("UPDATE queue SET status='done' WHERE key=?", (key,))
                db.commit()
            update_log(state, key, "done", started, payload)
            if cache_dir is not None:
                _pipeline_module().cache_put(Path(cache_dir), sd_keys[i], out, kind="clip")
            if targets:
                place(out, targets[i])
            results.append(str(out))
    return results


def confirm_failure(state, key):
    """Operator confirmed no usable media. Keep the budget and attempt reservation."""
    with sqlite3.connect((state / "queue.sqlite").resolve().as_uri()+"?mode=rw", uri=True) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT status FROM queue WHERE key=?", (key,)).fetchone()
        if row != ("reserved",) or (state/(key+".mp4")).exists():
            raise ValueError("only unresolved tasks with no local output can be closed")
        with runs.edit(state / "runs.jsonl") as rows:
            entry = next((r for r in rows if r["run_id"] == key), None)
            if not entry or entry.get("render_status") not in ("interrupted", "failed"):
                raise ValueError("check interrupted submission before closing")
            entry["render_status"] = "failed"
        db.execute("UPDATE queue SET status='failed' WHERE key=?", (key,))


def recover(state, key, source, media_id=None, cache_dir=None, sd_key=None):
    """Import an operator-confirmed download without calling the provider."""
    if not playable(source):
        raise ValueError("recovered clip is not playable")
    with sqlite3.connect((state / "queue.sqlite").resolve().as_uri()+"?mode=rw", uri=True) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT status,started FROM queue WHERE key=?", (key,)).fetchone()
        out = state / (key + ".mp4")
        if not row or row[0] == "failed" or (row[0] != "reserved" and out.exists()):
            raise ValueError("expected a reserved task or missing completed file")
        if source.resolve() != out.resolve():
            place(source, out)
        _align_download(out)
        db.execute("UPDATE queue SET status='done' WHERE key=?", (key,))
    update_log(state, key, "done", row[1], {"media_id": media_id})
    if cache_dir is not None and sd_key:
        _pipeline_module().cache_put(Path(cache_dir), sd_key, out, kind="clip")


def reconcile(state, key, media_id=None, *, download=False, launch=subprocess.run):
    row = next((r for r in runs.read_runs(state / "runs.jsonl") if r["run_id"] == key), None)
    if not row:
        raise ValueError("unknown task")
    known = row.get("media_id")
    if known and media_id and known != media_id:
        raise ValueError("media ID mismatch")
    media_id = known or media_id
    if not media_id or media_id.startswith("-"):
        raise ValueError("supply --media-id after checking gflow data list videos")
    if not download:
        proc = launch(["gflow","data","media",media_id,"--check","--json"],
                      check=True, capture_output=True, timeout=120)
        return json.loads(proc.stdout)
    with tempfile.TemporaryDirectory(dir=state) as folder:
        proc = launch(["gflow","download",media_id,"--out",folder,"--json"],
                      check=True, capture_output=True, timeout=600)
        data = json.loads(proc.stdout)
        source = Path(data["path"]).resolve()
        if data["media_id"] != media_id or not source.is_relative_to(Path(folder).resolve()):
            raise ValueError("unexpected download response")
        recover(state, key, source, media_id)
    return {"task": key, "result": str(state / (key + ".mp4"))}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("jobs", type=Path, help="jobs JSON, or local MP4 with --align-audio")
    p.add_argument("--state",type=Path,default=Path(".render"))
    action = p.add_mutually_exclusive_group()
    action.add_argument("--align-audio", type=Path, metavar="OUTPUT", help="local AAC tail repair only")
    action.add_argument("--authorize-spend",action="store_true")
    action.add_argument("--quote",action="store_true",help="offline ceiling only (default)")
    action.add_argument("--confirm-failed",metavar="TASK",help="close a confirmed interruption with no result, keeping budget reserved")
    action.add_argument("--status",action="store_true")
    action.add_argument("--recover",nargs=2,metavar=("TASK","DOWNLOADED_MP4"))
    action.add_argument("--check",metavar="TASK")
    action.add_argument("--download",metavar="TASK")
    p.add_argument("--media-id")
    p.add_argument("--place",action="store_true",help="copy completed takes to videos/ without overwriting")
    p.add_argument("--budget",type=int,default=0)
    p.add_argument("--cap",type=int,default=0)
    p.add_argument("--cache-dir",type=Path,help="optional .sd_cache directory for cross-layer clip caching")
    p.add_argument("--experiment", help="固定十题的规则组标识，例如 manual 或 structured")
    p.add_argument("--trial",type=int,choices=range(1,6),default=1)
    a = p.parse_args()
    state = a.state.resolve()
    if a.align_audio:
        if a.place or a.media_id:
            p.error("local alignment cannot place or fetch media")
        changed = align_audio(a.jobs, a.align_audio)
        print(json.dumps({"aligned": changed, "result": str(a.align_audio if changed else a.jobs)}))
        return
    if a.place and (a.confirm_failed or a.quote or a.status or a.check or a.download or a.recover):
        p.error("--place works alone or with --authorize-spend")
    if a.media_id and not (a.check or a.download):
        p.error("--media-id requires --check or --download")
    if a.confirm_failed:
        confirm_failure(state, a.confirm_failed)
        return
    if a.check or a.download:
        print(json.dumps(reconcile(state, a.check or a.download, a.media_id, download=bool(a.download))))
        return
    if a.recover:
        recover(state, a.recover[0], Path(a.recover[1]))
        return
    if a.status:
        with sqlite3.connect((state / "queue.sqlite").as_uri()+"?mode=ro",uri=True) as db:
            print(json.dumps(db.execute("SELECT key,shot,cap,status FROM queue").fetchall()))
        return
    jobs = json.loads(a.jobs.read_text(encoding="utf-8"))
    if jobs and "script" in jobs[0]:
        jobs = [dict(j,trial=a.trial,id=j["shot"],prompt=j.get("prompt", j["script"]),refs=[j["ref"]],duration=j["duration_s"],
                     aspect_ratio="9:16",resolution="360p") for j in jobs]
    elif a.trial != 1:
        p.error("--trial only applies to benchmark cases")
    if a.experiment:
        if not all("script" in j for j in jobs):
            p.error("--experiment requires benchmark jobs")
        for job in jobs:
            job["experiment"] = a.experiment
    print(json.dumps(execute(jobs,a.jobs.parent,state,authorize=a.authorize_spend,
                             budget=a.budget,cap=a.cap,place_outputs=a.place,
                             cache_dir=a.cache_dir),ensure_ascii=False,indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc))
