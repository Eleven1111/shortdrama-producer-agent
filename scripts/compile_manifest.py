#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""compile_manifest.py — 确定性短剧交付包编译器（零第三方依赖）。

将短剧批次文件（shots.md）或单镜文本编译为四类可直接交付/执行的产物：
  1. index.html              — 零外部依赖可复制网页（逐镜 Copy + Copy All，安全转义 <<<anchor>>>）
  2. all_prompts.txt         — 纯文本整包
  3. prompts/shot_NN.txt     — 剥离序列注释头的干净逐镜 prompt
  4. h3_shots.json           — 下游 MiniMax H3 批量渲染清单（h3_render.py --batch）
  5. omni_jobs.json          — 下游 Gemini Omni 1.2 Flash 批量清单（默认 360p 预览档）
  6. production_manifest.json — 项目级机器可读总清单（镜数/总时长/字符数/锚点列表）

用法：
  python3 scripts/compile_manifest.py <shots.md> --out-dir <dir>
  python3 scripts/compile_manifest.py <shots.md> --out-dir <dir> --title "买烟" --default-ref refs/hero.png
"""
from __future__ import annotations
import argparse, html, json, pathlib, re, sys

SHOT_HDR = re.compile(r"^#\s*shot\s+(\d+)\s*/\s*(\d+)\s*\|(.*)$", re.IGNORECASE)
META_LINE = re.compile(r"^#\s*(?:start|end)\s+(?:state|continuity)\s*[:：]", re.IGNORECASE)
DUR_RE = re.compile(r"\bduration\s*:\s*(\d+(?:\.\d+)?)", re.IGNORECASE)
RATIO_RE = re.compile(r"\b(16:9|9:16|21:9|1:1|4:3|3:4)\b")
ANCHOR_RE = re.compile(r"<<<([^<>]+)>>>")


def parse_blocks(text: str) -> list[dict]:
    """按 `# shot N / total | ...` 切镜；若无序列头则将全文作为单镜处理。"""
    lines = text.splitlines()
    blocks: list[dict] = []
    cur: dict | None = None

    for raw in lines:
        stripped = raw.strip()
        m = SHOT_HDR.match(stripped)
        if m:
            cur = {
                "n": int(m.group(1)),
                "total": int(m.group(2)),
                "header": stripped,
                "meta_lines": [],
                "body_lines": [],
            }
            blocks.append(cur)
            continue
        if cur is None:
            continue
        if META_LINE.match(stripped):
            cur["meta_lines"].append(stripped)
        else:
            cur["body_lines"].append(raw)

    if not blocks and text.strip():
        blocks = [{
            "n": 1,
            "total": 1,
            "header": "# shot 1 / 1 | single shot",
            "meta_lines": [],
            "body_lines": lines,
        }]

    parsed: list[dict] = []
    for idx, b in enumerate(blocks, 1):
        body = "\n".join(b["body_lines"]).strip()
        dur_m = DUR_RE.search(body)
        ratio_m = RATIO_RE.search(body)
        duration = int(round(float(dur_m.group(1)))) if dur_m else 10
        ratio = ratio_m.group(1) if ratio_m else "9:16"
        anchors = sorted(set(a.strip() for a in ANCHOR_RE.findall(body)))
        parsed.append({
            "id": f"shot_{b['n']:02d}",
            "n": b["n"],
            "total": b["total"] or len(blocks),
            "header": b["header"],
            "meta_lines": b["meta_lines"],
            "body": body,
            "char_count": len(body),
            "duration": duration,
            "aspect_ratio": ratio,
            "anchors": anchors,
        })
    return parsed


def build_html(title: str, shots: list[dict]) -> str:
    cards = []
    for s in shots:
        escaped_body = html.escape(s["body"])
        escaped_hdr = html.escape(s["header"])
        meta_html = "".join(
            f"<div class='meta'>{html.escape(line)}</div>" for line in s["meta_lines"]
        )
        cards.append(
            f"""<section class="card" data-shot="{s['id']}">
  <div class="card-head">
    <div>
      <h2>{escaped_hdr}</h2>
      <div class="badges">
        <span>{s['duration']}s</span>
        <span>{html.escape(s['aspect_ratio'])}</span>
        <span>{s['char_count']} chars</span>
      </div>
    </div>
    <button type="button" class="copy-btn" onclick="copyShot('{s['id']}', this)">Copy</button>
  </div>
  {meta_html}
  <pre id="prompt-{s['id']}">{escaped_body}</pre>
</section>"""
        )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} — Prompt Bundle</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; max-width: 960px; margin: 24px auto; padding: 0 16px; background: #0f1115; color: #e8ecf2; }}
  header {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; border-bottom: 1px solid #2a303c; padding-bottom: 14px; margin-bottom: 20px; }}
  h1 {{ font-size: 20px; margin: 0; }}
  h2 {{ font-size: 14px; margin: 0 0 6px; color: #9ec5fe; font-weight: 600; }}
  .card {{ background: #161a22; border: 1px solid #2a303c; border-radius: 10px; padding: 14px 16px; margin-bottom: 16px; }}
  .card-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }}
  .badges span {{ display: inline-block; font-size: 12px; padding: 2px 8px; margin-right: 6px; border-radius: 999px; background: #232a36; color: #b8c4d9; }}
  .meta {{ font-size: 12px; color: #9aa7bd; margin-top: 4px; font-family: ui-monospace, SFMono-Regular, monospace; }}
  pre {{ white-space: pre-wrap; word-break: break-word; background: #0c0e12; border: 1px solid #232a36; border-radius: 8px; padding: 12px; font-size: 13px; line-height: 1.5; margin: 10px 0 0; }}
  button {{ background: #3b82f6; color: #fff; border: 0; border-radius: 6px; padding: 6px 12px; font-size: 13px; cursor: pointer; }}
  button:hover {{ background: #2563eb; }}
</style>
</head>
<body>
<header>
  <div>
    <h1>{html.escape(title)}</h1>
    <div class="meta">{len(shots)} shots · total {sum(s['duration'] for s in shots)}s</div>
  </div>
  <button type="button" id="copy-all-btn" onclick="copyAll(this)">Copy All</button>
</header>
{"".join(cards)}
<script>
function copyText(text, btn) {{
  navigator.clipboard.writeText(text).then(() => {{
    const old = btn.textContent;
    btn.textContent = 'Copied';
    setTimeout(() => btn.textContent = old, 1200);
  }});
}}
function copyShot(id, btn) {{
  const el = document.getElementById('prompt-' + id);
  copyText(el ? el.textContent : '', btn);
}}
function copyAll(btn) {{
  const blocks = Array.from(document.querySelectorAll('section.card')).map((sec) => {{
    const h = sec.querySelector('h2').textContent;
    const body = sec.querySelector('pre').textContent;
    return h + '\\n' + body;
  }});
  copyText(blocks.join('\\n\\n'), btn);
}}
</script>
</body>
</html>
"""


def compile_bundle(
    src_text: str,
    out_dir: pathlib.Path,
    title: str = "Short-Drama Bundle",
    default_ref: str = "refs/character_sheet.png",
    omni_resolution: str = "360p",
) -> dict:
    shots = parse_blocks(src_text)
    if not shots:
        raise ValueError("空输入：未解析到任何 prompt")

    out_dir.mkdir(parents=True, exist_ok=True)
    prompts_dir = out_dir / "prompts"
    prompts_dir.mkdir(parents=True, exist_ok=True)

    h3_shots = []
    omni_jobs = []
    all_txt_chunks = []

    for s in shots:
        pfile = prompts_dir / f"{s['id']}.txt"
        pfile.write_text(s["body"] + "\n", encoding="utf-8")

        header_block = "\n".join([s["header"], *s["meta_lines"]])
        all_txt_chunks.append(f"{header_block}\n{s['body']}\n")

        h3_sec = max(5, min(15, s["duration"]))
        h3_shots.append({
            "id": s["id"],
            "image": default_ref,
            "prompt": f"prompts/{s['id']}.txt",
            "out": f"videos/{s['id']}.mp4",
            "seconds": h3_sec,
        })

        omni_ratio = s["aspect_ratio"] if s["aspect_ratio"] in ("16:9", "9:16") else "16:9"
        omni_dur = max(3, min(15, s["duration"]))
        omni_jobs.append({
            "id": s["id"],
            "prompt": s["body"],
            "duration": omni_dur,
            "aspect_ratio": omni_ratio,
            "resolution": omni_resolution,
            "output": f"videos/{s['id']}.mp4",
        })

    (out_dir / "index.html").write_text(build_html(title, shots), encoding="utf-8")
    (out_dir / "all_prompts.txt").write_text("\n".join(all_txt_chunks), encoding="utf-8")
    (out_dir / "h3_shots.json").write_text(
        json.dumps(h3_shots, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "omni_jobs.json").write_text(
        json.dumps(omni_jobs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    manifest = {
        "title": title,
        "shot_count": len(shots),
        "total_duration_s": sum(s["duration"] for s in shots),
        "anchors": sorted({a for s in shots for a in s["anchors"]}),
        "files": {
            "html": "index.html",
            "text": "all_prompts.txt",
            "h3_batch": "h3_shots.json",
            "omni_batch": "omni_jobs.json",
        },
        "shots": [
            {
                "id": s["id"],
                "duration": s["duration"],
                "aspect_ratio": s["aspect_ratio"],
                "char_count": s["char_count"],
                "anchors": s["anchors"],
                "prompt_file": f"prompts/{s['id']}.txt",
            }
            for s in shots
        ],
    }
    (out_dir / "production_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description="将 shots.md 编译为 HTML + TXT + H3/Omni 渲染清单")
    ap.add_argument("input", help="输入的 shots.md / prompt.txt")
    ap.add_argument("--out-dir", required=True, help="交付产物输出目录")
    ap.add_argument("--title", default="Short-Drama Bundle", help="项目标题")
    ap.add_argument("--default-ref", default="refs/character_sheet.png", help="h3_shots.json 默认参考图相对路径")
    ap.add_argument("--omni-resolution", choices=["360p", "720p", "1080p", "4k"], default="360p",
                    help="omni_jobs.json 预设分辨率（默认 360p 金丝雀预览）")
    ap.add_argument("--json", action="store_true", help="输出编译摘要 JSON")
    args = ap.parse_args()

    try:
        src = pathlib.Path(args.input).read_text(encoding="utf-8", errors="replace")
        manifest = compile_bundle(
            src, pathlib.Path(args.out_dir),
            title=args.title, default_ref=args.default_ref, omni_resolution=args.omni_resolution,
        )
    except (OSError, ValueError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
    else:
        print(f"Compiled {manifest['shot_count']} shot(s) ({manifest['total_duration_s']}s) -> {args.out_dir}")
        print(f"  HTML: {args.out_dir}/index.html | H3: h3_shots.json | Omni: omni_jobs.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
