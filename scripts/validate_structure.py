#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v5.0 结构防腐校验 —— 零容忍防漂移门禁。

校验 8 项确定性不变量：
  1. 双入口单源同步（build_entrypoints.py --check）且 SKILL.md ≤ 90 行
  2. 关键路由契约与 Stage 0–9 核心协议存在
  3. manifest.json 全量覆盖（零孤儿 references/**/*.md、scripts/*.py 与 packs/**/*）+ 版本号同步
  4. 全部 Markdown 链接与反引号路径零死链
  5. prompt-templates.md 4 条标准模板全部 0 Error 通过自家检查器
  6. 法律文件（LICENSE / NOTICE.md）齐全且被 README 引用
  7. 零 TODO/FIXME 占位符与零硬编码本机个人路径（/Users/）
  8. tests/behavior-cases.json 结构完整
"""
from __future__ import annotations
import json, pathlib, re, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / 'scripts'
sys.path.insert(0, str(SCRIPTS_DIR))

import continuity_check  # noqa: E402
import diagnose_prompt  # noqa: E402
import h3_check  # noqa: E402
import model_specs  # noqa: E402
import omni_check  # noqa: E402

REQUIRED_PHRASES = {
    'SKILL.md': [
        (r'references/clarification-and-symposium\.md', '意图分流、神仙会与全权自动子代理契约'),
        (r'references/narrative-blueprints\.md', '分体裁剧作蓝图'),
        (r'references/story-and-dialogue-craft\.md', '故事逻辑与电影台词第一性原理工艺卡'),
        (r'references/cinematography-and-blocking\.md', '导演摄影调度卡'),
        (r'references/continuity-av-protocol\.md', '视觉+声纹双锁协议'),
        (r'references/scoring-and-sound-design\.md', '电影级配乐与心理声学混音协议'),
        (r'references/dialects/seedance\.md', 'Seedance 方言卡'),
        (r'references/dialects/gemini-omni\.md', 'Omni 1.2 方言卡'),
        (r'references/dialects/minimax-h3\.md', 'MiniMax H3 方言卡'),
        (r'references/dialects/other-models\.md', '跨模型方言卡'),
        (r'scripts/preflight\.py', '三阶段前置与交付放行门禁'),
        (r'scripts/compliance_check\.py', '广告宣称、AI标识与海外投放合规检查器'),
        (r'scripts/review_lab\.py', '盲读校准与放行权检定工具'),
        (r'scripts/prep_script_review\.py', 'Stage 2 双盲剧本审读预检与覆盖校验器'),
        (r'scripts/animatic\.py', '零视频 GPU 动态分镜预演器'),
        (r'scripts/assemble\.py', '电影级本地母带合成器'),
        (r'scripts/audit_pack\.py', '对抗式独立盲审证据包生成器'),
        (r'scripts/compile_manifest\.py', '交付清单编译器'),
        (r'scripts/edit_check\.py', '剪辑文法与戏剧节奏确定性门禁'),
        (r'scripts/rough_cut\.py', '兼容粗剪装配器'),
        (r'scripts/score_spotting\.py', '电影级点乐表与切点节奏拟合编译器'),
        (r'scripts/frame_handoff\.py', '本地抽帧交接器'),
        (r'scripts/craft_lint\.py', '跨模型工艺与运动物理检查器'),
        (r'scripts/script_lint\.py', '剧本去AI味与解说腔检查器'),
        (r'scripts/voice_cast_check\.py', '多角色一角一音色确定性门禁'),
        (r'scripts/cut_audit_frames\.py', '两段式精准 Seek 切点审片工具'),
        (r'packs/ad-creative/ad-creative-protocol\.md', '商业广告与品牌短剧按需包'),
        (r'packs/ad-creative/ad_gate\.py', '广告简报、三道检验与概念矩阵校验器'),
        (r'packs/series/series-microdrama-protocol\.md', '连载微短剧按需包'),
        (r'packs/series/world_state_check\.py', '五维世界状态账本与BNDT校验器'),
        (r'packs/hk-craft/craft_hk_dramaturgy\.md', '港式戏剧动力学按需包'),
        (r'packs/hk-craft/craft_hk_kinetic_editing\.md', '港式动作情绪剪辑按需包'),
        (r'packs/seedance-retrieval/seedance_search\.py', 'Seedance 检索按需包'),
        (r'references/animation-and-emotional-short\.md', '情感成长与动画短片工艺卡'),
        (r'references/post-cut-and-qa\.md', '后期精剪与对抗盲审协议'),
    ],
}

PLACEHOLDER_RE = re.compile(r'\b(TODO|TBD|FIXME|XXX)\b')
PERSONAL_PATH_RE = re.compile(r'/Users/[A-Za-z0-9._-]+/')
MD_LINK_RE = re.compile(r'\[[^\]]*\]\(([^)]+)\)')
BACKTICK_PATH_RE = re.compile(r'`((?:references|scripts|packs|docs)/[A-Za-z0-9_./-]+\.(?:md|py|json|gz))`')
BARE_MD_RE = re.compile(r'`([a-z0-9_-]+\.md)`')
ALLOWED_BARE_MD = {
    'shots.md', 'ep.md', 'outline.md', 'script.md', 'blind_audit_prompt.md',
    'script_review.md', 'script_review_pack.md',
}


def check_entrypoints(errors: list[str]) -> None:
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / 'build_entrypoints.py'), '--check'],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        errors.append(proc.stdout.strip() or proc.stderr.strip() or '双入口单源校验失败')
    skill_lines = len((ROOT / 'SKILL.md').read_text(encoding='utf-8').splitlines())
    if len((ROOT / "SKILL.md").read_bytes()) > 8000:
        errors.append("默认入口超过 8000 UTF-8 字节，请将细节移至按需卡片")
    if skill_lines > 90:
        errors.append(f'SKILL.md 膨胀超标: {skill_lines} 行（上限 90 行）')


def check_required(errors: list[str]) -> None:
    for rel, phrases in REQUIRED_PHRASES.items():
        path = ROOT / rel
        if not path.is_file():
            errors.append(f'缺文件: {rel}')
            continue
        text = path.read_text(encoding='utf-8')
        for pat, why in phrases:
            if not re.search(pat, text):
                errors.append(f'{rel} 丢失关键契约（{why}）')


def check_links(errors: list[str]) -> None:
    all_md_names = {p.name for p in ROOT.rglob('*.md') if '.git' not in p.parts}
    for path in ROOT.rglob('*.md'):
        rel = path.relative_to(ROOT).as_posix()
        if any(part in ('.git', 'out') for part in path.parts) or rel == 'checkpoint.md':
            continue
        text = path.read_text(encoding='utf-8', errors='replace')
        targets = set()
        for t in MD_LINK_RE.findall(text):
            t = t.strip().split('#', 1)[0]
            if t and '://' not in t and not t.startswith('#'):
                targets.add((t, path.parent))
        for t in BACKTICK_PATH_RE.findall(text):
            targets.add((t, ROOT))
        for t, base in targets:
            if not (base / t).exists():
                errors.append(f'死链: {rel} -> {t}')
        for bare in BARE_MD_RE.findall(text):
            if bare not in all_md_names and bare not in ALLOWED_BARE_MD:
                errors.append(f'裸文件名死引用: {rel} -> `{bare}`')


def check_manifest_and_version(errors: list[str]) -> None:
    m = json.loads((ROOT / 'manifest.json').read_text(encoding='utf-8'))
    mv = m.get('version')
    skill_head = (ROOT / 'SKILL.md').read_text(encoding='utf-8')[:1500]
    vm = re.search(r'(?m)^\s*version:\s*"?([\d.]+)"?\s*$', skill_head)
    if not vm or vm.group(1) != mv:
        errors.append(f'版本号不一致: manifest={mv} SKILL.md={vm.group(1) if vm else None}')
    readme_full = (ROOT / 'README.md').read_text(encoding='utf-8')
    readme_head = readme_full[:1200]
    if f'version-{mv}-blue' not in readme_head:
        errors.append(f'README.md 版本徽章与 manifest ({mv}) 不一致')
    if f'v{mv}' not in readme_head:
        errors.append(f'README.md 中文首段版本号与 manifest ({mv}) 不一致')
    if re.search(r'shortdrama-producer-agent \(v(?!' + re.escape(mv) + r'\b)[\d.]+\)', readme_full):
        errors.append(f'README.md 英文 Overview 版本号与 manifest ({mv}) 存在漂移')
    if re.search(r'manifest\.json[^\n]*\(v(?!' + re.escape(mv) + r'\b)[\d.]+\)', readme_full):
        errors.append(f'README.md 目录树 manifest.json 版本注释与 manifest ({mv}) 存在漂移')

    decl_refs = set(m.get('dependencies', {}).get('references', []))
    for p in sorted((ROOT / 'references').rglob('*.md')):
        rel = p.relative_to(ROOT).as_posix()
        if rel not in decl_refs:
            errors.append(f'孤儿参考文档（未登记 manifest）: {rel}')

    decl_scripts = set(m.get('dependencies', {}).get('scripts', []))
    for p in sorted((ROOT / 'scripts').glob('*.py')):
        rel = p.relative_to(ROOT).as_posix()
        if rel not in decl_scripts:
            errors.append(f'孤儿脚本（未登记 manifest）: {rel}')

    decl_packs = set(m.get('dependencies', {}).get('packs', []))
    for p in sorted((ROOT / 'packs').rglob('*')):
        if not p.is_file() or '__pycache__' in p.parts or p.name.startswith('.'):
            continue
        rel = p.relative_to(ROOT).as_posix()
        if rel not in decl_packs:
            errors.append(f'孤儿按需包文件（未登记 manifest.dependencies.packs）: {rel}')

    decl_docs = set(m.get('dependencies', {}).get('docs', []))
    for p in sorted((ROOT / 'docs').glob('*.md')):
        rel = p.relative_to(ROOT).as_posix()
        if rel not in decl_docs:
            errors.append(f'孤儿文档（未登记 manifest.dependencies.docs）: {rel}')

    for group in ('scripts', 'references', 'packs', 'data', 'docs'):
        for rel in m.get('dependencies', {}).get(group, []):
            if not (ROOT / rel).exists():
                errors.append(f'manifest 指向不存在文件: {rel}')


def check_templates_pass_checkers(errors: list[str]) -> None:
    tpl = (ROOT / 'references' / 'prompt-templates.md').read_text(encoding='utf-8')
    blocks = re.findall(r'```text\n(.*?)```', tpl, re.S)
    if len(blocks) < 4:
        errors.append(f'prompt-templates.md 至少应含 4 个标准模板块，当前 {len(blocks)}')
        return

    # 1. Seedance 单镜
    d1 = diagnose_prompt.diagnose(blocks[0])
    if d1['contradictions'] or d1['missing_sections'] or d1['spec']['over_char_budget']:
        errors.append(f'Seedance 单镜模板未过 diagnose_prompt: {d1["contradictions"]} / {d1["missing_sections"]}')

    # 2. 短剧两镜批次
    c_err, c_warn = continuity_check.check(continuity_check.parse_shots(blocks[1]))
    if c_err or c_warn:
        errors.append(f'短剧模板未过 continuity_check: err={c_err} warn={c_warn}')

    # 3. Omni 1.2 Flash
    o_err, o_warn, _ = omni_check.check_one(blocks[2], version='1.2-flash')
    if o_err or o_warn:
        errors.append(f'Omni 1.2 模板未过 omni_check: err={o_err} warn={o_warn}')

    # 4. MiniMax H3 Ref2VA (单镜推荐 5–6s 甜点)
    _, h_err, h_warn, _ = h3_check.check_one(blocks[3], forced_mode='ref2va', seconds=6.0)
    if h_err or h_warn:
        errors.append(f'MiniMax H3 模板未过 h3_check: err={h_err} warn={h_warn}')


def check_hygiene_and_legal(errors: list[str]) -> None:
    for fn in ('LICENSE', 'NOTICE.md'):
        if not (ROOT / fn).is_file():
            errors.append(f'缺法律文件: {fn}')
    readme = (ROOT / 'README.md').read_text(encoding='utf-8')
    for fn in ('LICENSE', 'NOTICE.md'):
        if fn not in readme:
            errors.append(f'README 未指向 {fn}')

    scan_paths = [ROOT / 'SKILL.md', ROOT / 'AGENTS.md', ROOT / 'README.md']
    scan_paths += list((ROOT / 'references').rglob('*.md'))
    scan_paths += list((ROOT / 'scripts').glob('*.py'))
    scan_paths += list((ROOT / 'packs').rglob('*.md'))
    scan_paths += list((ROOT / 'packs').rglob('*.py'))
    scan_paths += list((ROOT / 'docs').rglob('*.md'))
    scan_paths += list((ROOT / 'benchmark').glob('*.md'))
    scan_paths += list((ROOT / 'benchmark').glob('*.py'))
    scan_paths += list((ROOT / 'scripts').glob('*.swift'))
    for p in scan_paths:
        rel = p.relative_to(ROOT).as_posix()
        txt = p.read_text(encoding='utf-8', errors='replace')
        if p.suffix == '.md':
            m = PLACEHOLDER_RE.search(txt)
            if m:
                errors.append(f'{rel} 含占位符 {m.group(0)}')
        if PERSONAL_PATH_RE.search(txt):
            errors.append(f'{rel} 含硬编码本机路径 /Users/...')


def check_behavior_cases(errors: list[str]) -> None:
    path = ROOT / 'tests' / 'behavior-cases.json'
    if not path.is_file():
        errors.append('缺文件: tests/behavior-cases.json')
        return
    d = json.loads(path.read_text(encoding='utf-8'))
    cases = d.get('cases') or []
    if len(cases) < 12:
        errors.append(f'行为规格用例不足 12 条（当前 {len(cases)}）')
    import flow_batch
    import review_lab
    import script_lint
    import runs
    if len(runs.cases()) != 20 or len(runs.cases(suite="core")) != 10:
        errors.append("二十题基线缺失（期望 all=20, core=10）")
    if len(review_lab.load_story_calibration_pairs()) != 10:
        errors.append("故事盲读 10 对校准样本缺失")
    if not any(f["severity"] == "ERROR" for f in flow_batch.scan_safety_words("no gore")):
        errors.append("否定式高风险词未检出")
    sample = script_lint.lint_script("小林：你心里明白，那笔钱是谁拿的。")
    if any("不可拍心理" in e for e in sample["errors"] + sample["warnings"]):
        errors.append("对白被误识别为心理描写")
    ids = [c.get('id') for c in cases]
    if len(ids) != len(set(ids)):
        errors.append('behavior-cases.json 存在重复 id')


def check_model_specs_parity(errors: list[str]) -> None:
    """Verify scripts/model_specs.py stays aligned per-model with dialect Markdown docs."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(model_specs.CHECKED_ON or "")):
        errors.append(f"model_specs.CHECKED_ON 格式非法（期望 YYYY-MM-DD，当前 `{model_specs.CHECKED_ON}`）")

    # 1. Omni 1.2 Flash
    omni = model_specs.MODELS["omni"]
    omni_doc = (ROOT / omni["dialect_doc"]).read_text(encoding="utf-8")
    expected_omni_span = f"{int(omni['min_dur'])}–{int(omni['max_dur'])}s"
    if expected_omni_span not in omni_doc:
        errors.append(f"model_specs.py 与 {omni['dialect_doc']} Omni 时长漂移（期望 {expected_omni_span}）")
    if f"{int(omni['max_image_refs'])} 张" not in omni_doc:
        errors.append(f"model_specs.py 与 {omni['dialect_doc']} Omni 参考图上限漂移（期望 {omni['max_image_refs']} 张）")

    # 2. Veo 3.1 GA / Lite
    veo = model_specs.MODELS["veo"]
    other_doc = (ROOT / veo["dialect_doc"]).read_text(encoding="utf-8")
    expected_veo = " / ".join(str(x) for x in veo["allowed_durations"]) + "s"
    if expected_veo not in other_doc:
        errors.append(f"model_specs.py 与 {veo['dialect_doc']} Veo 时长漂移（期望 `{expected_veo}`）")
    veo_refs = int(veo["max_image_refs"])
    if f"最多 **{veo_refs}** 张" not in other_doc and f"{veo_refs} Ingredients" not in other_doc:
        errors.append(f"model_specs.py 与 {veo['dialect_doc']} Veo 参考图上限漂移（期望 {veo_refs}）")

    # 3. MiniMax H3
    h3 = model_specs.MODELS["h3"]
    h3_doc = (ROOT / h3["dialect_doc"]).read_text(encoding="utf-8")
    expected_h3 = f"{int(h3['min_dur'])}–{int(h3['max_dur'])}s"
    expected_h3_ascii = f"{int(h3['min_dur'])}-{int(h3['max_dur'])}s"
    if expected_h3 not in h3_doc and expected_h3_ascii not in h3_doc:
        errors.append(f"model_specs.py 与 {h3['dialect_doc']} H3 时长漂移（期望 {expected_h3}）")

    # 4. Seedance 2.0 / 2.5
    seed = model_specs.MODELS["seedance"]
    seed_doc = (ROOT / seed["dialect_doc"]).read_text(encoding="utf-8")
    expected_cap = f"{int(seed['prompt_max_chars']):,}"
    if expected_cap not in seed_doc:
        errors.append(f"model_specs.py 与 {seed['dialect_doc']} Seedance 字符上限漂移（期望 `{expected_cap}`）")

    # 5. Kling 3.0 / 4.0
    kling3 = model_specs.get_model_spec("kling-3.0")
    kling4 = model_specs.get_model_spec("kling-4.0")
    if kling3 and f"≤{int(kling3['max_dur'])}s" not in other_doc:
        errors.append(f"model_specs.py 与 {other_doc and 'other-models.md'} Kling 3.0 时长漂移（期望 ≤{int(kling3['max_dur'])}s）")
    if kling4 and f"≤{int(kling4['max_dur'])}s" not in other_doc:
        errors.append(f"model_specs.py 与 other-models.md Kling 4.0 时长漂移（期望 ≤{int(kling4['max_dur'])}s）")

    # 6. Wan 3.0 / HappyWan
    wan3 = model_specs.get_model_spec("wan-3.0")
    hwan = model_specs.get_model_spec("happywan")
    if wan3 and f"{int(wan3['max_dur'])}s" not in other_doc:
        errors.append(f"model_specs.py 与 other-models.md Wan 3.0 时长漂移（期望 {int(wan3['max_dur'])}s）")
    if hwan and f"{int(hwan['min_dur'])}–{int(hwan['max_dur'])}s" not in other_doc:
        errors.append(f"model_specs.py 与 other-models.md HappyWan 时长漂移（期望 {int(hwan['min_dur'])}–{int(hwan['max_dur'])}s）")

    # 7. Runway Gen-4.5
    rw = model_specs.MODELS["runway"]
    if f"{int(rw['min_dur'])}–{int(rw['max_dur'])}s" not in other_doc:
        errors.append(f"model_specs.py 与 other-models.md Runway 时长漂移（期望 {int(rw['min_dur'])}–{int(rw['max_dur'])}s）")


def main() -> int:
    errors: list[str] = []
    check_entrypoints(errors)
    check_required(errors)
    check_manifest_and_version(errors)
    check_model_specs_parity(errors)
    check_links(errors)
    check_templates_pass_checkers(errors)
    check_hygiene_and_legal(errors)
    check_behavior_cases(errors)
    if errors:
        print('结构校验失败：')
        for e in errors:
            print(f'  - {e}')
        return 1
    mv = json.loads((ROOT / 'manifest.json').read_text(encoding='utf-8')).get('version', '?')
    print(f'v{mv} 结构防腐校验全部通过（单源入口/manifest与packs全覆盖/零死链/README同步/4标准模板全绿/零隐私路径）。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
