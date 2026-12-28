"""No network, user credentials or pre-existing repository required."""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import integrations as api


class Projects(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()/'project'
        self.root.mkdir()
        self.main = self.root/'main.tex'
        self.main.write_text('First.')
        self.lock = threading.Lock()
        self.addCleanup(api._plans.clear)

    def call(self, kind, **args):
        return api.action(self.main, dict(kind=kind, **args), self.lock)


class ZoteroTests(Projects):
    def setUp(self):
        super().setUp()
        self.conn = patch.object(api.http.client, 'HTTPConnection')
        self.http = self.conn.start()
        self.addCleanup(self.conn.stop)
        self.response = self.http.return_value.getresponse.return_value
        self.response.status = 200
        self.key = 'ABCD1234'
        self.record('Research & writing')
        self.bib = self.root/'refs.bib'

    def record(self, title):
        row = dict(key=self.key, data=dict(itemType='journalArticle',title=title,date='2025-01-02',
                   creators=[dict(creatorType='author', lastName='Test', firstName='Ada')],
                   abstractNote='Private notes',path='/home/username/file.pdf'))
        self.response.read.return_value = json.dumps([row]).encode()

    def preview(self, **args):
        return self.call('preview', path='refs.bib', keys=[self.key], **args)

    def write(self, pending):
        self.call('zotero',token=pending['token'],confirmed=True)

    def test_preview_confirmation_and_stable_refresh(self):
        data = self.call('search', q='science & privacy')
        self.assertEqual(data['items'][0]['author'],'Test, Ada')
        self.http.assert_called_once_with('127.0.0.1',23119,timeout=6)
        self.assertIn('science+%26+privacy',self.http.return_value.request.call_args.args[1])
        manual = b'@misc{mine, title={Unrelated}}\r\n'
        self.bib.write_bytes(manual)
        review = self.preview()
        with self.assertRaises(ValueError):
            self.call('zotero',token=review['token'])
        self.assertEqual(self.bib.read_bytes(),manual)
        self.write(review)
        self.assertTrue(self.bib.read_bytes().startswith(manual))
        self.assertIn(r'Research \& writing',self.bib.read_text())
        self.assertNotIn('Private notes',self.bib.read_text())
        self.assertNotIn('username',self.bib.read_text())
        self.assertIsNone(self.preview(refresh=True)['token'])
        self.record('Revised')
        self.write(self.preview(refresh=True))
        self.assertIn('Revised',self.bib.read_text())
        self.assertEqual(self.bib.read_text().count('@article{zotero_ABCD1234,'),1)
        self.bib.write_text(self.bib.read_text().replace('Revised','Manual'))
        self.assertEqual(self.preview()['skipped'],[self.key])

    def test_stale_preview_and_hidden_paths(self):
        preview = self.preview()
        self.bib.write_text('manual edit')
        with self.assertRaises(ValueError):
            self.write(preview)
        for path in ('../outside.bib','.opencoconut/state.bib','main.tex'):
            with self.assertRaises(ValueError):
                self.call('preview',path=path,keys=[self.key])
        self.assertEqual(self.bib.read_text(), 'manual edit')
        self.response.status = 302
        with self.assertRaises(ValueError):
            self.call('search')


@unittest.skipUnless(shutil.which('git'),'Install Git for isolated clone tests')
class GitTests(Projects):
    def git(self, *args, cwd=None):
        return subprocess.check_output(['git', *args], cwd=cwd or self.root, env=self.env,
                                       stderr=subprocess.STDOUT).decode().strip()

    def setUp(self):
        super().setUp()
        self.env = {k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull,GIT_CONFIG_NOSYSTEM='1',GIT_ALLOW_PROTOCOL='file')
        self.git('init','-q','-b','main')
        self.git('config','user.name','Local Test')
        self.git('config','user.email','test@example.invalid')
        self.git('add','main.tex')
        self.git('commit','-qm','Initial fixture')
        self.git('remote','add','origin','git@github.com:example/demo.git')
        self.remote = self.root.parent/'bare.git'
        self.git('clone','-q','--bare',str(self.root),str(self.remote))
        self.pushed = []
        def network(repo, push=None):
            if push:
                self.pushed.append(push)
                return
            return self.git('rev-parse','HEAD',cwd=self.remote)
        fake = patch.object(api._Git,'network',network)
        fake.start()
        self.addCleanup(fake.stop)

    def test_selective_commit_no_hooks_no_real_upload(self):
        sentinel = self.root/'executed'
        # Would run on a normal commit, update-ref or status. The app supplies
        # an empty hooks path and explicitly disables external fsmonitor.
        for name in ('pre-commit','reference-transaction','post-index-change','pre-push'):
            script = self.root/'.git'/'hooks'/name
            script.write_text('#!/bin/sh\ntouch executed\nexit 1\n')
            script.chmod(0o755)
        self.main.write_text('updated')
        (self.root/'also.tex').write_text('not selected')
        for path in ('.opencoconut/history.tex','.opencoconut-trash/user.tex',
                     '.openoverleaf-trash/item.tex','credentials.txt','.env'):
            (self.root/path).parent.mkdir(exist_ok=True)
            (self.root/path).write_text('private')
        state = self.call('status')
        self.assertEqual(state['repo'],'example/demo')
        self.assertEqual(sorted(f['name'] for f in state['files']), ['also.tex','main.tex'])
        self.assertEqual(self.pushed, [])
        params = dict(names=['main.tex'],message='Revise',token=self.call('review')['token'])
        with self.assertRaises(ValueError):
            self.call('push',**params)
        self.assertEqual(self.pushed, [])
        result = self.call('push',confirmed=True,**params)
        self.assertFalse(sentinel.exists())
        self.assertEqual(self.pushed,[result['commit']])
        self.assertEqual(self.git('ls-tree','--name-only','HEAD'),'main.tex')
        self.assertEqual(self.git('show','HEAD:main.tex'),'updated')
        self.assertEqual(self.call('review')['mode'],'retry')
        with self.assertRaises(ValueError):
            self.call('push',confirmed=True,**params)

    def test_stale_token_prevents_publish_and_blocks_malicious_config(self):
        self.main.write_text('second')
        params = dict(names=['main.tex'],message='Revise',token=self.call('review')['token'])
        self.main.write_text('third')
        with self.assertRaises(ValueError):
            self.call('push',confirmed=True,**params)
        self.assertEqual(self.pushed,[])
        self.git('config','filter.project.clean','touch executed')
        with self.assertRaises(ValueError):
            self.call('status')
        self.assertFalse((self.root/'executed').exists())

    def test_pull_is_explicit_fast_forward_only(self):
        # Construct a second commit in the local bare fixture using plumbing.
        # Bring its objects into the clone with a file-only fetch, never push.
        dest = self.root.parent/'peer'
        self.git('clone','-q',str(self.remote),str(dest))
        (dest/'main.tex').write_text('remote update')
        self.git('-c','user.name=Test','-c','user.email=a@example.invalid','commit','-qam','Edit',cwd=dest)
        self.git('fetch','-q',str(dest),'main:main',cwd=self.remote)
        self.git('fetch','-q',str(self.remote),'main')
        # Local comments/history are neither sent nor an obstacle to a clean pull.
        local = self.root/'.opencoconut'/'history.tex'
        local.parent.mkdir()
        local.write_text('private')
        info = self.call('review')
        self.assertEqual(info['mode'],'pull')
        self.assertEqual(info['paths'],['main.tex'])
        self.assertEqual(self.main.read_text(),'First.')
        self.call('pull',confirmed=True,token=info['token'])
        self.assertEqual(self.main.read_text(),'remote update')
        self.assertEqual(local.read_text(),'private')
        self.assertEqual(self.pushed, [])

    def test_secret_inside_a_source_file_prevents_commit(self):
        self.main.write_text('ghp_'+'a'*36)
        review = self.call('review')
        with self.assertRaisesRegex(ValueError, '密钥'):
            self.call('push',token=review['token'],confirmed=True,names=['main.tex'],message='Blocked')
        self.assertEqual(self.pushed, [])
        self.assertEqual(self.git('show','HEAD:main.tex'),'First.')
        self.assertEqual(self.git('diff','--cached','--name-only'),'')

    def test_hidden_remote_history_cannot_be_merged(self):
        local = self.root/'.opencoconut'/'history.tex'
        local.parent.mkdir()
        local.write_text('private')
        self.git('add','.opencoconut/history.tex')
        tree = self.git('write-tree')
        with tempfile.TemporaryDirectory() as tmp:
            repo = api._Git(self.main,tmp)
            with self.assertRaisesRegex(ValueError,'隐藏'):
                repo.changed_paths(repo.head,tree)


if __name__ == '__main__':
    unittest.main()
