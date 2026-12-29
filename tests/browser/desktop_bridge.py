"""Exercise the stdio client, HTTP grant, panel, source edit and real PDF. No microphone."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend import paths, server, desktop_bridge
from tools.benchmark_ui import local_editor


def exercise(driver, url, root, foreground=False):
    browser = driver.chromium.launch()
    page = browser.new_page(viewport=dict(width=1440, height=900))
    page.set_default_timeout(12000)
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('request', lambda r: None if r.url.startswith(url + '/') else errors.append('external request'))
    page.add_init_script("""Object.defineProperty(navigator,'mediaDevices',{value:{
        getUserMedia(){window.micRequested = true; throw Error('Microphone not needed')}
    }})""")
    page.goto(url)
    page.click('.projectOpen')
    page.locator('#auto').uncheck()
    if page.is_visible('#sidebar'):
        page.click('#toggle-sidebar')
    page.wait_for_function("() => cm.getLine(10)?.includes('x^2')")
    if not page.evaluate('() => busy || preview.numPages > 0'):
        page.click('#compile')
    canvas = '#pages [data-page-number="1"] canvas[data-state="ready"]'
    page.locator(canvas).wait_for(timeout=60000)
    first = page.locator('#pages').get_attribute('data-document-id')
    original = page.evaluate('() => cm.getValue()')
    page.evaluate("() => cm.setSelection({line:10,ch:2},{line:10,ch:12})")
    page.click('#voiceOpen')
    page.click('#voiceSettingsOpen')
    page.locator('#voiceSave:enabled').wait_for()
    page.select_option('#voiceProvider', 'desktop')
    page.locator('#voiceCopyConfig:enabled').wait_for()
    assert not page.is_visible('#voiceKey')
    config = json.loads(page.input_value('#voiceDesktopConfig'))['mcpServers']['opencoconut']
    assert config == desktop_bridge.config()['config']['mcpServers']['opencoconut']
    page.click('#voiceSave')
    page.locator('#voiceStart:enabled').wait_for()
    assert page.inner_text('#voiceStart') == '允许桌面调用'
    grant = server.STATE / 'desktop-bridge.json'
    assert not grant.exists()
    env = dict(os.environ, HOME=str(root), USERPROFILE=str(root))
    with subprocess.Popen([config['command'], *config['args']], cwd=root, env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as worker:
        def rpc(method, **params):
            worker.stdin.write((json.dumps(dict(jsonrpc='2.0', id=1, method=method, params=params))+'\n').encode())
            worker.stdin.flush()
            return json.loads(worker.stdout.readline())['result']

        def call(name, expect_error=False, **args):
            if foreground:
                if name == 'zoom_pdf':
                    args['zoom'] = args.pop('action')
                out = subprocess.run(['node', str(ROOT/'tools/cpmo_dynamic/entry.mjs')],
                                     input=json.dumps(dict(action=name, **args)).encode(),
                                     stdout=subprocess.PIPE, cwd=root, env=env, check=True, timeout=30)
                try:
                    value = json.loads(out.stdout)
                except ValueError:
                    value = {'error': out.stdout.decode()}
                assert ('error' in value) == expect_error, value
                return value
            response = rpc('tools/call', name=name, arguments=args)
            value = json.loads(response['content'][0]['text'])
            assert response['isError'] == expect_error, value
            return value

        assert 'tools' in rpc('initialize', protocolVersion='2025-11-25')['capabilities']
        assert {t['name'] for t in rpc('tools/list')['tools']} == {
            'read_selection', 'propose_edit', 'compile', 'compile_and_show', 'show_page', 'zoom_pdf', 'get_status'}
        call('read_selection', True)
        page.click('#voiceStart')
        page.wait_for_function("() => document.querySelector('#voiceStatus').textContent === '已允许调用'")
        assert grant.exists() and not page.is_visible('#voiceMute') and not page.is_visible('#voiceInspect')
        assert call('read_selection') == dict(text='f(x) = x^2', mode='replace')
        call('go_to_line', True, line=4)
        call('show_page', True, page=True)
        call('compile_and_show', True, page=0)
        call('propose_edit', replacement='f(x) = x^3')
        page.locator('#voiceApply:enabled').wait_for()
        assert 'x^2' in page.inner_text('#voiceDiff') and 'x^3' in page.inner_text('#voiceDiff')
        assert page.evaluate('() => cm.getValue()') == original
        page.click('#voiceApply')
        assert page.evaluate('() => cm.getValue()') == original.replace('x^2','x^3')
        assert call('read_selection')['text'] == 'f(x) = x^3'
        assert call('compile_and_show', page=2)['status'].startswith(('编译成功','编译中'))
        page.wait_for_function("""old => document.querySelector('#pages').dataset.documentId !== old""", arg=first, timeout=60000)
        page.wait_for_function('() => preview.proofPage() === 2')
        assert call('get_status') == dict(status='编译成功', pages=2)
        assert call('show_page', page=2)['page'] == 2
        page.locator('#pages [data-page-number="2"] canvas[data-state="ready"]').wait_for()
        assert 'zoom' in call('zoom_pdf', action='in')
        page.evaluate("() => cm.replaceSelection('edited by user')")
        call('read_selection', True)
        call('propose_edit', True, replacement='stale overwrite')
        page.click('#voiceClose')
        page.wait_for_timeout(200)
        assert not grant.exists()
        call('get_status', True)
        worker.stdin.close()
        worker.wait(timeout=3)
    assert not page.evaluate('() => !!window.micRequested') and not errors, errors
    browser.close()
    print(('Foreground tool' if foreground else 'Desktop stdio') +
          ' → editor approval → two-page PDF refresh and revocation passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root / 'papers' / 'Sample'
        sample.mkdir(parents=True)
        shutil.copyfile(ROOT/'tools/demo/sample.tex', sample/'main.tex')
        shutil.copyfile(ROOT/'tools/demo/note.sty', sample/'note.sty')
        state = root / paths.state_dirs()[0].relative_to(Path.home())
        with local_editor(root) as url:
            # Match the child process's isolated HOME for descriptor discovery.
            server.STATE = state
            try:
                exercise(driver, url, root, '--foreground' in sys.argv)
            finally:
                desktop_bridge.shutdown()
