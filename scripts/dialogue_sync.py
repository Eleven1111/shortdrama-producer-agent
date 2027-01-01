"""Spot-check dialogue placement in the decoded master against scheduled WAVs.

This measures mix timing only. It cannot verify captions or visible mouth shapes.
"""
from __future__ import annotations

import math
import operator
from pathlib import Path
import struct
import subprocess

from assemble import _atempo_chain

RATE = 2000
SEARCH_S = 1.25


def _audio(path: Path, start: float, length: float, tempo: float = 1.0, *, float_mix=False) -> tuple:
    if not path.is_file():
        raise ValueError("missing media or dialogue WAV")
    # Match Stage 7's resampling order before comparing signed waveforms.
    filters = ["aformat=sample_rates=48000:channel_layouts=stereo"]
    if abs(tempo - 1.0) > 0.005:
        # FFmpeg may negotiate float samples for amix before time stretching.
        if float_mix:
            filters.append("aformat=sample_fmts=fltp")
        filters.append(_atempo_chain(tempo))
    filters.append("highpass=f=120")
    raw = subprocess.run([
        "ffmpeg", "-v", "error", "-nostdin", "-ss", str(start), "-i", str(path),
        "-map", "0:a:0", "-t", str(length), "-af", ",".join(filters),
        "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-",
    ], capture_output=True, check=True, timeout=30).stdout
    return struct.unpack(f"<{len(raw) // 2}h", raw)


def _match(video: Path, cue: dict, *, float_mix=False) -> dict:
    start = float(cue["start_s"])
    duration = min(float(cue["end_s"]) - start, 2.0)
    tempo = float(cue.get("atempo", 1.0))
    if not all(map(math.isfinite, (start, duration, tempo))) or start < 0 or duration <= 0 or tempo <= 0:
        raise ValueError("invalid schedule or atempo")
    ref = _audio(Path(cue.get("wav") or ""), 0, duration, tempo, float_mix=float_mix)
    n = len(ref)
    power = sum(x * x for x in ref)
    if n < RATE // 4 or power < n * 32**2:
        raise ValueError("insufficient dialogue or near-silent reference")

    left = max(0.0, start - SEARCH_S)
    mix = _audio(video, left, start - left + duration + SEARCH_S)
    # Normalized cross-correlation. Bound both the number of samples and search
    # range so a long film never requires loading its entire audio stream.
    energy = [0]
    for x in mix:
        energy.append(energy[-1] + x * x)
    scores = []
    for i in range(len(mix) - n + 1):
        local = energy[i + n] - energy[i]
        dot = sum(map(operator.mul, ref, mix[i:i+n])) if local else 0
        scores.append(dot / math.sqrt(power * local) if local else 0.0)
    if not scores or max(scores) < 0.65:
        if not float_mix and abs(tempo - 1.0) > 0.005:
            return _match(video, cue, float_mix=True)
        raise ValueError("no reliable match in search window")
    peak = max(scores)
    at = scores.index(peak)
    other = max((s for i, s in enumerate(scores) if abs(i - at) >= RATE // 25), default=None)
    if other is None or peak - other < 0.12:
        raise ValueError("ambiguous or repeated waveform")
    return {"status": "measured", "offset_ms": round(1000 * (left + at / RATE - start), 1),
            "correlation": round(peak, 3), "reason": "unique waveform match"}


def check_sync(video_path: str | Path, segments: list[dict]) -> list[dict]:
    """Sample up to five scheduled cues. Positive offset means audio is late."""
    cues = [cue for seg in segments for cue in (seg.get("dialogue_windows") or [])]
    if len(cues) > 5:
        cues = [cues[round(i * (len(cues) - 1) / 4)] for i in range(5)]
    results = []
    for cue in cues:
        row = {"id": cue.get("id"), "start_s": cue.get("start_s")}
        try:
            row.update(_match(Path(video_path), cue))
        except (OSError, subprocess.SubprocessError, KeyError, ValueError, TypeError) as exc:
            row.update(status="inconclusive", offset_ms=None, reason=str(exc))
        results.append(row)
    return results
