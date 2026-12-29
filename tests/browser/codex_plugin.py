"""Exercise the packaged Codex plugin against a real editor and simulated voice peer."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from threading import Event
from time import perf_counter
from unittest.mock import patch

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from minicpm import MOCK
from backend import desktop_bridge, paths, server
from tools.benchmark_ui import local_editor


@contextmanager
def plugin(root, live_cli):
    env = dict(os.environ, HOME=str(root), USERPROFILE=str(root), CODEX_HOME=str(root/'.codex'))
    # Use a clean CLI profile, no inference or real account required.
    if live_cli:
        (root/'.codex').mkdir()
        for args in [('marketplace', 'add', str(ROOT)), ('add', 'opencoconut@opencoconut-local')]:
            subprocess.run(['codex', 'plugin', *args], check=True, cwd=root,
                           env=env, timeout=20, stdout=subprocess.DEVNULL)
        cmd = ['codex', 'app-server']
    else:
        src = ROOT/'plugins/opencoconut'
        copied = root/'installed plugin'
        shutil.copytree(src, copied)
        spec = json.loads((copied/'.mcp.json').read_text())['mcpServers']['opencoconut']
        assert spec['cwd'] == '.' and spec['command'] == 'python3'
        cmd = [sys.executable, *spec['args'][:-1], str(copied/spec['args'][-1])]
    with subprocess.Popen(cmd, cwd=root, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        serial = 0

        def rpc(method, **params):
            nonlocal serial
            serial += 1
            req = dict(jsonrpc='2.0', id=serial, method=method, params=params)
            proc.stdin.write((json.dumps(req)+'\n').encode())
            proc.stdin.flush()
            for line in proc.stdout:
                res = json.loads(line)
                if res.get('id') == serial:
                    assert 'error' not in res, res.get('error')
                    return res['result']
            raise AssertionError('plugin process exited')

        try:
            if live_cli:
                rpc('initialize', clientInfo=dict(name='opencoconut_test', version='1.0'),
                    capabilities=dict(experimentalApi=True))
                proc.stdin.write(b'{"method":"initialized"}\n')
                items = rpc('mcpServerStatus/list')['data']
                tools = next(i['tools'] for i in items if i['name'] == 'opencoconut')
                thread = rpc('thread/start', cwd=str(root), ephemeral=True)['thread']['id']
            else:
                rpc('initialize', protocolVersion='2025-11-25')
                tools = [t['name'] for t in rpc('tools/list')['tools']]
            assert set(tools) == {'read_selection','propose_edit','compile','compile_and_show',
                                  'show_page','get_status','zoom_pdf','go_to_line','interrupt_voice'}

            def call(name, error=False, **args):
                if live_cli:
                    result = rpc('mcpServer/tool/call', threadId=thread, server='opencoconut',
                                 tool=name, arguments=args)
                else:
                    result = rpc('tools/call', name=name, arguments=args)
                data = json.loads(result['content'][0]['text'])
                assert bool(result.get('isError')) == error, (name, data)
                return data
            yield call
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.terminate()


def interrupt_during_build(page, call):
    # Keep the real build in flight until the plugin has handled the interrupt.
    # No fixed sleep or assumption about how fast TeX is on the test machine.
    entered, release = Event(), Event()
    compile_pdf = server.compiler.build

    def delayed_build(*args, **kwargs):
        entered.set()
        assert release.wait(15)
        return compile_pdf(*args, **kwargs)

    page.evaluate("cm.replaceRange(' + 1', {line:10,ch:12})")
    call('read_selection', error=True)
    with patch.object(server.compiler, 'build', delayed_build):
        try:
            result = call('compile_and_show', page=1)
            assert '编译中' in result['status'] and entered.wait(5)
            page.evaluate(r"""mockMini.receive({type:'response.spoken.delta',
                audio:btoa('\0'.repeat(24000*4*3)),sample_rate:24000})""")
            assert call('get_status')['voice'] == 'speaking'
            start = perf_counter()
            call('interrupt_voice')
            elapsed = (perf_counter()-start)*1000
            status = call('get_status')
            assert status['voice'] == 'listening' and status['status'] == '编译中', status
            page.evaluate("mockMini.receive({type:'response.spoken.end',reason:'listen'})")
        finally:
            release.set()
        page.wait_for_function('() => !busy && compiled === revision', timeout=60000)
    assert call('get_status')['page'] == 2  # The interrupted jump to page 1 expired.
    page.evaluate("mockMini.tool('after-build','show_page',{page:1})")
    page.wait_for_function('() => preview.proofPage()===1')
    print(f'Interrupt tool round trip during held build: {elapsed:.1f} ms (no inference)')


def exercise(page, url, call):
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('request', lambda r: None if r.url.startswith(url + '/') else errors.append('external request'))
    page.set_default_timeout(12000)
    page.add_init_script(MOCK)
    page.goto(url)
    page.click('.projectOpen')
    page.locator('#auto').uncheck()
    page.wait_for_function("() => cm.getLine(10)?.includes('x^2')")
    if not page.evaluate('() => busy || preview.numPages > 0'):
        page.click('#compile')
    page.locator('#pages canvas[data-state=ready]').first.wait_for(timeout=60000)
    original = page.evaluate('cm.getValue()')
    page.evaluate('cm.setSelection({line:10,ch:2},{line:10,ch:12})')
    page.click('#projectTools')
    page.click('[data-tool=codex]')
    call('get_status', error=True)
    page.click('#codexConnect')
    page.locator('#codexLabel', has_text='已授权').wait_for()
    assert not page.evaluate('!!mockMini.socket || !!mockMini.tracks.length')
    assert call('get_status')['voice'] == 'offline'
    call('interrupt_voice', error=True)
    sel = call('read_selection')
    assert sel['text'] == 'f(x) = x^2'
    page.click('#voiceShare')
    call('propose_edit', error=True, context=sel['context'], replacement='Wrong selection')
    # Voice and the plugin are concurrent. The plugin cannot start the microphone.
    assert not page.is_visible('#voiceNotice') and not page.is_visible('#voiceStart')
    page.click('#codexShowVoice')
    page.click('#voiceSettingsOpen')
    page.select_option('#voiceProvider','modelbest')
    page.fill('#voiceKey','demo-FAKE')
    page.click('#voiceSave')
    page.click('#voiceStart')
    page.wait_for_function('() => mockMini.events.length')
    page.evaluate("() => {mockMini.ready=true; mockMini.receive({type:'session.created'})}")
    page.wait_for_function('() => mockMini.frames().length')
    old = call('read_selection')['context']
    page.evaluate(r"""() => {
        mockMini.receive({type:'response.tool_call.begin',tool_call_id:'old'})
        mockMini.receive({type:'response.spoken.delta',steps:[{kind:'text',text:'old'}],
          audio:btoa('\0'.repeat(24000*4*4)),sample_rate:24000})
    }""")
    assert call('get_status')['voice'] == 'speaking'
    call('interrupt_voice')
    assert call('get_status')['voice'] == 'listening'
    page.evaluate("""() => {
        mockMini.receive({type:'response.spoken.end',reason:'listen'})
        mockMini.tool('old','propose_edit',{replacement:'Late voice edit'})
    }""")
    call('propose_edit', error=True, context=old, replacement='Late Codex edit')
    assert not page.is_visible('#voiceProposal')
    page.wait_for_function("() => mockMini.frames().some(e=>e.input.force_listen===true)")
    page.evaluate("mockMini.tool('next','show_page',{page:2})")
    page.wait_for_function('() => preview.proofPage()===2')
    call('show_page', page=1)
    page.wait_for_function('() => preview.proofPage()===1')
    assert call('go_to_line',line=11)['line'] == 11
    sel = call('read_selection')
    call('propose_edit', context=sel['context'], replacement='f(x) = x^3')
    page.locator('#voiceApply:enabled').wait_for()
    page.evaluate("mockMini.tool('competing','propose_edit',{replacement:'Override'})")
    assert page.input_value('#voiceReplacement')=='f(x) = x^3'
    assert page.evaluate('cm.getValue()') == original
    page.click('#voiceApply')
    assert page.evaluate('cm.getValue()') == original.replace('x^2','x^3')
    call('propose_edit', error=True, context=sel['context'], replacement='Expired edit')
    first = page.locator('#pages').get_attribute('data-document-id')
    call('compile_and_show',page=2)
    page.wait_for_function("old=>document.querySelector('#pages').dataset.documentId!==old && preview.proofPage()===2",
                           arg=first,timeout=60000)
    page.locator('#pages [data-page-number="2"] canvas[data-state=ready]').wait_for()
    status = call('get_status')
    assert status['page']==2 and status['pages']==2 and status['status']=='编译成功', status
    interrupt_during_build(page, call)
    assert 'zoom' in call('zoom_pdf', action='in')
    page.click('#codexConnect')
    page.wait_for_function("() => document.querySelector('#codexConnect').textContent==='允许 Codex 调用'")
    call('get_status',error=True)
    assert page.evaluate('mockMini.tracks[0].enabled')
    page.click('#voiceClose')
    assert not errors,errors
    print('Codex authorization, duplex interruption, stale replies, review, real PDF and disconnect passed')


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root/'papers'/'Sample'
        sample.mkdir(parents=True)
        shutil.copyfile(ROOT/'tools/demo/sample.tex', sample/'main.tex')
        shutil.copyfile(ROOT/'tools/demo/note.sty', sample/'note.sty')
        state = root / paths.state_dirs()[0].relative_to(Path.home())
        with local_editor(root) as url, plugin(root,'--codex-cli' in sys.argv) as call:
            server.STATE = state
            with driver.chromium.launch(args=['--mute-audio','--autoplay-policy=no-user-gesture-required']) as browser:
                try:
                    exercise(browser.new_page(viewport=dict(width=1440,height=900)), url, call)
                finally:
                    desktop_bridge.shutdown()
