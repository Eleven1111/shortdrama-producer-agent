#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
seedance_search.py — 零依赖 SQLite FTS5 BM25 检索器（纯 Python stdlib）。
随 skill 分发，首次查询将 seedance_corpus.jsonl.gz（7,824 docs）编译为本地
SQLite FTS5 缓存（.corpus_fts.sqlite，含 zlib 压缩正文 + FTS5 倒排索引），
后续查询无需解压 gzip、冷启动 <15ms、内存占用 <5MB。

用法：
  python3 seedance_search.py "场景描述一句话" [topk]
  python3 seedance_search.py "rainy street neon" 3 --full
"""
from __future__ import annotations
import gzip, json, os, re, sqlite3, sys, zlib
from collections import Counter

_HERE = os.path.dirname(os.path.abspath(__file__))
CORPUS = os.path.join(_HERE, 'seedance_corpus.jsonl.gz')
REGISTRY = os.path.join(_HERE, '..', '..', 'references', 'reference_registry.json')
FTS_CACHE = os.path.join(_HERE, '.corpus_fts.sqlite')
INDEX_VERSION = 7
MAX_CLEAN = 6000
TOKEN_RE = re.compile(r"[A-Za-z0-9_\-']+")
CJK_SEQ_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]{2,}")

# 常见中文场景与短剧题材词 → 英文检索扩展（零依赖，兼容中英双语检索）
ZH_HINTS = {
    '雨夜': 'rain night wet asphalt', '雨': 'rain wet', '便利店': 'convenience store neon',
    '办公室': 'office desk fluorescent', '会议室': 'meeting room office table',
    '酒桌': 'restaurant banquet table dinner', '饭局': 'restaurant dinner table',
    '街道': 'street alley asphalt', '巷': 'alley street narrow', '追逐': 'chase running street',
    '枪战': 'gunfight rifle shootout', '打斗': 'fight combat punch', '咖啡': 'cafe coffee shop',
    '汽车': 'car driving vehicle', '警车': 'police car siren', '地铁': 'subway train station',
    '医院': 'hospital corridor fluorescent', '厨房': 'kitchen cooking', '学校': 'school classroom',
    '天台': 'rooftop city skyline', '海边': 'beach ocean shore', '雪': 'snow winter cold',
    '夜晚': 'night dark streetlight', '黄昏': 'dusk sunset golden hour', '清晨': 'dawn morning mist',
    '哭': 'crying tears close-up', '电话': 'phone call speaking', '跑步': 'running sprint',
    '豪门': 'luxury mansion wealth banquet vertical', '退婚': 'engagement breakup humiliation reversal',
    '打脸': 'face-slap reversal reveal vertical', '遗嘱': 'will inheritance estate thriller',
    '复仇': 'revenge twist confrontation vertical', '悬疑': 'suspense thriller mystery shadows',
    '离婚': 'divorce contract confrontation', '总裁': 'ceo boardroom suit confrontation',
    '职场': 'workplace office boardroom betrayal', '古装': 'period costume wuxia palace',
    '武侠': 'wuxia martial blade duel', '背叛': 'betrayal fake-ally twist',
    '对峙': 'standoff confrontation two-shot', '法庭': 'courtroom legal hearing trust',
    '晚宴': 'charity gala banquet champagne', '银发': 'elderly family dignity reversal',
    '喜剧': 'comedy deadpan match-cut',
    '茶餐厅': 'cha-chaan-teng diner booth frame-within-frame vertical',
    '卡座': 'booth table confrontation over-the-shoulder vertical',
    '电梯': 'elevator metal gate claustrophobic vertical standoff',
    '窄巷': 'narrow wet alley neon rain night vertical ambush',
    '审讯室': 'interrogation room single overhead lamp subtext standoff',
    '巴掌': 'slap impact-beat action-overlap double-take two-camera',
    '动作重叠': 'action-overlap double-take impact-beat kinetic editing',
    '声画错位': 'j-cut l-cut audio pre-lap post-lap editorial bridge',
    '港片': 'hong-kong kinetic editing spatial blocking subtext vertical',
    '广告': 'commercial ad vertical brand conversion',
    '咖啡广告': 'coffee commercial brand-memory sonic cue vertical ad',
    '护肤': 'skincare cleanser commercial proof conversion ad',
    '卖点': 'selling point proof claim demo commercial ad',
    '口播': 'talking-head presenter product demo commerce ad',
    '带货': 'live-commerce shopping link ad conversion demo',
    '洁面': 'cleanser skincare foam wash proof ad',
    '洗面奶': 'cleanser skincare foam wash proof ad',
    '转化': 'conversion cta incrementality cpa commercial ad',
    '种草': 'seeding review shopping link disclosure ad',
    '测评': 'product review test demo proof ad',
    '品牌': 'brand cue sonic logo attribution ad',
    '品牌短剧': 'branded-drama microdrama prop integration story ad',
    '落版': 'end-card packshot cta hold commercial',
    '实测': 'demonstration visual proof comparison test ad',
    '饮品': 'beverage drink organic-share twist ad',
    '家电': 'appliance electronics multi-hook concept matrix ad',
}


def tokenize(text: str) -> list[str]:
    toks = [t.lower() for t in TOKEN_RE.findall(text) if len(t) > 1]
    # Emit CJK bigrams so Chinese vertical microdrama queries match directly in FTS5 ascii/unicode tokens
    for seq in CJK_SEQ_RE.findall(text):
        for i in range(len(seq) - 1):
            toks.append(f"zh_{seq[i:i+2].encode('utf-8').hex()}")
    return toks


def expand_query(query: str) -> str:
    extra = [en for zh, en in ZH_HINTS.items() if zh in query]
    return f"{query} {' '.join(extra)}" if extra else query


class BM25:
    """SQLite FTS5 BM25 检索引擎（兼容原 BM25 接口：.N / .docs / .search）。"""

    def __init__(self, corpus_path: str = CORPUS, cache_path: str | None = None):
        self.corpus_path = corpus_path
        self.cache_path = cache_path or (
            FTS_CACHE if os.path.abspath(corpus_path) == os.path.abspath(CORPUS)
            else corpus_path + '.fts.sqlite'
        )
        self._docs_cache = None
        self._conn = self._open_or_build()
        self.N = self._conn.execute('SELECT COUNT(*) FROM docs').fetchone()[0]

    @property
    def docs(self):
        """延迟加载全量文档（仅 eval_retrieval.py 等离线评测脚本访问；日常查询零解压）。"""
        if self._docs_cache is None:
            rows = self._conn.execute(
                'SELECT doc_id, folder, gold, job_set_type, structure_json, prompt_z FROM docs ORDER BY rowid'
            ).fetchall()
            self._docs_cache = [
                {
                    'id': r[0], 'folder': r[1], 'gold': bool(r[2]), 'job_set_type': r[3],
                    'structure': json.loads(r[4]),
                    'prompt': zlib.decompress(r[5]).decode('utf-8', errors='replace'),
                }
                for r in rows
            ]
        return self._docs_cache

    def _stamp(self) -> str:
        st = os.stat(self.corpus_path)
        return json.dumps({'v': INDEX_VERSION, 'size': st.st_size, 'mtime': int(st.st_mtime)}, sort_keys=True)

    def _open_or_build(self) -> sqlite3.Connection:
        stamp = self._stamp()
        if os.path.exists(self.cache_path):
            try:
                conn = sqlite3.connect(self.cache_path)
                row = conn.execute("SELECT val FROM meta WHERE key='stamp'").fetchone()
                if row and row[0] == stamp:
                    return conn
                conn.close()
            except sqlite3.Error:
                pass
        return self._build(stamp)

    def _populate(self, conn: sqlite3.Connection, stamp: str) -> None:
        conn.executescript("""
            PRAGMA synchronous = OFF;
            PRAGMA journal_mode = OFF;
            CREATE TABLE meta (key TEXT PRIMARY KEY, val TEXT);
            CREATE TABLE docs (
                rowid INTEGER PRIMARY KEY,
                doc_id TEXT,
                folder TEXT,
                gold INTEGER,
                job_set_type TEXT,
                structure_json TEXT,
                prompt_z BLOB
            );
            CREATE VIRTUAL TABLE docs_fts USING fts5(
                tokens,
                content='',
                tokenize='ascii'
            );
        """)
        rows_docs, rows_fts = [], []
        with gzip.open(self.corpus_path, 'rt', encoding='utf-8', errors='replace') as f:
            for idx, line in enumerate(f, 1):
                if not line.strip():
                    continue
                d = json.loads(line)
                prompt = d['prompt']
                toks = ' '.join(tokenize(prompt))
                rows_docs.append((
                    idx, str(d.get('id', idx)), d.get('folder', ''),
                    1 if d.get('gold') else 0, d.get('job_set_type', ''),
                    json.dumps(d.get('structure', {}), ensure_ascii=False),
                    zlib.compress(prompt.encode('utf-8'), level=6),
                ))
                rows_fts.append((idx, toks))
                if len(rows_docs) >= 1000:
                    conn.executemany('INSERT INTO docs VALUES (?,?,?,?,?,?,?)', rows_docs)
                    conn.executemany('INSERT INTO docs_fts(rowid, tokens) VALUES (?,?)', rows_fts)
                    rows_docs.clear()
                    rows_fts.clear()
        if rows_docs:
            conn.executemany('INSERT INTO docs VALUES (?,?,?,?,?,?,?)', rows_docs)
            conn.executemany('INSERT INTO docs_fts(rowid, tokens) VALUES (?,?)', rows_fts)
        conn.execute("INSERT INTO meta VALUES ('stamp', ?)", (stamp,))
        conn.commit()

    def _cleanup_tmp(self, tmp: str) -> None:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass

    def _build(self, stamp: str) -> sqlite3.Connection:
        tmp = self.cache_path + '.tmp'
        conn: sqlite3.Connection | None = None
        try:
            self._cleanup_tmp(tmp)
            conn = sqlite3.connect(tmp)
            self._populate(conn, stamp)
            conn.close()
            conn = None
            os.replace(tmp, self.cache_path)
            return sqlite3.connect(self.cache_path)
        except (sqlite3.Error, OSError):
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            self._cleanup_tmp(tmp)
            # NFS / 只读目录 / 磁盘异常时无痛回退内存 SQLite，不留 .tmp 残骸
            mem = sqlite3.connect(':memory:')
            self._populate(mem, stamp)
            return mem

    def search(self, query: str, topk: int = 5) -> list[dict]:
        toks = tokenize(expand_query(query))
        if not toks:
            return []
        # 去重并限制查询词上限防止 FTS5 表达式超长
        uniq = list(dict.fromkeys(toks))[:24]
        fts_query = ' OR '.join(f'"{t}"' for t in uniq)
        cand_limit = max(topk * 12, 60)
        try:
            rows = self._conn.execute(
                """
                SELECT d.doc_id, d.folder, d.gold, d.job_set_type, d.structure_json, d.prompt_z,
                       -bm25(docs_fts) AS score
                FROM docs_fts
                JOIN docs d ON d.rowid = docs_fts.rowid
                WHERE docs_fts MATCH ?
                ORDER BY bm25(docs_fts)
                LIMIT ?
                """,
                (fts_query, cand_limit),
            ).fetchall()
        except sqlite3.Error:
            return []

        seen_folder: set[str] = set()
        out = []
        for doc_id, folder, gold, jtype, struct_j, pz, score in rows:
            if folder in seen_folder:
                continue
            seen_folder.add(folder)
            out.append({
                'id': doc_id,
                'folder': folder,
                'gold': bool(gold),
                'job_set_type': jtype,
                'structure': json.loads(struct_j),
                'prompt': zlib.decompress(pz).decode('utf-8', errors='replace'),
                'score': round(float(score), 2),
            })
            if len(out) >= topk:
                break
        return out


_REDACT_SECTIONS = (
    'LYRICS AND MOUTH OWNERSHIP', 'LYRICS', 'DIALOGUE', 'SPEECH', 'VOICE LINES',
    'PRONUNCIATION GUIDE', 'SUBTITLES', 'SCRIPT',
)
_SECTION_RE = re.compile(r'^([A-Z][A-Z0-9 &/\'()-]{3,44})\s*$', re.M)
_SPOKEN_RE = re.compile(r'“([^”\n]{6,160})”|"([^"\n]{6,160})"|‘([^’\n]{6,160})’')
_ANCHOR_RE = re.compile(r'<<<([^<>]{1,80})>>>')
_SYNTAX_ANCHOR_RE = re.compile(r'^(?:video|image|frame|audio)_\d+$', re.I)
_CATEGORY_LABEL = {'character': 'CHARACTER', 'prop': 'PROP', 'environment': 'ENVIRONMENT'}
_registry = None
_proper_names = None

_GENERIC_TOKENS = set('''
back front left right top side inner outer interior exterior int ext wide close full
workshop office commons corridor livingroom living room kitchen bathroom bedroom hall
lobby stair stairs street road park lot yard roof door window wall floor gate fence
night day dawn dusk morning evening insert test temp final draft copy alt new old
phone car cars van truck bike boat helicopter chopper gun guns knife bag moneybag bottle
glass table chair bed sofa desk box crate barrel poster sign light lights lamp
goon goons extras extra crowd guard guards cop cops police player players club house home
scene shot shots cut cuts take takes version final master main base ref refs
grain filmlook look element elements texture tone color colour contrast
king queen detective homeless builders dealers boss man woman boy girl kid
archi bomj mus rice lee
'''.split())


def _spoken_hits(text):
    return [next(g for g in m.groups() if g is not None) for m in _SPOKEN_RE.finditer(text)]


def _redact_spoken(block, _title=''):
    if len(_spoken_hits(block)) < 3:
        return block
    return _SPOKEN_RE.sub('“[lyrics omitted]”', block)


def _load_registry():
    global _registry
    if _registry is None:
        try:
            with open(REGISTRY, encoding='utf-8') as f:
                _registry = json.load(f).get('refs', {})
        except Exception:
            _registry = {}
    return _registry


def _load_proper_names():
    global _proper_names
    if _proper_names is not None:
        return _proper_names
    buckets = {}
    for v in _load_registry().values():
        name = v.get('name') or ''
        if not re.match(r'char', name, re.I):
            continue
        for tok in re.split(r'[_\-]', name)[1:]:
            t = tok.strip()
            if len(t) < 3 or not t[:1].isupper():
                continue
            if t.lower() in _GENERIC_TOKENS or t.upper() == 'CB':
                continue
            if not re.fullmatch(r"[A-Za-z][A-Za-z']*", t) or re.fullmatch(r'[vs]\d+\w*', t, re.I):
                continue
            buckets.setdefault(t.lower(), 'CHARACTER')
    _proper_names = buckets
    return _proper_names


def anonymize_anchors(prompt: str) -> str:
    reg = _load_registry()
    seen, counters = {}, Counter()

    def label_for(key, label):
        if key not in seen:
            counters[label] += 1
            seen[key] = '%s_%d' % (label, counters[label])
        return seen[key]

    def sub(m):
        key = m.group(1).strip()
        if _SYNTAX_ANCHOR_RE.match(key):
            return m.group(0)
        cat = (reg.get(key, {}).get('category') or '').replace('auto:', '')
        if not cat:
            k = key.lower()
            cat = ('character' if k.startswith('char') else
                   'environment' if k.startswith(('loc', 'env')) else
                   'prop' if k.startswith('prop') else '')
        return '<<<%s>>>' % label_for(key, _CATEGORY_LABEL.get(cat, 'REF'))

    text = _ANCHOR_RE.sub(sub, prompt)
    names = _load_proper_names()
    if names:
        pat = re.compile(r"\b(%s)\b" % '|'.join(sorted(map(re.escape, names), key=len, reverse=True)), re.I)
        text = pat.sub(lambda m: label_for(m.group(1).lower(), names[m.group(1).lower()]), text)
    return text


def strip_copyright(prompt: str) -> str:
    text = anonymize_anchors(prompt)
    marks = [(m.start(), m.group(1).strip()) for m in _SECTION_RE.finditer(text)]
    if marks:
        kept, bounds = [], [p for p, _ in marks] + [len(text)]
        if marks[0][0] > 0:
            kept.append(text[:marks[0][0]])
        for i, (pos, title) in enumerate(marks):
            if title in _REDACT_SECTIONS:
                continue
            kept.append(text[pos:bounds[i + 1]])
        text = '\n'.join(kept)
    text = _redact_spoken(text)
    text = re.sub(r'^(?:USE FOR|IGNORE):.*$', '', text, flags=re.M)
    return re.sub(r'\n{3,}', '\n\n', text).strip()


def main():
    args = sys.argv[1:]
    if not args:
        print(json.dumps({'error': 'usage: seedance_search.py "<query>" [topk]'}, ensure_ascii=False))
        return
    full = '--full' in args
    args = [a for a in args if a != '--full']
    bm = BM25(CORPUS)
    topk = 5
    if len(args) >= 2 and args[-1].isdigit():
        topk = int(args[-1])
        query = ' '.join(args[:-1])
    else:
        query = ' '.join(args)

    hits = bm.search(query, topk)
    result = []
    for h in hits:
        clean = strip_copyright(h['prompt'])
        st = dict(h['structure'])
        st['anchors'] = sorted(set(re.findall(r'<<<([A-Z]+_\d+)>>>', clean)))[:12]
        result.append({
            'folder': h['folder'],
            'gold': h['gold'],
            'job_set_type': h['job_set_type'],
            'structure': st,
            'prompt_clean': clean if full else clean[:MAX_CLEAN],
            'clean_len': len(clean),
            'prompt_len': len(h['prompt']),
            'truncated': (not full) and len(clean) > MAX_CLEAN,
            'score': h['score'],
        })
    print(json.dumps({'query': query, 'hits': result}, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
