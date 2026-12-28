"""Model settings and explicit send consent against a loopback-only fake model."""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.benchmark_ui import local_editor


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.calls.append((self.path, self.headers.get('Authorization'), data))
        message = {'message': {'content': 'Sample suggestion'}}
        body = json.dumps(message if self.path == '/api/chat' else {'choices': [message]}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def exercise(driver, url, model, engine):
    base = f'http://127.0.0.1:{model.server_port}'
    browser = getattr(driver, engine).launch()
    page = browser.new_page(viewport=dict(width=680, height=550))
    page.set_default_timeout(10000)
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.goto(url)

    def settings(entry):
        page.click(entry)
        page.wait_for_selector('#aiProvider:enabled')
        assert page.locator('#aiSettings').evaluate('n=>n.scrollWidth<=n.clientWidth+1')

    def save():
        page.click('#aiSave')
        page.wait_for_selector('#aiSettings', state='hidden')
        assert page.input_value('#aiKey') == ''

    def target(text):
        page.locator('#aiTarget', has_text=text).wait_for()
        assert page.locator('#panel').evaluate('n=>n.scrollWidth<=n.clientWidth+1')

    def send():
        page.click('#ask')
        page.wait_for_function("() => document.querySelector('#answer').value === 'Sample suggestion'")
        return model.calls[-1]

    settings('#homeAI')
    assert page.input_value('#aiProvider') == 'codex'
    assert page.input_value('#aiModel') == ''
    page.fill('#aiModel', 'codex-test')
    save()
    settings('#homeAI')
    assert page.input_value('#aiModel') == 'codex-test'
    for name, url in [('openai', 'https://api.openai.com/v1'), ('deepseek', 'https://api.deepseek.com')]:
        page.select_option('#aiProvider', name)
        assert page.input_value('#aiBaseUrl') == url
    page.fill('#aiKey', 'unused-test-token')
    page.select_option('#aiProvider', 'compatible')
    assert page.input_value('#aiKey') == ''
    page.fill('#aiModel', 'test-model')
    page.fill('#aiBaseUrl', base + '/v1?invalid=true')
    page.click('#aiSave')
    page.locator('#aiSettingsError:not(:empty)').wait_for()
    page.fill('#aiBaseUrl', base + '/v1')
    page.fill('#aiKey', 'loopback-test-token')
    save()
    assert not model.calls

    page.click('.projectOpen')
    page.locator('#auto').uncheck()
    page.wait_for_function("() => document.querySelector('.CodeMirror').CodeMirror.getLine(2)==='Original'")
    page.click('#projectTools')
    settings('#toolList [data-tool=aiSettings]')
    assert page.input_value('#aiKey') == '' and page.is_visible('#aiRemove')
    page.fill('#aiModel', 'other-model')
    save()  # A blank key at the same address preserves the existing secret.
    page.locator('.CodeMirror').evaluate(
        'el => el.CodeMirror.setSelection({line:2,ch:0},{line:2,ch:8})')
    page.click('#ai')
    target(base + '/v1/chat/completions')
    assert 'other-model' in page.inner_text('#aiTarget')
    assert not model.calls
    path, auth, data = send()
    assert path == '/v1/chat/completions' and auth == 'Bearer loopback-test-token'
    assert data['model'] == 'other-model'
    prompt = data['messages'][-1]['content']
    assert 'Original' in prompt and 'Private' not in prompt
    settings('#panelAI')
    page.fill('#aiKey', 'discard-on-cancel')
    page.click('#aiCancel')
    target('other-model')
    assert page.input_value('#aiKey') == ''
    assert page.input_value('#answer') == 'Sample suggestion'

    settings('#panelAI')
    page.check('#aiForget')
    save()
    page.wait_for_function("() => !document.querySelector('#answer').value")
    assert page.is_disabled('#apply')
    settings('#panelAI')
    assert not page.is_visible('#aiRemove')
    page.select_option('#aiProvider', 'deepseek')
    page.fill('#aiModel', 'test-cloud')
    save()
    target('请在模型设置中填写密钥')
    assert page.is_disabled('#ask') and len(model.calls) == 1
    settings('#panelAI')
    page.select_option('#aiProvider', 'ollama')
    page.fill('#aiBaseUrl', base)
    page.fill('#aiModel', 'test:local')
    save()
    target(base + '/api/chat')
    assert page.input_value('#source') == 'Original' and len(model.calls) == 1
    page.select_option('#task', 'ask')
    page.fill('#instruction', 'A question')
    path, auth, data = send()
    assert path == '/api/chat' and auth is None and data['model'] == 'test:local'
    assert 'A question' in data['messages'][-1]['content']
    assert not page.is_visible('#apply')
    page.click('#closePanel')

    page.evaluate("""() => {
        const log = document.querySelector('#errors')
        log.hidden = false
        log.textContent = 'error: main.tex:3: Undefined control sequence'
        window.renderDiagnostics(log.textContent)
    }""")
    page.get_by_text('✦ AI 修复建议', exact=True).click()
    target('test:local')
    assert len(model.calls) == 2
    path, auth, data = send()
    assert path == '/api/chat' and 'Undefined control sequence' in data['messages'][-1]['content']
    assert page.locator('.CodeMirror').evaluate('el => el.CodeMirror.getLine(2)') == 'Original'
    page.click('#closePanel')
    assert len(model.calls) == 3 and not errors, errors
    browser.close()
    print(engine, 'settings, key handling, explicit sends and diagnostic assistant passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver, \
            ThreadingHTTPServer(('127.0.0.1', 0), Model) as model, \
            patch.dict(os.environ, {'OPENCOCONUT_AI_KEY': ''}):
        root = Path(folder).resolve()
        sample = root / 'papers' / 'Sample'
        sample.mkdir(parents=True)
        (sample/'main.tex').write_text('\\documentclass{article}\n\\begin{document}\n'
                                       'Original\n\\end{document}\n% Private\n')
        model.calls = []
        thread = threading.Thread(target=model.serve_forever, daemon=True)
        thread.start()
        try:
            with local_editor(root) as url, patch('backend.server.assistant') as cli:
                exercise(driver, url, model, sys.argv[1] if len(sys.argv) > 1 else 'chromium')
                cli.assert_not_called()
        finally:
            model.shutdown()
            thread.join()
