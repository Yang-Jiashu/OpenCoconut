"""Native desktop interactions. File selection never uses a browser-supplied path."""
import os
import shutil
import subprocess as sp
import sys
from pathlib import Path


def reveal(main):
    if sys.platform == 'darwin':
        sp.run(['open', '-R', str(main)], check=True)
    elif sys.platform == 'win32':
        os.startfile(str(main.parent))
    elif shutil.which('xdg-open'):
        sp.run(['xdg-open', str(main.parent)], check=True, timeout=20)
    else:
        raise ValueError('文件管理器不可用。项目目录为 ' + str(main.parent))


def choose_main():
    if sys.platform == 'darwin':
        command = ['osascript', '-e', 'POSIX path of (choose file with prompt "选择论文主文件" of type {"tex"})']
    elif sys.platform == 'win32':
        command = ['powershell.exe', '-NoProfile', '-STA', '-Command',
                   '[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); '
                   'Add-Type -AssemblyName System.Windows.Forms; '
                   '$d = New-Object System.Windows.Forms.OpenFileDialog; '
                   '$d.Filter = "LaTeX (*.tex)|*.tex"; '
                   'if ($d.ShowDialog() -eq "OK") { [Console]::Write($d.FileName) }']
    elif shutil.which('zenity'):
        command = ['zenity', '--file-selection', '--file-filter=LaTeX | *.tex *.TEX']
    elif shutil.which('kdialog'):
        command = ['kdialog', '--getopenfilename', str(Path.home()), '*.tex *.TEX|LaTeX']
    else:
        # Separate process keeps Tk on its own main thread.
        command = [sys.executable, '-X', 'utf8', '-c',
                   'from tkinter.filedialog import askopenfilename; '
                   'print(askopenfilename(filetypes=[("LaTeX","*.tex")]))']
    try:
        r = sp.run(command, capture_output=True, encoding='utf-8', errors='replace')
    except OSError:
        raise ValueError('文件选择器不可用，请改用导入文件夹或单个 .tex。')
    if r.returncode:
        if '-128' in r.stderr or (not r.stderr.strip() and r.returncode == 1):
            return None
        raise ValueError('无法打开系统文件选择器，请改用导入文件夹、ZIP 或单个 .tex。')
    selected = r.stdout.rstrip('\r\n')
    return Path(selected).resolve() if selected else None


def codex_cli():
    cli = shutil.which('codex')
    if cli:
        return cli
    if sys.platform == 'darwin':
        bundled = Path('/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex')
        if bundled.is_file():
            return str(bundled)
    raise ValueError('未找到 Codex CLI。可在「模型设置」选择本地模型或兼容接口，也可安装并登录 Codex 后重启。')
