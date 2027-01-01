#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""诊断一段 Seedance prompt：缺什么、是否超字数预算、有没有自相矛盾。

四类确定性判据：
  1. 内部矛盾 —— 同一段 prompt 里互斥的指令（忽略被否定的 A 侧，如 never locked off）
  2. 平台规格与字数预算 —— 时长、画幅、以及 Seedance 平台硬上限（默认 5,000 字符）
  3. 段落覆盖 —— 兼容独立全大写段头、Markdown 标题段头与冒号行首段头
  4. 约束覆盖 —— 对照 4,154 组真实修订统计出的加固项（支持自然同义写法）

用法：
  python3 diagnose_prompt.py <prompt文件>
  cat prompt.txt | python3 diagnose_prompt.py
  python3 diagnose_prompt.py <prompt文件> --json --strict --max-chars 5000
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys

_SCRIPTS_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
import craft_lint  # noqa: E402
import model_specs  # noqa: E402

# 独立全大写段头（SCENE CONTEXT）、Markdown 段头（## Scene Context）、冒号行首（Lighting: ...）
STANDALONE_SEC_RE = re.compile(r'^([A-Z][A-Z0-9 &/\'()-]{3,44})\s*$', re.M)
FLEX_SEC_RE = re.compile(
    r'^(?:#{1,4}\s*)?'
    r'(SCENE CONTEXT|AUDIO|LIGHTING|CAMERA|OPTICS|PHYSICS|STYLE|ACTION TIMING|'
    r'ACTION|MOOD|NEGATIVE|ACTIVE REFERENCES|CHARACTER ACTING|FORBIDDEN)'
    r'(?:\s*[:：—\-]|$)',
    re.I | re.M,
)

# 静态实证出现率（7,824 条真实生产语料预计算，无需每次运行时重扫 28MB 语料）
SECTION_BASELINE = {
    'SCENE CONTEXT': (57.9, '没有场景与光的交代，模型自由发挥背景与影调'),
    'AUDIO': (51.7, '不写音频，模型会自行配乐或加旁白'),
    'LIGHTING': (47.8, '光是影调的唯一控制手段，缺了整体质感不可控'),
    'PHYSICS': (42.9, '不写物理，容易出现漂浮、拖影、违反重力'),
    'CAMERA': (41.6, '不写机位与运动，镜头语言随机'),
    'STYLE': (40.4, '没有风格锚，输出会退回通用 AI 质感'),
    'OPTICS': (40.1, '不写景别/透视，画面比例与空间感不可控'),
    'ACTION TIMING': (36.4, '多镜头/有事件时缺时序，节奏与硬切位置不可控'),
}

# 约束加固项（支持自然英文与中文同义表达，不再强迫死背单一正则短语）
CONSTRAINTS = {
    'diegetic_audio': (
        r'diegetic|no music|sfx only|no bgm|no soundtrack|无配乐|不要配乐|没有配乐|同期声',
        '同期声/禁配乐', '跨项目验证（HG 69.3% / CHB 73.6%）',
    ),
    'no_onscreen_text': (
        r'no on-?screen text|no watermark|no subtitles|no captions|clean frame|无字幕|没有字幕|无水印',
        '禁屏幕文字与水印', '跨项目验证（66.5% / 44.7%）',
    ),
    'shutter_cadence': (
        r'180[- ]degree shutter|180° shutter|shutter cadence|natural motion blur|自然运动模糊|180度快门',
        '自然快门节奏', '跨项目验证（49.4% / 26.3%）',
    ),
    'hard_cut_timecode': (
        r'hard cut|\d+(?:\.\d+)?s\s*[-–]\s*\d+(?:\.\d+)?s|\[\d+(?:\.\d+)?-\d+(?:\.\d+)?s\]|At \d{2}:\d{2}\.\d{3}|\d+(?:\.\d+)?秒切',
        '硬切时间码', '跨项目验证（20.0% / 55.1%）· 仅多镜头适用',
    ),
    'camera_relative': (
        r'from camera|screen[- ]left|screen[- ]right|frame[- ]left|frame[- ]right|画面左侧|画面右侧|以镜头为准',
        '方位以镜头为准', '跨项目验证（13.3% / 9.9%）',
    ),
    'not_3d_render': (
        r'not 3d render|no 3d render|no game[- ]engine|not cartoon|live-action|photorealistic|实拍质感|非3D',
        '非 3D 渲染声明', '单项目高频（HG 41.4%）· 写实题材适用',
    ),
    'lens_locked': (
        r'lens locked|no zoom|one lens per|fixed focal|固定焦段|不变焦',
        '段内锁定焦段', '单项目高频（CHB 39.8%）· 多镜头适用',
    ),
    'no_fisheye': (
        r'rectilinear|no fisheye|no lens distortion|无鱼眼|无畸变',
        '直线畸变校正', '单项目高频（CHB 27.1%）',
    ),
    'no_empty_first_frame': (
        r'no empty (?:first )?frame|first frame (?:is |never )?(?:occupied|empty)|首帧非空|首帧有人',
        '首帧非空', '单项目高频（CHB 18.5%）',
    ),
    'no_look_at_lens': (
        r'look(?:s|ing)? (?:in)?to (?:the )?(?:lens|camera)|no one looks into|avoid eye contact with (?:the )?camera|不看镜头|不直视镜头',
        '禁止看镜头', '单项目高频（CHB 11.6%）· 有演员时适用',
    ),
    'no_floating': (
        r'nothing floats|no floaty|no floating|grounded physics|real weight|真实重力|不漂浮',
        '物体不漂浮', '单项目高频（CHB 8.9%）',
    ),
    'hands_formed': (
        r'correct number of fingers|hands fully formed|anatomically accurate hands|natural hands|手部自然|手指完整',
        '手部解剖正确', '公认失效模式 · 有手部特写时适用',
    ),
}

# 否定短语 —— 检测「要求做 X」之前剥离，避免 "No subtitles" / "没有字幕" 误判成要求
NEGATION_RE = re.compile(
    r'\b(?:no|without|avoid|never|not|omit|exclude)\b[\s:]*[\w\'\-]+(?:\s+[\w\'\-]+){0,4}'
    r'|(?:禁止|不要|不得|不出现|不加|不含|不用|没有|无)[^，。；！？,.;!?\n]{0,40}',
    re.I,
)

# 内部矛盾：A 侧需在原文命中（且不能本身被否定前缀反义，如 never locked off），B 侧在剥掉否定后命中
CONTRADICTIONS = [
    (
        r'\bno music\b|diegetic sound only|无配乐|不要配乐',
        r'\bbgm\b|background music|add music|配乐',
        '同时要求「无配乐」与「加配乐」',
    ),
    (
        r'no slow-?motion|禁止慢动作|无慢动作',
        r'slow[- ]?motion|slow-mo|升格',
        '同时禁止与要求慢动作',
    ),
    (
        r'(?<!never\s)(?<!not\s)(?<!no\s)(?:\bstatic\b.{0,30}(?:camera|shot)|\blocked[- ]off\b|no camera move|固定机位)',
        r'\b(?:dolly|crane|pan|tilt|push[- ]in|zoom)\b'
        r'|\btrack(?:ing|s)?\b(?=[^,.;]{0,30}\b(?:shot|lens|camera|move|movement|frame'
        r'|left|right|slowly|backward|forwards?|back|along|across)\b)',
        '声明静止机位又要求运镜',
    ),
    (
        r'no on-?screen text|no subtitles|无字幕|没有字幕',
        r'\bsubtitle|caption|on-screen text|字幕',
        '同时禁止与要求字幕',
    ),
    (
        r'one continuous shot|single (?:continuous )?take|一镜到底',
        r'\bhard cut\b',
        '声明一镜到底又写了硬切',
    ),
    (
        r'no zoom|lens locked|禁止变焦',
        r'\bzoom (?:in|out)\b',
        '声明锁定焦段又要求变焦',
    ),
]


def sections_of(text: str) -> set[str]:
    secs = {m.group(1).strip() for m in STANDALONE_SEC_RE.finditer(text)}
    for m in FLEX_SEC_RE.finditer(text):
        sec = m.group(1).upper()
        if sec == 'ACTION':
            secs.add('ACTION TIMING')
        else:
            secs.add(sec)
    # 若行内明确含镜头景别/机位词但未单列 OPTICS/CAMERA 段头，宽容识别
    if re.search(r'\b(?:medium shot|wide shot|close-?up|low-?angle|eye-?level|handheld|push-?in|tracking shot)\b', text, re.I):
        secs.add('CAMERA')
    if re.search(r'\b(?:shallow depth of field|deep focus|\d+°|\d+\s?mm|wide spatial feel|portrait perspective)\b', text, re.I):
        secs.add('OPTICS')
    if re.search(r'\b(?:Location\s*[—:-]|SCENE CONTEXT)\b', text, re.I):
        secs.add('SCENE CONTEXT')
    return secs


def diagnose(text: str, max_chars: int | None = None, *, run_craft: bool = True) -> dict:
    if max_chars is None:
        max_chars = int(model_specs.MODELS["seedance"]["prompt_max_chars"] or 5000)
    secs = sections_of(text)
    low = text.lower()
    positive = NEGATION_RE.sub(' ', text)
    multi_shot = bool(re.search(r'\bhard cut\b|\bseg\s*\d|\[shot\s+[2-9]|\d+(?:\.\d+)?秒切', positive, re.I))
    has_person = bool(re.search(r'<<<|character|man|woman|girl|boy|he |she |他|她', low))

    missing_sections = []
    for name, (rate, why) in SECTION_BASELINE.items():
        if name in secs:
            continue
        if name == 'ACTION TIMING' and not multi_shot:
            continue
        missing_sections.append({'section': name, 'corpus_rate': rate, 'why': why})
    missing_sections.sort(key=lambda x: -x['corpus_rate'])

    missing_constraints = []
    for key, (pat, label, evidence) in CONSTRAINTS.items():
        if re.search(pat, text, re.I):
            continue
        if key in ('hard_cut_timecode', 'lens_locked') and not multi_shot:
            continue
        if key == 'no_look_at_lens' and not has_person:
            continue
        missing_constraints.append({'id': key, 'label': label, 'evidence': evidence})

    conflicts = []
    for a, b, desc in CONTRADICTIONS:
        if re.search(a, text, re.I) and re.search(b, positive, re.I):
            conflicts.append(desc)

    dur_m = re.search(r'duration:\s*(\d+)', low)
    spec = {
        'has_duration': bool(dur_m),
        'has_ratio': bool(re.search(r'aspect ratio|\b(?:16:9|9:16|21:9|1:1|4:3|3:4)\b', low)),
        'declared_duration': int(dur_m.group(1)) if dur_m else None,
        'max_chars': max_chars,
        'over_char_budget': len(text) > max_chars,
    }
    warnings = []
    if not spec['has_duration']:
        warnings.append('缺 Duration 声明 —— 平台按默认时长走，节奏不可控')
    if not spec['has_ratio']:
        warnings.append('缺 Aspect ratio 声明')
    d = spec['declared_duration']
    sd25_hi = int(model_specs.get_model_spec("seedance-2.5")["max_dur"])
    sd20_hi = int(model_specs.get_model_spec("seedance-2.0")["max_dur"])
    if d and d > sd25_hi:
        warnings.append(f'声明 {d}s：超过 Seedance 2.5 的 {sd25_hi}s 单次上限 —— 需走续写链或 Dreamina Long Video')
    elif d and d > sd20_hi:
        warnings.append(f'声明 {d}s：超过 Seedance 2.0 的 {sd20_hi}s 上限（Seedance 2.5 支持至 {sd25_hi}s，确认目标版本）')
    if len(text) < 300:
        warnings.append('全文不足 300 字符 —— 信息量偏薄，控制力可能不足（Seedance 推荐 800–4,500 字符）')
    if spec['over_char_budget']:
        warnings.append(f'全文 {len(text)} 字符超过平台预算上限 {max_chars} 字符 —— 需按压缩序裁剪至预算内')

    if run_craft:
        c_err, c_warn = craft_lint.lint_craft(text, profile='generic', duration=d)
        warnings.extend(c_err)
        warnings.extend(c_warn)

    return {
        'length': len(text),
        'sections_found': sorted(secs),
        'multi_shot': multi_shot,
        'missing_sections': missing_sections,
        'missing_constraints': missing_constraints,
        'contradictions': conflicts,
        'spec': spec,
        'warnings': warnings,
    }


def render(r: dict) -> str:
    out = [
        '# Prompt 诊断', '',
        f"全文 {r['length']} 字符（预算 ≤{r['spec']['max_chars']}） · 识别到 {len(r['sections_found'])} 个段落 · "
        f"{'多镜头' if r['multi_shot'] else '单镜头'}", '',
    ]
    if r['contradictions']:
        out += ['## ⛔ 内部矛盾（必须先解决）', '']
        out += [f'- {c}' for c in r['contradictions']] + ['']
    if r['warnings']:
        out += ['## ⚠ 规格与预算问题', ''] + [f'- {w}' for w in r['warnings']] + ['']
    if r['missing_sections']:
        out += [
            '## 缺失的结构段（对照 7,824 条真实生产 prompt）', '',
            '| 段落 | 真实生产出现率 | 缺了会怎样 |', '|---|---|---|',
        ]
        out += [f"| `{m['section']}` | {m['corpus_rate']:.1f}% | {m['why']} |" for m in r['missing_sections']]
        out += ['']
    if r['missing_constraints']:
        out += [
            '## 可补充的约束（按需选用，避免冗余堆砌）', '',
            '| 约束 | 证据强度 |', '|---|---|',
        ]
        out += [f"| {m['label']} | {m['evidence']} |" for m in r['missing_constraints']]
        out += ['']
    if not (r['contradictions'] or r['missing_sections'] or r['missing_constraints'] or r['warnings']):
        out += ['结构、约束与规格均无明显缺口。', '']
    return '\n'.join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description='Seedance Prompt 确定性诊断器')
    ap.add_argument('file', nargs='?', help='Prompt 文件路径；缺省读 stdin')
    ap.add_argument('--json', action='store_true', help='机器可读 JSON 输出')
    ap.add_argument('--max-chars', type=int, default=int(model_specs.MODELS['seedance']['prompt_max_chars'] or 5000), help='目标平台字符数上限（默认读取 model_specs）')
    ap.add_argument('--strict', action='store_true', help='存在内部矛盾或超字数预算时返回退出码 1')
    a = ap.parse_args()

    if a.file:
        text = open(a.file, encoding='utf-8', errors='replace').read()
    elif not sys.stdin.isatty():
        text = sys.stdin.read()
    else:
        ap.print_help()
        return 1
    if not text.strip():
        print('空输入')
        return 1

    r = diagnose(text, max_chars=a.max_chars)
    print(json.dumps(r, ensure_ascii=False, indent=1) if a.json else render(r))
    if a.strict and (r['contradictions'] or r['spec']['over_char_budget']):
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
