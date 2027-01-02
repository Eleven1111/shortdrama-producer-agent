"""Opt-in AI-generated content disclosure compliance tests (v5.6.1)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import assemble
import preflight


def _probe_format_tags(video: Path) -> dict[str, str]:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", str(video)],
        capture_output=True, text=True, check=True,
    )
    raw = (json.loads(proc.stdout).get("format") or {}).get("tags") or {}
    return {str(k).lower(): str(v) for k, v in raw.items()}


def _probe_frame_count(video: Path) -> int:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", str(video)],
        capture_output=True, text=True, check=True,
    )
    streams = json.loads(proc.stdout).get("streams") or []
    v = next(s for s in streams if s.get("codec_type") == "video")
    return int(v["nb_frames"])


def _extract_corner_rgb(video: Path, width: int, height: int) -> bytes:
    raw = subprocess.check_output(
        [
            "ffmpeg", "-v", "error", "-i", str(video),
            "-frames:v", "1", "-vf", f"crop={width // 2}:{height // 3}:{width // 2}:0",
            "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
        ]
    )
    return raw


def _write_legacy_pass_verdict(verdict_path: Path, video_path: Path) -> None:
    sha = hashlib.sha256(video_path.read_bytes()).hexdigest()
    verdict_path.write_text(
        json.dumps(
            {
                "independent_auditor": True,
                "verdict": "PASS",
                "critical_count": 0,
                "video_sha256": sha,
            }
        ),
        encoding="utf-8",
    )


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg and ffprobe")
class TestAIDisclosureCompliance(unittest.TestCase):
    def _make_project(self, root: Path, *, compliance: dict | None = None) -> Path:
        root.mkdir(parents=True, exist_ok=True)
        clip = root / "clip.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-f", "lavfi", "-i", "color=c=0x224466:s=320x180:r=24:d=1",
                "-f", "lavfi", "-i", "sine=f=440:r=48000:d=1",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                str(clip),
            ],
            check=True,
        )
        manifest = {
            "title": "compliance-test",
            "meta": {"aspect_ratio": "16:9", "width": 320, "height": 180, "preset": "ultrafast"},
            "shots": [{"id": "s1", "video_file": "clip.mp4"}],
        }
        if compliance is not None:
            manifest["compliance"] = compliance
        mp = root / "production_manifest.json"
        mp.write_text(json.dumps(manifest), encoding="utf-8")
        return mp

    def test_assemble_disclosure_default_vs_explicit_and_meta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mp = self._make_project(root)

            # Default OFF: no metadata, no ledger entry
            plain = root / "plain.mp4"
            plain_ledger = root / "plain_ledger.json"
            assemble.assemble_film(mp, plain, ledger_path=plain_ledger)
            plain_tags = _probe_format_tags(plain)
            self.assertNotIn("aigc_disclosure", plain_tags)
            self.assertNotIn("aigc", plain_tags.get("comment", "").lower())
            plain_ledger_data = json.loads(plain_ledger.read_text(encoding="utf-8"))
            self.assertNotIn("ai_disclosure", plain_ledger_data)
            plain_frames = _probe_frame_count(plain)
            self.assertEqual(plain_frames, 24)
            plain_corner = _extract_corner_rgb(plain, 320, 180)

            # Explicit label + implicit metadata via kwargs
            labeled = root / "labeled.mp4"
            labeled_ledger = root / "labeled_ledger.json"
            assemble.assemble_film(mp, labeled, ledger_path=labeled_ledger, ai_disclosure_label="AI生成")
            tags = _probe_format_tags(labeled)
            self.assertIn("aigc_disclosure", tags)
            payload = json.loads(tags["aigc_disclosure"])
            self.assertTrue(payload["aigc"])
            self.assertEqual(payload["label"], "AI生成")
            self.assertIn("AIGC", tags.get("comment", ""))
            self.assertEqual(_probe_frame_count(labeled), plain_frames)
            labeled_corner = _extract_corner_rgb(labeled, 320, 180)
            self.assertNotEqual(labeled_corner, plain_corner)
            labeled_ledger_data = json.loads(labeled_ledger.read_text(encoding="utf-8"))
            self.assertEqual(
                labeled_ledger_data["ai_disclosure"],
                {
                    "enabled": True,
                    "explicit_label": "AI生成",
                    "implicit_metadata": True,
                    "position": "top-right",
                },
            )

            # Metadata-only via CLI --ai-disclosure-meta
            meta_only = root / "meta_only.mp4"
            meta_ledger = root / "meta_ledger.json"
            subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).resolve().parents[1] / "scripts" / "assemble.py"),
                    str(mp), "--out", str(meta_only), "--ledger", str(meta_ledger),
                    "--ai-disclosure-meta",
                ],
                check=True,
            )
            meta_tags = _probe_format_tags(meta_only)
            self.assertIn("aigc_disclosure", meta_tags)
            self.assertEqual(json.loads(meta_tags["aigc_disclosure"])["label"], "AI生成内容")
            self.assertIn("AIGC", meta_tags.get("comment", ""))
            self.assertEqual(_extract_corner_rgb(meta_only, 320, 180), plain_corner)
            self.assertEqual(_probe_frame_count(meta_only), plain_frames)

    def test_manifest_compliance_and_preflight_deliver_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mp = self._make_project(
                root / "disclosed",
                compliance={
                    "ai_disclosure": {
                        "enabled": True,
                        "explicit_label": "AI生成内容",
                        "implicit_metadata": True,
                        "position": "bottom-right",
                    },
                    "require_ai_disclosure": True,
                },
            )
            disclosed = root / "disclosed.mp4"
            assemble.assemble_film(mp, disclosed)
            disclosed_verdict = root / "disclosed_verdict.json"
            _write_legacy_pass_verdict(disclosed_verdict, disclosed)

            res_ok = preflight.check_deliver_stage(
                disclosed, disclosed_verdict,
                manifest=json.loads(mp.read_text(encoding="utf-8")),
                allow_legacy_verdict=True,
            )
            self.assertEqual(res_ok["errors"], [])
            self.assertTrue(res_ok["metrics"]["ai_disclosure_verified"])

            # Plain clip without AI metadata fails when required
            mp_plain = self._make_project(root / "plain")
            plain = root / "plain.mp4"
            assemble.assemble_film(mp_plain, plain)
            plain_verdict = root / "plain_verdict.json"
            _write_legacy_pass_verdict(plain_verdict, plain)

            res_default = preflight.check_deliver_stage(
                plain, plain_verdict, allow_legacy_verdict=True,
            )
            self.assertEqual(res_default["errors"], [])
            self.assertIsNone(res_default["metrics"]["ai_disclosure_verified"])

            res_fail = preflight.check_deliver_stage(
                plain, plain_verdict, allow_legacy_verdict=True, require_ai_disclosure=True,
            )
            self.assertFalse(res_fail["metrics"]["ai_disclosure_verified"])
            self.assertTrue(any("AI 生成内容隐式标识" in e for e in res_fail["errors"]))

            cli_fail = subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).resolve().parents[1] / "scripts" / "preflight.py"),
                    "--stage", "deliver", "--video", str(plain), "--verdict", str(plain_verdict),
                    "--allow-legacy-verdict", "--require-ai-disclosure", "--json",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(cli_fail.returncode, 1)
            self.assertFalse(json.loads(cli_fail.stdout)["metrics"]["ai_disclosure_verified"])

            # False-positive guard: "not aigc test" in comment must NOT pass
            spoof = root / "spoof_comment.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error", "-i", str(plain),
                    "-c", "copy", "-metadata", "comment=not aigc test",
                    "-movflags", "+use_metadata_tags+faststart", str(spoof),
                ],
                check=True,
            )
            spoof_verdict = root / "spoof_verdict.json"
            _write_legacy_pass_verdict(spoof_verdict, spoof)
            res_spoof = preflight.check_deliver_stage(
                spoof, spoof_verdict, allow_legacy_verdict=True, require_ai_disclosure=True,
            )
            self.assertFalse(res_spoof["metrics"]["ai_disclosure_verified"])
            self.assertTrue(any("AI 生成内容隐式标识" in e for e in res_spoof["errors"]))


if __name__ == "__main__":
    unittest.main()
