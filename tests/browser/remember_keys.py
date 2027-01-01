"""Remember and forget test keys with a fake OS credential store and no live calls."""
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from voice_review import CONTROLLED, local_editor
from backend import ai_models, credential_store, modelbest, voice


TEXT, REALTIME, CN, INTL = ('dummy-secret-' + provider for provider in ('text', 'voice', 'cn', 'ai'))


def exercise(page, url, root, store):
    errors = []
    page.set_default_timeout(12000)
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(url + '/') else route.abort())
    page.add_init_script(CONTROLLED + """
        const parse = Response.prototype.json
        Response.prototype.json = async function(...args) {
            const result = await parse.apply(this,args)
            if (JSON.stringify(result).includes('dummy-secret-')) window.exposedKey = true
            return result
        }
    """)

    def private():
        assert page.evaluate("""() => !window.exposedKey && !JSON.stringify([localStorage, sessionStorage,
            document.querySelector('#voiceSettings').outerHTML,
            document.querySelector('#aiSettings').outerHTML,
            document.querySelector('#voiceKey').value, document.querySelector('#aiKey').value,
            mockMini.events, mockMini.protocols, mockMini.socket?.url]).includes('dummy-secret-')""")
        for path in (root/'state').rglob('*.json'):
            assert b'dummy-secret-' not in path.read_bytes()
        assert not errors, errors

    def save(section):
        page.click('#' + section + 'Save')
        page.locator('#' + section + 'Settings').wait_for(state='hidden')
        private()

    def text_settings():
        page.click('#homeAI')
        page.locator('#aiProvider:enabled').wait_for()
        assert not page.input_value('#aiKey')

    page.goto(url)
    text_settings()
    page.select_option('#aiProvider', 'deepseek')
    assert not page.is_checked('#aiRemember')
    page.fill('#aiModel', 'test-model')
    page.fill('#aiKey', TEXT)
    page.check('#aiRemember')
    save('ai')
    assert list(store.values()) == [TEXT]
    ai_models._SESSIONS.clear()
    page.reload()
    text_settings()
    assert page.is_checked('#aiRemember') and page.is_visible('#aiForget')
    page.select_option('#aiProvider', 'openai')
    assert not page.is_checked('#aiRemember') and not page.is_visible('#aiForget')
    page.select_option('#aiProvider', 'compatible')
    page.fill('#aiBaseUrl', 'https://api.deepseek.com/')
    assert page.is_checked('#aiRemember') and not page.input_value('#aiKey')
    page.fill('#aiBaseUrl', 'https://api.deepseek.com/other')
    assert not page.is_checked('#aiRemember') and not page.is_visible('#aiForget')
    page.select_option('#aiProvider', 'deepseek')
    page.check('#aiForget')
    save('ai')
    assert not store

    def open_voice():
        page.uncheck('#auto')
        page.wait_for_function("() => project && file && !cm.getOption('readOnly')")
        page.click('#voiceOpen')

    def settings(expected):
        page.click('#voiceSettingsOpen')
        page.locator('#voiceSave:enabled').wait_for()
        assert page.input_value('#voiceProvider') == expected
        assert not page.input_value('#voiceKey')

    page.click('.projectOpen')
    open_voice()
    settings('openai')
    assert not page.is_checked('#voiceRemember')
    page.fill('#voiceKey', REALTIME)
    page.check('#voiceRemember')
    save('voice')
    assert list(store.values()) == [REALTIME]
    voice._SESSIONS.clear()
    page.reload()
    open_voice()
    page.locator('#voiceStart:enabled').wait_for()
    settings('openai')
    assert page.is_checked('#voiceRemember')
    page.check('#voiceForget')
    save('voice')
    assert not store

    settings('openai')
    page.select_option('#voiceProvider', 'modelbest')
    assert not page.is_checked('#voiceRemember')
    page.fill('#voiceKey', CN)
    page.check('#voiceRemember')
    save('voice')
    assert list(store.values()) == [CN]
    page.reload()
    open_voice()
    page.locator('#voiceDestination', has_text='ModelBest.cn').wait_for()
    page.locator('#voiceStart:enabled').wait_for()
    settings('modelbest')
    assert page.is_checked('#voiceRemember')
    assert page.is_visible('#voiceForget')
    page.click('#voiceCancel')
    assert page.evaluate('!mockMini.socket && !mockMini.tracks.length')

    def connect(site, expected, mode):
        page.click('#voiceStart')
        page.wait_for_function("() => mockMini.events[0]?.type === 'session.init'")
        assert page.evaluate(r"""() => {
            const url = new URL(mockMini.socket.url)
            return url.protocol === 'ws:' && url.host === location.host && url.pathname === '/modelbest'
                && mockMini.protocols.length === 2 && mockMini.protocols[0] === 'map.realtime'
                && /^oc-ticket\.[A-Za-z0-9_-]+$/.test(mockMini.protocols[1])
        }""")
        # Redeem on the server side only. Never open an upstream connection.
        token = page.evaluate("mockMini.protocols[1].slice('oc-ticket.'.length)")
        assert modelbest.redeem(root/'state', token) == (site, mode, expected)
        page.evaluate("() => {mockMini.ready = true; mockMini.receive({type:'session.created'})}")
        page.click('#voiceStop')
        private()

    assert not page.is_visible('#voiceAdvanced')
    connect('api.modelbest.cn', CN, 'omni')
    settings('modelbest')
    page.select_option('#voiceProvider', 'modelbest-ai')
    assert not page.is_checked('#voiceRemember') and not page.is_visible('#voiceForget')
    page.fill('#voiceKey', INTL)
    page.check('#voiceRemember')
    save('voice')
    assert sorted(store.values()) == sorted([CN, INTL])
    page.reload()
    open_voice()
    page.locator('#voiceDestination', has_text='ModelBest.ai').wait_for()
    page.click('#voiceMode')
    assert not page.is_checked('#voiceAutoContext')
    connect('api.modelbest.ai', INTL, 'audio')
    settings('modelbest-ai')
    assert page.is_checked('#voiceRemember')
    page.check('#voiceForget')
    save('voice')
    assert list(store.values()) == [CN]
    page.click('#voiceSettingsOpen')
    page.select_option('#voiceProvider', 'modelbest')
    page.check('#voiceForget')
    save('voice')
    assert not store
    page.reload()
    open_voice()
    page.click('#voiceSettingsOpen')
    page.select_option('#voiceProvider', 'modelbest')
    page.locator('#voiceSave:enabled').wait_for()
    assert not page.is_checked('#voiceRemember') and not page.is_visible('#voiceForget')
    assert page.is_disabled('#voiceStart')
    private()
    print('Text, Realtime and ModelBest opt-in, reload, relay isolation and deletion passed')


if __name__ == '__main__':
    store = {}
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver, \
            patch.dict(os.environ, {'OPENCOCONUT_AI_KEY': '', 'OPENCOCONUT_AI_VOICE_KEY': ''}), \
            patch.multiple(credential_store, available=lambda: True, get=lambda name: store.get(name, ''),
                           put=store.__setitem__, delete=lambda name: store.pop(name, None)):
        root = Path(folder).resolve()
        sample = root/'papers'/'Sample'
        sample.mkdir(parents=True)
        (sample/'main.tex').write_text(r'\documentclass{article}\begin{document}Demo\end{document}')
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser.new_page(), url, root, store)
