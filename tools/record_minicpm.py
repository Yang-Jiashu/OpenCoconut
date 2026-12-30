"""Record a user-operated MiniCPM-o 5.5 editing session in an isolated paper."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / 'tools' / 'demo'
sys.path.insert(0, str(ROOT))


def watch(page):
    """Observe protocol milestones, retaining no headers, key, audio or text."""
    flags = set()
    cdp = page.context.new_cdp_session(page)
    cdp.send('Network.enable')

    def handshake(event):
        if event['response']['status'] == 401:
            flags.add('401')

    def frame(event):
        try:
            item = json.loads(event['response']['payloadData'])
        except (ValueError, KeyError):
            return
        if not isinstance(item, dict):
            return
        if item.get('type') == 'session.created':
            flags.add('ready')
        if item.get('type') == 'response.tool_call.done' and not item.get('error'):
            call = item.get('call')
            if isinstance(call, dict) and call.get('name') == 'propose_edit':
                flags.add('proposal')

    cdp.on('Network.webSocketHandshakeResponseReceived', handshake)
    cdp.on('Network.webSocketFrameReceived', frame)
    cdp.on('Network.webSocketFrameError', lambda e:
           flags.add('401') if '401' in e.get('errorMessage', '') else None)
    return flags


def prepare(page, url):
    page.goto(url)
    page.click('.projectOpen')
    page.locator('#pages canvas[data-state=ready]').first.wait_for(timeout=60000)
    if page.is_visible('#sidebar'):
        page.click('#toggle-sidebar')
    page.evaluate("""() => {
      const match = 'f(x) = x^2', offset = cm.getValue().indexOf(match)
      if (offset < 0) throw Error()
      cm.setSelection(cm.posFromIndex(offset), cm.posFromIndex(offset + match.length))
      cm.scrollTo(0, 0)
    }""")
    page.click('#voiceOpen')
    page.click('#voiceSettingsOpen')
    page.select_option('#voiceProvider', 'modelbest')


def record(page, dest, check):
    if not check:
        # Keep all credentials within the app. No CLI key or browser automation
        # ever reads the password. Hold the call button until recording starts.
        page.add_style_tag(content='#voiceStart {visibility:hidden}')
        print('请在浏览器的 ModelBest 设置中自行输入密钥并保存。此时没有录制。', flush=True)
        page.wait_for_function("""() => !$('voiceSettings').open && !$('voiceKey').value &&
            $('voiceDestination').textContent.includes('ModelBest') && !$('voiceStart').disabled""",
                               timeout=300000)
    else:
        page.click('#voiceCancel')
        page.wait_for_function("() => !$('voiceSettings').open")
    # Keep settings, other projects and file choosers inaccessible in the take.
    page.add_style_tag(content="""
        dialog, #projectTools, #ai, #voiceSettingsOpen, #voiceOpen,
        #voiceClose, #figures, #layoutControls {display:none!important}
    """)
    page.evaluate("""() => {
      $('brand').disabled = true
      $('voiceStart').addEventListener('click', () => {
        document.body.dataset.started = 'yes'
      }, {once:true})
      document.addEventListener('paste', e => e.preventDefault(), true)
      document.addEventListener('drop', e => e.preventDefault(), true)
      cm.on('change', (_, change) => {
        if (change.origin === 'voice-edit') document.body.dataset.applied = 'yes'
      })
    }""")
    flags = watch(page)
    page.wait_for_timeout(350)
    page.screencast.start(path=dest, quality=95)
    try:
        if check:
            page.wait_for_timeout(700)
            return
        print('正在录制编辑器画面，无声音。点「开始对话」，允许麦克风。', flush=True)
        print('说“把选中公式里的平方改成立方”。看到建议后单独说“确认”。等 PDF 更新后说“结束通话”。', flush=True)
        page.add_style_tag(content='#voiceStart {visibility:visible}')
        page.wait_for_function("() => document.body.dataset.started && $('voiceStop').hidden",
                               timeout=300000)
        page.wait_for_timeout(500)
    finally:
        page.screencast.stop()
    if '401' in flags:
        raise ValueError('ModelBest 返回 HTTP 401。请检查 API Key 和模型访问权限。')
    if 'ready' not in flags:
        raise ValueError('没有收到 session.created，请核对网络、密钥、权限及余额。')
    if 'proposal' not in flags or page.locator('body').get_attribute('data-applied') != 'yes':
        raise ValueError('没有收到并应用模型的改稿建议，不导出。')


def run(args):
    from playwright.sync_api import sync_playwright
    from tools.benchmark_ui import local_editor
    from backend import jobs

    # An offline preflight must not download packages. Start with a working
    # installation, with the example packages already cached by Tectonic.
    original = jobs.Job.run

    def cached(self, command, **kwargs):
        return original(self, [command[0], '--only-cached', *command[1:]], **kwargs)

    with tempfile.TemporaryDirectory() as work, sync_playwright() as driver:
        root = Path(work).resolve()
        target = root/'papers'/'Polynomial Notes'
        target.mkdir(parents=True)
        shutil.copyfile(DEMO/'sample.tex', target/'main.tex')
        shutil.copyfile(DEMO/'note.sty', target/'note.sty')
        tmp = root/'take.webm'
        with local_editor(root) as url, patch.object(jobs.Job, 'run', cached if args.check else original):
            browser = driver.chromium.launch(headless=args.check)
            try:
                page = browser.new_page(viewport=dict(width=1440, height=900), locale='zh-CN')
                if args.check:
                    page.route_web_socket('**/*', lambda socket: socket.close())
                    page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(url+'/') else r.abort())
                prepare(page, url)
                record(page, tmp, args.check)
            finally:
                browser.close()
        if not tmp.is_file() or not tmp.stat().st_size:
            raise ValueError('浏览器未生成视频。请检查 Playwright 版本和 FFmpeg 组件。')
        if args.check:
            print('离线检查通过。示例论文已编译，编辑器录屏可用。未访问麦克风或模型，测试视频已删除。')
        else:
            with tmp.open('rb') as src, args.output.open('xb') as dst:
                shutil.copyfileobj(src, dst)
            print('已保存无声 WebM 录屏', args.output)


def main():
    parser = argparse.ArgumentParser(description='录制 MiniCPM-o 5.5 真实改稿。只录编辑器画面，不含声音。'
        '真实通话将麦克风和授权选区发送给 ModelBest，可能收费。'
        '需安装 Playwright 1.60+ 和 Chromium，使用已配置的 OpenCoconut。')
    parser.add_argument('--check', action='store_true', help='离线自检，不启用麦克风、不请求模型、不留视频')
    parser.add_argument('--output', type=Path, default=Path('minicpm.webm'), help='新建的 WebM 路径，默认 minicpm.webm')
    args = parser.parse_args()
    if not args.check and (args.output.suffix.lower() != '.webm' or args.output.exists() or not args.output.parent.is_dir()):
        parser.error('请指定可新建的 .webm 文件路径。')
    # Do not let the isolated editor inherit unrelated assistant keys.
    os.environ['OPENCOCONUT_AI_VOICE_KEY'] = os.environ['OPENCOCONUT_AI_KEY'] = ''
    try:
        run(args)
    except KeyboardInterrupt:
        sys.exit('录制已取消。')
    except ValueError as exc:
        sys.exit(str(exc))
    except ImportError:
        sys.exit('请安装 Playwright 1.60+，再执行 python3 -m playwright install chromium。')
    except Exception:
        sys.exit('录制未完成，没有导出。请检查浏览器、Playwright 版本、示例编译与录制时限。')


if __name__ == '__main__':
    main()
