"""Record a user-operated MiniCPM-o 5.5 editing session in an isolated paper."""
import argparse
from array import array
import base64
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / 'tools' / 'demo'
sys.path.insert(0, str(ROOT))


def watch(page, reviewer=False):
    """Observe protocol milestones, retaining no headers, key, audio or text."""
    flags = set()
    reviews = set()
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
            call = item.get('call') or item
            if not isinstance(call, dict):
                return
            if call.get('name') == 'propose_edit':
                flags.add('proposal')
            if reviewer and call.get('name') == 'review_edit' and isinstance(item.get('tool_call_id'), str):
                reviews.add(item['tool_call_id'])

    def result(event):
        # A review request alone could be stale, rejected, or a discard.
        if not reviews:
            return
        try:
            item = json.loads(event['response']['payloadData'])
            if item.get('type') != 'input.tool_result' or item.get('tool_call_id') not in reviews:
                return
            reviews.remove(item['tool_call_id'])
            reply = json.loads(item['content'])
            if reply.get('status', '').startswith('已应用') and not reply.get('error'):
                flags.add('approved')
        except (ValueError, KeyError, TypeError, AttributeError):
            return

    cdp.on('Network.webSocketHandshakeResponseReceived', handshake)
    cdp.on('Network.webSocketFrameReceived', frame)
    if reviewer:
        cdp.on('Network.webSocketFrameSent', result)
    cdp.on('Network.webSocketFrameError', lambda e:
           flags.add('401') if '401' in e.get('errorMessage', '') else None)
    return flags


def prepare(page, url, reviewer=False):
    page.goto(url)
    page.click('.projectOpen')
    page.locator('#pages canvas[data-state=ready]').first.wait_for(timeout=60000)
    if page.is_visible('#sidebar'):
        page.click('#toggle-sidebar')
    page.evaluate(r"""reviewer => {
      const text = cm.getValue()
      const match = reviewer ? text.match(/^% BEGIN VOICE\n([\s\S]+?)\n% END VOICE$/m)?.[1] : 'f(x) = x^2'
      if (!match || text.indexOf(match) < 0 || text.indexOf(match) !== text.lastIndexOf(match))
        throw Error('Missing or ambiguous selection')
      const offset = text.indexOf(match)
      cm.setSelection(cm.posFromIndex(offset), cm.posFromIndex(offset + match.length))
      cm.scrollTo(0, 0)
    }""", reviewer)
    page.click('#voiceOpen')
    page.click('#voiceSettingsOpen')
    page.select_option('#voiceProvider', 'modelbest')


def record(page, dest, check, reviewer=False, with_audio=False):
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
    if reviewer:
        page.wait_for_function('() => !busy && compiled === revision && preview.numPages === 2')
        page.evaluate((DEMO/'reviewer-cues.js').read_text(encoding='utf-8'))
    flags = watch(page, reviewer)
    page.wait_for_timeout(350)
    audio = (DEMO/'reviewer-audio.js').read_text(encoding='utf-8') if with_audio else None
    page.screencast.start(path=dest, quality=95)
    try:
        if audio and not page.evaluate(audio, check):
            raise ValueError('此浏览器无法录制 WebM Opus 音频。')
        if check:
            page.wait_for_timeout(700)
            return
        print('正在录制编辑器画面。点「开始对话」并允许麦克风。' +
              ('接通后同时录制双方声音。' if with_audio else '录屏不含声音。'), flush=True)
        if reviewer:
            print('按语音面板提示开口。助手回答时插话，核对建议后单独说“确认”。请勿手动修改源码或点击确认。', flush=True)
        else:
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
    if reviewer and ('approved' not in flags or not page.evaluate('window.reviewerVerified()')):
        raise ValueError('没有核对到语音确认、目标源码和新版 PDF 首页，请按提词重试。')
    if reviewer and not page.evaluate('window.reviewerOverlap()'):
        print('本次未检测到播报与新发言重叠。请回听核对，展示插话时可在助手说话途中再试一次。')


def verify_tones(ffmpeg, movie, offset):
    # Decode from video time zero so this checks the leading silence too.
    pcm = subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-i', str(movie), '-map', '0:a:0',
                          '-af', 'aresample=8000:first_pts=0', '-ac', '1', '-f', 's16le', '-'],
                         check=True, capture_output=True, timeout=20).stdout
    samples = array('h', pcm)
    if sys.byteorder != 'little':
        samples.byteswap()
    for seconds, hz in ((.2, 440), (.6, 880)):
        i = round((offset + seconds) * 8000)
        block = samples[i-400:i+400]
        k = 2 * math.pi * hz / 8000
        power = math.hypot(*(sum(v * fn(j*k) for j, v in enumerate(block))
                             for fn in (math.sin, math.cos)))
        if len(block) != 800 or power < 800 * 1000:
            raise ValueError('未在相应视频时间检测到两路合成测试音，请检查录音及 FFmpeg。')


def mux_audio(page, video, ffmpeg, check):
    take = page.evaluate('window.reviewerAudio()')
    if not take or not take.get('data'):
        raise ValueError('未收到通话录音，不导出。')
    sound = video.with_name('voices.webm')
    mixed = video.with_name('mixed.webm')
    sound.write_bytes(base64.b64decode(take['data'], validate=True))
    offset = take['offset'] / 1000
    try:
        subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-i', str(video),
                        '-itsoffset', f'{offset:.6f}', '-i', str(sound),
                        '-map', '0:v:0', '-map', '1:a:0', '-c', 'copy', str(mixed)],
                       check=True, capture_output=True, timeout=90)
        if check:
            verify_tones(ffmpeg, mixed, offset)
            print('两路合成测试音和视频时间对齐检查通过。')
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError('无法合并录音和视频，请检查 FFmpeg。') from exc
    return mixed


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
        reviewer = args.scene == 'reviewer'
        target = root/'papers'/('Reviewer Notes' if reviewer else 'Polynomial Notes')
        target.mkdir(parents=True)
        if reviewer:
            for name in ('main.tex', 'latency.sty', 'samples.tex'):
                shutil.copyfile(DEMO/'reviewer'/name, target/name)
        else:
            shutil.copyfile(DEMO/'sample.tex', target/'main.tex')
            shutil.copyfile(DEMO/'note.sty', target/'note.sty')
        tmp = root/'take.webm'
        with local_editor(root) as url, patch.object(jobs.Job, 'run', cached if args.check else original):
            browser = driver.chromium.launch(headless=args.check, channel=args.channel)
            try:
                page = browser.new_page(viewport=dict(width=1440, height=900), locale='zh-CN')
                if args.check:
                    page.route_web_socket('**/*', lambda socket: socket.close())
                    page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(url+'/') else r.abort())
                prepare(page, url, reviewer)
                record(page, tmp, args.check, reviewer, args.with_audio)
                if args.with_audio:
                    tmp = mux_audio(page, tmp, args.ffmpeg, args.check)
            finally:
                browser.close()
        if not tmp.is_file() or not tmp.stat().st_size:
            raise ValueError('浏览器未生成视频。请检查 Playwright 版本和 FFmpeg 组件。')
        if args.check:
            print('离线检查通过。示例论文已编译，编辑器录屏可用。未访问麦克风或模型，测试视频已删除。')
        else:
            with tmp.open('rb') as src, args.output.open('xb') as dst:
                shutil.copyfileobj(src, dst)
            print('已保存含双方声音的 WebM 录屏' if args.with_audio else '已保存无声 WebM 录屏', args.output)


def main():
    parser = argparse.ArgumentParser(description='录制 MiniCPM-o 5.5 真实改稿。默认只录编辑器画面。'
        '真实通话将麦克风和授权选区发送给 ModelBest，可能收费。'
        '需安装 Playwright 1.60+ 和 Chromium，使用已配置的 OpenCoconut。')
    parser.add_argument('--check', action='store_true', help='离线自检，不启用麦克风、不请求模型、不留视频')
    parser.add_argument('--scene', choices=('polynomial', 'reviewer'), default='polynomial',
                        help='默认演示修改公式，reviewer 演示打断、改图和核对统计量')
    parser.add_argument('--channel', choices=('msedge', 'chrome'), help='启动本机 Edge 或 Chrome，默认使用 Chromium')
    parser.add_argument('--with-audio', action='store_true', help='仅 reviewer 场景可选，录制麦克风和助手声音，不录系统声音')
    parser.add_argument('--ffmpeg', default='ffmpeg', help='合并音视频时使用的 FFmpeg 可执行文件路径')
    parser.add_argument('--output', type=Path, default=Path('minicpm.webm'), help='新建的 WebM 路径，默认 minicpm.webm')
    args = parser.parse_args()
    if args.with_audio:
        if args.scene != 'reviewer':
            parser.error('--with-audio 仅适用于 --scene reviewer。')
        if not shutil.which(args.ffmpeg):
            parser.error('找不到 FFmpeg，请安装或用 --ffmpeg 指定可执行文件。')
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
