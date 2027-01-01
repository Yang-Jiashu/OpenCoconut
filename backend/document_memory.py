"""Per-project excerpts and portable citations for source, PDF and static HTML."""
import hashlib
import io
import json
import math
import re
import secrets
import sqlite3
import zipfile
from contextlib import closing
from html import escape
from html.parser import HTMLParser

SCHEMA = 'opencoconut.evidence.v1'
ID = re.compile('[a-f0-9]{32}')
VERSION = re.compile('[a-f0-9]{64}')
MAX_ITEMS = 500


def _require(ok, message='文档出处格式无效'):
    if not ok:
        raise ValueError(message)


def _text(value, limit):
    _require(isinstance(value, str) and len(value) <= limit and not re.search(
        r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]', value))
    return value


def _index(n, start=0):
    _require(type(n) is int and start <= n <= 16_777_216)
    return n


def _point(p):
    _require(isinstance(p, dict))
    return dict(line=_index(p.get('line')), ch=_index(p.get('ch')))


def _relative(value):
    path = _text(value, 1024)
    _require(not re.search(r'[:\\\n\r\t]', path) and
             all(part and not part.startswith('.') for part in path.split('/')))
    return path


def _anchor(value):
    _require(isinstance(value, dict))
    kind = value.get('kind')
    if kind == 'source':
        path = _relative(value.get('file'))
        a, b = _point(value.get('from')), _point(value.get('to'))
        _require((a['line'], a['ch']) < (b['line'], b['ch']))
        return {'kind': kind, 'file': path, 'from': a, 'to': b}
    edition = _text(value.get('edition'), 64)
    _require(VERSION.fullmatch(edition))
    if kind == 'pdf':
        box = value.get('box')
        _require(isinstance(box, list) and len(box) == 4 and all(
            type(v) in (float, int) and 0 <= v <= 1 and math.isfinite(v) for v in box))
        _require(box[0] < box[2] and box[1] < box[3])
        return dict(kind=kind, page=_index(value.get('page'), 1), box=box[:], edition=edition)
    _require(kind == 'html')
    anchor = dict(kind=kind, index=_index(value.get('index')), edition=edition,
                  fragment=_text(value.get('fragment', ''), 160))
    if 'file' in value:
        anchor['file'] = _relative(value['file'])
        _require(anchor['file'].lower().endswith('.html'))
    return anchor


def validate_record(data):
    """Validate untrusted interchange JSON. Only return the wire format fields."""
    _require(isinstance(data, dict) and data.get('schema') == SCHEMA)
    doc = _text(data.get('document_id'), 48)
    key = _text(data.get('id'), 32)
    _require(re.fullmatch('opencoconut:[a-f0-9]{32}', doc) and ID.fullmatch(key))
    ref = 'oc:' + doc.split(':')[1] + ':' + key
    _require(ref == data.get('ref'))
    quote, note = _text(data.get('quote'), 2000), _text(data.get('note', ''), 400)
    anchors = data.get('anchors')
    _require(isinstance(anchors, list) and 0 < len(anchors) <= 3)
    clean = [_anchor(a) for a in anchors]
    kinds = {a['kind'] for a in clean}
    _require(len(clean) == len(kinds))
    _require(quote.strip() or (kinds == {'pdf'} and note.strip()), '请为这个 PDF 区域写一句备注')
    return dict(schema=SCHEMA, document_id=doc, id=key, ref=ref, quote=quote, note=note, anchors=clean)


def _normalized(text):
    return ' '.join(text.split())


class _Blocks(HTMLParser):
    """Extract literal prose without running scripts or fetching embedded resources."""
    blocks = set(('h1 h2 h3 h4 h5 h6 p li pre blockquote figcaption td th dt dd '
                  'main article section aside figure div body header footer').split())
    ignore = set('style script template head noscript iframe object svg canvas'.split())
    void = set('area base br col embed hr img input link meta param source track wbr'.split())

    def __init__(self):
        super().__init__()
        self.stack, self.parts, self.rows = [], [], []
        self.hidden = 0
        self.fragment = ''

    def flush(self):
        text = _normalized(''.join(self.parts))
        self.parts.clear()
        if text:
            _require(len(self.rows) < 3000, 'HTML 段落过多，请按章节导入')
            self.rows.append(dict(index=len(self.rows), fragment=self.fragment,
                                  text=text[:2000], truncated=len(text) > 2000))

    def handle_starttag(self, tag, attrs):
        if tag in self.void:
            if tag == 'br' and not self.hidden:
                self.parts.append(' ')
            return
        if tag == 'body':
            self.handle_endtag('head')
        if tag in self.blocks and not self.hidden:
            # HTML permits omitted end tags in paragraphs, lists and tables.
            for name, _, _ in reversed(self.stack):
                if name in self.blocks or name in ('ul', 'ol', 'tr', 'dl'):
                    if name == 'p' or name == tag and tag in ('li', 'td', 'th', 'dd', 'dt'):
                        self.handle_endtag(name)
                    break
        _require(len(self.stack) < 256, 'HTML 嵌套过深')
        values = dict(attrs)
        skip = tag in self.ignore or 'hidden' in values or (values.get('aria-hidden') or '').strip().lower() == 'true'
        self.stack.append((tag, skip, self.fragment))
        self.hidden += skip
        if not self.hidden and tag in self.blocks:
            self.flush()
            self.fragment = (values.get('id') or self.fragment)[:160]

    def handle_endtag(self, tag):
        if not any(row[0] == tag for row in self.stack):
            return
        while self.stack:
            name, skip, fragment = self.stack.pop()
            if not self.hidden and name in self.blocks:
                self.flush()
            self.hidden -= skip
            self.fragment = fragment
            if name == tag:
                break

    def handle_data(self, text):
        if self.stack and not self.hidden and any(row[0] in self.blocks for row in self.stack):
            self.parts.append(text)


def html_blocks(text):
    _require(isinstance(text, str) and len(text) <= 2_000_000, '请选择 2 MB 以内的 UTF-8 HTML')
    raw = text.encode('utf-8')
    _require(len(raw) <= 2_000_000, '请选择 2 MB 以内的 UTF-8 HTML')
    parser = _Blocks()
    parser.feed(text)
    parser.close()
    parser.flush()
    _require(parser.rows, '没有可摘录的静态 HTML 段落、标题或表格单元格')
    return dict(edition=hashlib.sha256(raw).hexdigest(), rows=parser.rows)


def _read(db, doc, key):
    _require(isinstance(key, str) and ID.fullmatch(key))
    row = db.execute('SELECT body FROM evidence WHERE id=?', (key,)).fetchone()
    _require(row, '找不到这条文档摘录，可能已被删除')
    record = validate_record(json.loads(row[0]))
    _require(record['document_id'] == doc and record['id'] == key)
    return record


def _store(db, doc, data):
    link = data.get('link')
    key = secrets.token_hex(16) if link is None else link
    _require(isinstance(key, str) and ID.fullmatch(key))
    ref = 'oc:' + doc.split(':')[1] + ':' + key
    record = validate_record(dict(data, schema=SCHEMA, document_id=doc, id=key, ref=ref))
    if link:
        old = _read(db, doc, key)
        _require(record['quote'].strip() and _normalized(record['quote']) == _normalized(old['quote']),
                 '两段引文不同，请单独保存')
        _require(record['note'] == old['note'], '关联只添加出处。请保留原备注，或另存一条。')
        kinds = {a['kind']: a for a in old['anchors']}
        for anchor in record['anchors']:
            prior = kinds.get(anchor['kind'])
            _require(not prior or prior == anchor, '已有同类出处，不能覆盖，请另存一条')
            kinds[anchor['kind']] = anchor
        # Keep the saved quote and all existing references stable when linking a new origin.
        if any(a['kind'] == 'source' for a in record['anchors']):
            _require(record['quote'] == old['quote'], '源码空白与引文不同，请单独保存')
        record['quote'] = old['quote']
        record['anchors'] = list(kinds.values())
        db.execute('UPDATE evidence SET body=? WHERE id=?', (json.dumps(record, ensure_ascii=False), key))
    else:
        _require(db.execute('SELECT COUNT(*) FROM evidence').fetchone()[0] < MAX_ITEMS,
                 '本项目已保存 500 条，请先导出并整理旧记录')
        db.execute('INSERT INTO evidence VALUES (?, ?)', (key, json.dumps(record, ensure_ascii=False)))
    return record


def _archive(record):
    """A single, portable citation in two representations. No live document URLs."""
    labels = []
    for a in record['anchors']:
        if a['kind'] == 'source':
            labels.append('{} · 第 {} 行'.format(a['file'], a['from']['line'] + 1))
        elif a['kind'] == 'pdf':
            labels.append('PDF · 第 {} 页'.format(a['page']))
        else:
            labels.append('HTML · ' + ('#' + a['fragment'] if a['fragment'] else '第 {} 段'.format(a['index'] + 1)))
    head = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>OpenCoconut · 文档摘录</title>
<style>body{margin:9vh auto;padding:0 6vw;max-width:44em;font:16px/1.75 system-ui;color:#203643;overflow-wrap:anywhere}
h1{font-size:18px;color:#08765d}blockquote{margin:2em 0;padding:1em 1.3em;border-left:4px solid #08765d;
background:#eef8f4;font-size:1.15em;white-space:pre-wrap}p{white-space:pre-wrap}small{color:#567}</style>
"""
    page = head + """<article id="{}"><h1>OpenCoconut · 文档摘录</h1><small>{}</small>
<blockquote>{}</blockquote><p>{}</p><hr><small>在 OpenCoconut 主页粘贴这条引用并回车</small><br>
<code>{}</code></article></html>""".format(record['id'], escape('　/　'.join(labels)),
                                          escape(record['quote']), escape(record['note']), record['ref'])
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('evidence.json', json.dumps(record, ensure_ascii=False, indent=2))
        archive.writestr('index.html', page.encode('utf-8'))
    return stream.getvalue()


def _hints(items):
    """Only approved lookup arguments may persist, never answers or excerpts."""
    error = '检索线索格式无效'
    _require(isinstance(items, list) and len(items) <= 6, error)
    clean = []
    for item in items:
        _require(isinstance(item, dict) and set(item) == {'kind', 'query'}, error)
        kind = item['kind']
        _require(kind in ('section', 'search', 'overview', 'references'), error)
        query = _text(item['query'], 120)
        # The browser enforces a 120 UTF-16 code unit limit.
        _require(len(query.encode('utf-16-le')) <= 240 and not re.search(
            r'[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]', query), error)
        _require(query.strip() or kind in ('overview', 'references'), error)
        clean.append(dict(kind=kind, query=query.strip()))
    return clean


def action(state, main, data):
    key, command = data['id'], data.get('command')
    _require(isinstance(key, str) and ID.fullmatch(key))
    agent = command in ('agentSave', 'agentLoad', 'agentClear')
    _require(agent or command in ('html', 'list', 'save', 'export', 'delete'), '不支持的摘录操作')
    if agent:
        allowed = {'op', 'id', 'file', 'author', 'command'}
        if command == 'agentSave':
            allowed.add('hints')
        _require(set(data) <= allowed, '检索线索格式无效')
        hints = _hints(data.get('hints')) if command == 'agentSave' else []
    if command == 'html':
        return html_blocks(data.get('html'))
    doc = 'opencoconut:' + key
    folder = state / 'document-memory'
    path = folder / (key + '.sqlite')
    if not path.exists() and command in ('list', 'agentLoad', 'agentClear'):
        return []
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(path, timeout=3)) as db, db:
        if agent:
            db.execute('CREATE TABLE IF NOT EXISTS agent_hints ('
                       'slot INTEGER PRIMARY KEY CHECK(slot BETWEEN 0 AND 5), '
                       'kind TEXT NOT NULL, query TEXT NOT NULL)')
            if command == 'agentLoad':
                return _hints([dict(kind=k, query=q) for k, q in db.execute(
                    'SELECT kind, query FROM agent_hints ORDER BY slot')])
            db.execute('DELETE FROM agent_hints')
            db.executemany('INSERT INTO agent_hints (slot, kind, query) VALUES (?, ?, ?)',
                           [(i, h['kind'], h['query']) for i, h in enumerate(hints)])
            return hints
        db.execute('CREATE TABLE IF NOT EXISTS evidence (id TEXT PRIMARY KEY, body TEXT NOT NULL)')
        if command == 'list':
            records = []
            for key, body in db.execute('SELECT id, body FROM evidence ORDER BY rowid DESC'):
                record = validate_record(json.loads(body))
                _require(record['document_id'] == doc and record['id'] == key)
                records.append(record)
            return records
        if command in ('save', 'delete'):
            db.execute('BEGIN IMMEDIATE')
        if command == 'save':
            return _store(db, doc, data)
        record = _read(db, doc, data.get('key'))
        if command == 'export':
            return _archive(record)
        if command == 'delete':
            db.execute('DELETE FROM evidence WHERE id=?', (record['id'],))
            return True
