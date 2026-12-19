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
        (r'packs/series/series-microdrama-protocol\.md', '连载微短剧按需包'),
        (r'packs/series/world_state_check\.py', '五维世界状态账本与BNDT校验器'),
        (r'packs/hk-craft/craft_hk_dramaturgy\.md', '港式戏剧动力学按需包'),
        (r'packs/hk-craft/craft_hk_kinetic_editing\.md', '港式动作情绪剪辑按需包'),
        (r'packs/seedance-retrieval/seedance_search\.py', 'Seedance 检索按需包'),
        (r'references/animation-and-emotional-short\.md', '情感成长与动画短片工艺卡'),
        (r'references/post-cut-and-qa\.md', '后期精剪与对抗盲审协议'),
    ],
    'packs/hk-craft/craft_hk_dramaturgy.md': [
        (r'scene_meat', '戏肉账本字段'),
        (r'power_shift', '权力反转字段'),
        (r'Pacing Flatline', '节奏平直门禁'),
        (r'Cliffhanger Gate', '集尾高点截断门禁'),
    ],
    'packs/hk-craft/craft_hk_kinetic_editing.md': [
        (r'Action Overlap', '动作重叠剪辑'),
        (r'Dynamic ASL', '动态节奏变速'),
        (r'audio_pre_lap', 'J-Cut 声画错位'),
        (r'sound_bed', '全局声景粘合层'),
    ],
    'packs/series/series-microdrama-protocol.md': [
        (r'BNDT', '逆向叙事依赖树'),
        (r'world-state\.json', '五维世界状态账本'),
        (r'静音测试', 'Mute Test 静音视觉检验'),
        (r'早切 2 秒', 'Button 早切法则'),
        (r'50 分制', '50 分制放行闸门'),
        (r'turning_driver', '麦基驱动机制字段'),
        (r'value_tier', '四阶对抗光谱字段'),
    ],
    'references/animation-and-emotional-short.md': [
        (r'Want / Need', 'Want/Need 内生双引擎'),
        (r'痛苦测试', '情感熔炉痛苦测试'),
        (r'单一核心公理', '单一超现实假设法则'),
        (r'情绪物件三段态', '泪点锚定三段态'),
        (r'Color Script', '色彩剧本潜台词'),
    ],
    'references/narrative-blueprints.md': [
        (r'四大第一性原理叙事开关', '四大第一性原理叙事开关与类型旋钮路由表'),
        (r'False Confirmation', '顺向验证陷阱高概念反转四拍'),
        (r'Story & Subtext Gate', '纯叙事与潜台词前置门禁'),
        (r'Zero-Context Viewer Test', '零背景盲读测试'),
        (r'两善相权', '麦基真困境二元门禁'),
        (r'反思想', '主控思想与反思想前置占优'),
    ],
    'references/story-and-dialogue-craft.md': [
        (r'尺度防火墙', 'Stage 1–2 与 Stage 4 尺度防火墙'),
        (r'去修辞化强制物理翻译表', '空洞修辞物理翻译字典'),
        (r'观众认知曲线', '观众认知曲线与结局反转审计'),
        (r'台词即行动', '台词即行动 IR 落笔法'),
        (r'IF-THEN 外科手术表', '剧本平庸病 IF-THEN 外科手术表'),
        (r'prep_script_review\.py', '双盲推敲预检工具契约'),
        (r'Scene-to-Shot', 'Stage 2 到 Stage 4 多镜桥接律'),
        (r'主控思想', '麦基主控思想硬审计'),
        (r'最小保守', '最小保守行动律与鸿沟'),
        (r'否定之否定', '四阶对抗光谱否定之否定'),
        (r'解说弹药化', '解说弹药化对白法则'),
        (r'真困境', '两善/两害真困境检验'),
    ],
    'references/cinematography-and-blocking.md': [
        (r'Unified Dramatic Unit', 'AI 戏剧单元切镜律'),
        (r'Elide Transit', 'AI 运动物理剪辑省略律'),
        (r'Stillness Anchor', '克制微表演 90% 静止锚协议'),
        (r'四轨声音前置协议', 'Stage 4 四轨声景与 1–3s J/L-Cut 前置协议'),
    ],
    'references/continuity-av-protocol.md': [
        (r'Voice Rung 1', '声纹锁 Rung 1'),
        (r'consistently across ALL panels', '设定图状态编辑铁律'),
        (r'45\.4%', '正面枚举 keep 实证占比'),
        (r'未揭示态 Start Frame', '首帧零剧透与风控降级协议'),
        (r'Asset SSOT', '核心道具/环境母板锁'),
        (r'一角一音色', '多角色配音一角一音色硬绑定'),
        (r'五维低成本降维止损矩阵', '五维降维与单镜 3 次硬止损协议'),
    ],
    'references/scoring-and-sound-design.md': [
        (r'additive_ostinato', '催眠叠层压迫原型'),
        (r'intimate_negative_space', '留白与贴耳原型'),
        (r'degrading_pulse', '劣化机械脉冲原型'),
        (r'peak_offset_s', '感知峰值前移对位律'),
        (r'2\.6 kHz', '对白频段让位 EQ'),
    ],
    'references/dialects/gemini-omni.md': [
        (r'gemini-omni-1\.2-flash', 'Omni 1.2 版本对齐'),
        (r'3–15s', 'Omni 1.2 单次时长上限'),
        (r'atempo', '中文口播限幅对位闭环'),
        (r'戏剧单元多切模式', 'Omni 戏剧单元 2-3 切模式'),
        (r'no blood / no gore', 'Flow 否定词风控陷阱警示'),
    ],
    'references/dialects/minimax-h3.md': [
        (r'<d>\[Language\]', 'H3 原语言对白标签'),
        (r'lips remain completely closed', 'H3 旁白闭嘴锁'),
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

    for group in ('scripts', 'references', 'packs'):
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
    ids = [c.get('id') for c in cases]
    if len(ids) != len(set(ids)):
        errors.append('behavior-cases.json 存在重复 id')


def main() -> int:
    errors: list[str] = []
    check_entrypoints(errors)
    check_required(errors)
    check_manifest_and_version(errors)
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
