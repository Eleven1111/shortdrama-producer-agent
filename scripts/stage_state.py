"""Cross-stage input-hash ledger for detecting stale downstream stage outputs."""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import tempfile

if __package__:
    from . import common_io
else:
    import common_io

STAGE_ORDER = ("0", "2", "4", "4.5", "8", "9")


def _atomic_write_json(path: pathlib.Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f"{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def record_stage(
    state_path: pathlib.Path,
    stage: str,
    ok: bool,
    inputs: dict[str, pathlib.Path | None],
    *,
    version: str,
) -> dict:
    """Atomically record a stage check result alongside SHA-256 digests of its inputs."""
    state_path = pathlib.Path(state_path).expanduser().resolve()
    data = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {"schema": "stage-state-v1", "stages": {}}
    rec_inputs: dict[str, dict] = {}
    for name, raw_p in sorted(inputs.items()):
        if raw_p is None:
            continue
        p = pathlib.Path(raw_p).expanduser().resolve()
        sha = common_io.sha256_file(p) if p.is_file() else None
        rec_inputs[name] = {"path": str(p), "sha256": sha}
    entry = {
        "ok": bool(ok),
        "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "version": str(version),
        "inputs": rec_inputs,
    }
    data.setdefault("stages", {})[str(stage)] = entry
    _atomic_write_json(state_path, data)
    return entry


def inspect_state(state_path: pathlib.Path) -> dict:
    """Check recorded input SHA-256s and propagate stale status down STAGE_ORDER."""
    state_path = pathlib.Path(state_path).expanduser().resolve()
    if not state_path.is_file():
        return {"exists": False, "stages": {}, "stale_stages": []}
    data = json.loads(state_path.read_text(encoding="utf-8"))
    recorded = data.get("stages") or {}
    ordered_stages = [s for s in STAGE_ORDER if s in recorded]
    ordered_stages.extend(s for s in sorted(recorded) if s not in STAGE_ORDER)

    stages_out: dict[str, dict] = {}
    stale_stages: list[str] = []
    upstream_stale: str | None = None

    for st in ordered_stages:
        rec = recorded[st]
        changed: list[dict] = []
        for name, meta in sorted((rec.get("inputs") or {}).items()):
            p_str = str((meta or {}).get("path") or "")
            old_sha = (meta or {}).get("sha256")
            p = pathlib.Path(p_str) if p_str else None
            cur_sha = common_io.sha256_file(p) if (p and p.is_file()) else None
            if cur_sha != old_sha:
                changed.append({
                    "name": name,
                    "path": p_str,
                    "recorded_sha256": old_sha,
                    "current_sha256": cur_sha,
                })
        if changed or upstream_stale is not None:
            status = "stale"
            if changed and upstream_stale is not None:
                stale_because = f"upstream_stage:{upstream_stale}; inputs_changed"
            elif changed:
                stale_because = "inputs_changed"
            else:
                stale_because = f"upstream_stage:{upstream_stale}"
            if upstream_stale is None:
                upstream_stale = st
            stale_stages.append(st)
        else:
            status = "fresh" if rec.get("ok") else "failed"
            stale_because = None
        stages_out[st] = {
            "status": status,
            "ok": bool(rec.get("ok")),
            "checked_at": rec.get("checked_at"),
            "version": rec.get("version"),
            "changed_inputs": changed,
            "stale_because": stale_because,
        }

    return {
        "exists": True,
        "path": str(state_path),
        "stages": stages_out,
        "stale_stages": stale_stages,
    }
