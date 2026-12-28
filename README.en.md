# 🥥 OpenOverleaf

[简体中文](README.md) · **English** · [User guide](docs/guide.en.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE)

**Write LaTeX locally with a live PDF preview.** Automatic saves and builds keep the last good PDF visible on errors. No account or subscription required. The interface is in Simplified Chinese.

**Live typesetting**　While typing in the 93-page Llama 3 report title, [local previews](docs/guide.en.md#build-performance) took about 30 ms at the median. Full builds run in the background.

![The file tree, LaTeX source and PDF preview side by side](docs/editor.png)

## Quick start

Install [Python 3.9 or newer](https://www.python.org/downloads/), [download the source ZIP](https://github.com/Yang-Jiashu/OpenOverleaf/archive/refs/heads/main.zip) and extract it to a writable folder.

| System | Launch from the extracted folder |
| --- | --- |
| macOS | Double-click `启动.command` or run `sh start.sh` |
| Windows x64 | Double-click `start.bat` |
| Linux | Run `sh start.sh` |

The first launch and build need internet access to download dependencies. The local page opens in your browser. Keep the terminal open and press **Ctrl+C** to stop. [Troubleshooting](docs/guide.en.md#troubleshooting)

## Start writing

- **Create or import** a project from a [conference template](docs/guide.en.md#conference-templates) or drop a trusted Overleaf ZIP, arXiv source archive, folder or `.tex` file onto the home page.
- **Preview** changes immediately with **⌘ Enter** or **Ctrl Enter**. Use **定位 PDF** to jump to the output, or double-click the PDF to return to the source. Click 🥥 to return to your projects.
- **Optional AI assistance** is available through [Skills](docs/guide.en.md#writing-skills). Select text in the source or PDF for polishing or review. Only **发送给 Codex** sends content to Codex and may use your account quota.

Imports create a copy in `OpenOverleaf Projects` under your home directory. **直接打开本地主文件** (Open local main file) **edits the original files**.

OpenOverleaf is independent of Overleaf. It offers local editing without cloud sync or real-time collaboration.
