"""Local document excerpts with isolated projects and synthetic quotes."""
import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from backend import document_memory as memory


PROJECT = 'a' * 32
OTHER = 'b' * 32
PDF = dict(kind='pdf', edition='c' * 64, page=12, box=[.2, .3, .6, .7])
HTML = dict(kind='html', edition='d' * 64, index=0, fragment='results')
SOURCE = {'kind': 'source', 'file': 'chapters/result.tex',
          'from': dict(line=4, ch=2), 'to': dict(line=4, ch=14)}


class DocumentMemoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.main = self.root / 'paper' / 'main.tex'
        self.main.parent.mkdir()
        self.main.write_text('Original manuscript.', encoding='utf-8')
        self.state = self.root / 'state'

    def action(self, command, project=PROJECT, **fields):
        data = dict(id=project, command=command, **fields)
        return memory.action(self.state, self.main, data)

    def save(self, *anchors, quote='First result', note='Reader note', **fields):
        return self.action('save', anchors=list(anchors), quote=quote, note=note, **fields)

    def test_project_supplies_identity_and_newest_entry_comes_first(self):
        self.assertEqual(self.action('list'), [])
        self.assertFalse(self.state.exists())
        first = self.save(SOURCE, document_id='opencoconut:'+OTHER, ref='ignored', unknown=True)
        self.assertRegex(first['id'], r'^[a-f0-9]{32}$')
        self.assertEqual(first['document_id'], 'opencoconut:'+PROJECT)
        self.assertEqual(first['ref'], 'oc:'+PROJECT+':'+first['id'])
        self.assertNotIn('unknown', first)
        second = self.save(PDF, quote='', note='Visible mark')
        self.assertEqual(self.action('list'), [second, first])
        self.assertTrue(self.action('delete', key=second['id']))
        self.assertEqual(self.action('list'), [first])
        with self.assertRaises(ValueError):
            self.action('delete', key=second['id'])
        self.assertEqual(self.main.read_text(encoding='utf-8'), 'Original manuscript.')
        self.assertEqual(list(self.main.parent.iterdir()), [self.main])

    def test_another_project_cannot_link_export_or_delete_the_entry(self):
        original = self.save(PDF)
        self.assertEqual(self.action('list', OTHER), [])
        for fields in (dict(command='save', link=original['id'], quote=original['quote'],
                            note=original['note'], anchors=[HTML]),
                       dict(command='export', key=original['id']),
                       dict(command='delete', key=original['id'])):
            with self.subTest(command=fields['command']), self.assertRaises(ValueError):
                self.action(project=OTHER, **fields)
        self.assertEqual(self.action('list', OTHER), [])
        self.assertEqual(self.action('list'), [original])
        for bad in ('../outside', OTHER+'x', None):
            with self.assertRaises(ValueError):
                self.action('list', bad)

    def test_agent_hints_are_local_ordered_replaced_and_never_exported(self):
        self.assertEqual(self.action('agentLoad'), [])
        self.assertEqual(self.action('agentClear'), [])
        self.assertFalse(self.state.exists())
        evidence = self.save(SOURCE)
        hints = [dict(kind='section', query='3.2'), dict(kind='search', query='保密检索词'),
                 dict(kind='overview', query=''), dict(kind='references', query=''),
                 dict(kind='search', query='A'*120), dict(kind='search', query='😀'*60)]
        self.assertEqual(self.action('agentSave', hints=hints, op='documentMemory',
                                     author='Tester', file='main.tex'), hints)
        self.assertEqual(self.action('agentLoad'), hints)
        self.assertEqual(self.action('agentLoad', OTHER), [])
        self.assertEqual(self.action('list'), [evidence])
        with zipfile.ZipFile(io.BytesIO(self.action('export', key=evidence['id']))) as archive:
            for name in archive.namelist():
                self.assertNotIn('保密检索词', archive.read(name).decode())
        self.assertEqual(self.action('agentSave', hints=hints[:1]), hints[:1])
        self.assertEqual(self.action('agentLoad'), hints[:1])
        self.assertEqual(self.action('agentClear'), [])
        self.assertEqual(self.action('agentLoad'), [])
        self.assertEqual(self.action('list'), [evidence])
        self.assertEqual(self.main.read_text(encoding='utf-8'), 'Original manuscript.')
        self.assertEqual(list(self.main.parent.iterdir()), [self.main])

    def test_rejected_hints_do_not_overwrite_or_expose_untrusted_state(self):
        hint = dict(kind='search', query='public')
        self.action('agentSave', hints=[hint])
        bad_queries = (' ', '', 3, None, 'a\tb', 'a\rb', 'a\nb', '\x00', '\x7f', '\u202e',
                       'x'*121, '😀'*61, '\ud800')
        for bad in (None, hint, [hint]*7, ['source'], [dict(kind='overview')], [dict(hint, kind=[])],
                    [dict(hint, kind='edit')], [dict(hint, text='excerpts')],
                    *([dict(hint, query=q)] for q in bad_queries)):
            with self.subTest(hints=bad), self.assertRaises(ValueError):
                self.action('agentSave', hints=bad)
        with self.assertRaises(ValueError):
            self.action('agentClear', hints=[hint])
        self.assertEqual(self.action('agentLoad'), [hint])
        path = self.state / 'document-memory' / (PROJECT + '.sqlite')
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        with db:
            db.execute("UPDATE agent_hints SET kind='edit'")
        with self.assertRaises(ValueError):
            self.action('agentLoad')
        self.assertEqual(self.action('agentClear'), [])

    def test_export_contains_only_the_selected_record_and_a_static_escaped_card(self):
        self.save(PDF, quote='Unselected excerpt')
        item = self.save(SOURCE, PDF, dict(HTML, fragment='<span>'),
                         quote='A <script>demo</script> & B', note='<img src="image">')
        data = self.action('export', key=item['id'], quote='Injected text')
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            self.assertCountEqual(bundle.namelist(), ['evidence.json', 'index.html'])
            self.assertEqual(json.loads(bundle.read('evidence.json')), item)
            card = bundle.read('index.html').decode('utf-8')
        for text in (item['ref'], '文档摘录', 'PDF', '&lt;script&gt;', '&lt;img', '&lt;span&gt;', "default-src 'none'"):
            self.assertIn(text, card)
        for text in ('<script>', '<img', 'Unselected excerpt', 'Injected text', str(self.root)):
            self.assertNotIn(text, card)

    def test_link_is_additive_and_does_not_change_saved_text_or_note(self):
        saved = self.save(SOURCE)
        key = saved['id']
        with patch.object(memory, 'MAX_ITEMS', 1):
            with self.assertRaises(ValueError):
                self.save(PDF)
            linked = self.save(PDF, link=key, quote='First\n result')
            self.assertEqual(linked, dict(saved, anchors=[SOURCE, PDF]))
            self.assertEqual(self.save(PDF, link=key), linked)
        for anchors, fields in (([HTML], dict(note='Changed')), ([HTML], dict(quote='Different')),
                                ([HTML, dict(PDF, page=13)], {}), ([dict(PDF, edition='e'*64)], {})):
            with self.subTest(anchors=anchors, fields=fields), self.assertRaises(ValueError):
                self.save(*anchors, link=key, **fields)
            self.assertEqual(self.action('list'), [linked])
        self.assertEqual(self.save(HTML, link=key), dict(saved, anchors=[SOURCE, PDF, HTML]))

    def test_source_offsets_must_match_the_original_whitespace(self):
        saved = self.save(HTML)
        with self.assertRaises(ValueError):
            self.save(SOURCE, link=saved['id'], quote='First\nresult')
        self.assertEqual(self.action('list'), [saved])
        for bad in ('', False, [], '../other'):
            with self.assertRaises(ValueError):
                self.save(SOURCE, link=bad)
        self.assertEqual(self.action('list'), [saved])

    def test_concurrent_links_do_not_overwrite_each_other(self):
        key = self.save(SOURCE)['id']
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(self.save, anchor, link=key) for anchor in (PDF, HTML)]
            for job in jobs:
                job.result()
        record, = self.action('list')
        self.assertCountEqual(record['anchors'], [SOURCE, PDF, HTML])

    def test_invalid_wire_fields_and_anchor_geometry_are_rejected(self):
        item = self.save(PDF)
        for patch_data in (dict(schema='other'), dict(document_id='opencoconut:'+OTHER), dict(id='7'*32),
                           dict(ref=item['ref']+'x'), dict(note='n'*401), dict(quote='q'*2001),
                           dict(quote='a\x00b'), dict(quote='', note=' '), dict(quote='', anchors=[HTML]),
                           dict(anchors=[]), dict(anchors=[PDF, PDF])):
            with self.subTest(keys=patch_data.keys()), self.assertRaises(ValueError):
                memory.validate_record(dict(item, **patch_data))
        for bad in (None, dict(kind='link'), dict(PDF, edition='123'), dict(PDF, page=0),
                    dict(PDF, page=True), dict(PDF, box=[0, 0, 1]), dict(PDF, box=[0, 0, float('nan'), 1]),
                    dict(PDF, box=[.9, 0, .1, 1]), dict(PDF, box=[0, 0, 1, 1.01]), dict(HTML, index=-1),
                    dict(SOURCE, file='../paper.tex'), dict(SOURCE, file='/paper.tex'),
                    dict(SOURCE, file='C:\\paper.tex'), dict(SOURCE, to=SOURCE['from']),
                    dict(SOURCE, to=dict(line=3, ch=999)), dict(SOURCE, to=dict(line=2.5, ch=0))):
            with self.subTest(anchor=bad), self.assertRaises(ValueError):
                memory.validate_record(dict(item, anchors=[bad]))

    def test_html_extracts_static_blocks_and_does_not_fetch_embeds(self):
        html = ('<head><title>Skip</title></head><h1 id="intro">A &amp; B</h1>'
                '<script>ignore()</script><template><p>not visible</p></template>'
                '<p hidden>Skip</p><p aria-hidden="TRUE">Skip</p><style>body{}</style>'
                '<iframe src="https://example.invalid"><p>Skip</p></iframe>'
                '<p id="p">你好 <b>world</b><br> next<img src="https://example.invalid"></p>'
                '<table><tr><td>x</td></tr></table>')
        with patch('socket.create_connection', side_effect=AssertionError('unexpected network')):
            result = self.action('html', html=html)
        self.assertEqual(result['edition'], hashlib.sha256(html.encode()).hexdigest())
        self.assertEqual(result['rows'], [
            dict(index=0, fragment='intro', text='A & B', truncated=False),
            dict(index=1, fragment='p', text='你好 world next', truncated=False),
            dict(index=2, fragment='', text='x', truncated=False)])
        self.assertFalse(self.state.exists())

    def test_static_containers_and_optional_end_tags(self):
        page = '<head><title>Hidden</title><body><article id="ch"><div>Body</div><p>Intro<p>End'
        rows = memory.html_blocks(page)['rows']
        self.assertEqual([item['text'] for item in rows], ['Body', 'Intro', 'End'])
        self.assertTrue(all(item['fragment'] == 'ch' for item in rows))
        self.assertEqual(len(memory.html_blocks('<ul>' + '<li>x' * 300)['rows']), 300)

    def test_html_link_is_project_relative_and_cannot_name_an_unrelated_file(self):
        html = dict(HTML, file='docs/report.html')
        self.assertEqual(self.save(html)['anchors'], [html])
        for name in ('../other.html', '/absolute.html', 'data.json', 'https://example.invalid/a.html'):
            with self.assertRaises(ValueError):
                self.save(dict(HTML, file=name))

    def test_html_limits_use_utf8_bytes_and_mark_incomplete_blocks(self):
        row, = memory.html_blocks('<p>'+'汉'*2001+'</p>')['rows']
        self.assertTrue(row['truncated'])
        self.assertEqual(len(row['text']), 2000)
        for html in ('<script>ignored</script>', '<p>'+'汉'*700000+'</p>',
                     '<p>x</p>'*3001, '<div>'*257+'<p>deep</p>'):
            with self.assertRaises(ValueError):
                memory.html_blocks(html)

    def test_unknown_commands_do_not_create_or_change_project_data(self):
        with self.assertRaisesRegex(ValueError, '不支持的摘录操作'):
            self.action('unknown')
        self.assertFalse(self.state.exists())
        item = self.save(SOURCE)
        with self.assertRaises(ValueError):
            self.action(None, key=item['id'])
        self.assertEqual(self.action('list'), [item])
