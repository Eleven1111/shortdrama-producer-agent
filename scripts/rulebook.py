"""Report scoped rule hits without logging screenplay text or changing hard checks."""
import datetime
import json
import re
from pathlib import Path

# id, default level, scope, evidence, diagnostic pattern
RULES = (
    ("REF01", "block", "assets", "file check", r"资产 SSOT 缺失|引用文件不存在"),
    ("TIME01", "block", "timeline", "source or backend bounds", r"剪辑越界|时长超|时长.*范围|duration.*(?:exceed|invalid)"),
    ("BAR01", "block", "delivery", "decoded chart samples", r"标准测试彩条"),
    ("HASH01", "block", "delivery", "file digest", r"SHA256 不一致|摘要不一致"),
    ("SIGN01", "block", "delivery", "trusted public key", r"签名|公钥"),
    ("AXIS01", "warning", "blocking", "eyeline heuristic", r"^镜 [0-9]+ → [0-9]+: (180° 轴线|运动方向突反)"),
    ("ASL01", "advice", "editing", "duration heuristic", r"^ASL (等长|节奏)"),
    ("PUSH01", "advice", "camera", "historical heuristic", r"^(全片)?推镜占比|^镜 [0-9]+ → [0-9]+: 连续 2 镜同向推镜"),
    ("VOICE01", "advice", "voice", "listen for timbre changes", r"^角色 [^`]*`[^`]+` 跨镜跳切多个情绪"),
    ("TEXT01", "advice", "script", "screenplay heuristic", r"^(动作描写命中不可拍心理|命中 AI-ism 负向排比|动作行可改|结尾命中鸡汤式|重复对白)"),
    ("SCALE01", "warning", "editing", "shot sequence heuristic", r"^镜 [0-9]+.*: 连续.*景别"),
)


def apply(result, *, advisory=False, muted=(), log=None):
    """Apply only to diagnostic families in this register. Never mute factual gates."""
    muted = set(muted)
    if muted - {k for k, level, *_ in RULES if level != "block"}:
        raise ValueError("only registered craft rules can be muted")
    hits = {}
    output = {"errors": [], "warnings": [], "advice": []}
    for field in ("errors", "warnings"):
        for message in result[field]:
            target = field
            for key, level, _, _, pattern in RULES:
                if not re.search(pattern, message):
                    continue
                hits[key] = hits.get(key,0) + 1
                if key in muted:
                    target = None
                elif advisory and level != "block":
                    target = "advice" if level == "advice" else "warnings"
                break
            if target:
                output[target].append(message)
    result.update(output, rule_hits=hits, muted=sorted(muted))
    if log:
        event = dict(at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                     stage=result["stage"], hits=hits, muted=sorted(muted), advisory=advisory)
        with Path(log).open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event)+"\n")
    return result


def registry(log):
    last = {}
    if log and Path(log).is_file():
        for line in Path(log).read_text().splitlines():
            event = json.loads(line)
            for key in event["hits"]:
                if key not in event["muted"]:
                    last[key] = event["at"]
    return [dict(id=k,level=l,scope=s,evidence=e,last_hit=last.get(k)) for k,l,s,e,_ in RULES]


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log")
    print(json.dumps(registry(parser.parse_args().log),indent=2))
