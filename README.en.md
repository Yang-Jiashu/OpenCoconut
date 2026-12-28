# <img src="frontend/assets/coconut.svg" alt="" width="42" align="absmiddle"> OpenCoconut

[简体中文](README.md) · **English** · [User guide](docs/guide.en.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE)

**Write LaTeX locally with a live PDF preview.** Automatic saves and background builds keep the last good PDF visible on errors. No account or subscription required. The interface is in Simplified Chinese.

- **While typing** in the title of the 93-page Llama 3 report, [local previews](docs/guide.en.md#build-performance) took about 30 ms at the median.
- **Full builds** took a median of **1.12 s** across seven local edits on an Apple M5, from clicking Compile to seeing the updated first page of a [20-page test document](tools/benchmark.tex). [Method and Overleaf test link](docs/overleaf.md)

![The file tree, LaTeX source and PDF preview side by side](docs/editor.png)

## Quick start

Install [Python 3.9+](https://www.python.org/downloads/), [download the source ZIP](https://github.com/Yang-Jiashu/OpenCoconut/archive/refs/heads/main.zip) and extract it. The first launch and build need internet access to download dependencies.

| System | Launch from the extracted folder |
| --- | --- |
| macOS | Double-click `启动.command`. On macOS 12+ with Swift command line tools this builds `OpenCoconut.app`. Double-click the app on subsequent launches. |
| Windows x64 | Double-click `start.bat` |
| Linux | Run `sh start.sh` |

In browser mode, keep the terminal open. Press **Ctrl+C** to exit. [Launch help](docs/guide.en.md#quick-start)

## Start writing

1. Begin with a [conference template](docs/guide.en.md#conference-templates) or drop a trusted ZIP, arXiv source archive, folder or `.tex` file onto the library. Imports create a copy. Opening a local main file directly edits the original.
2. Type `\cite{` or `\ref{` for suggestions. Click **语法提示** to jump to a marked line. Compile with **⌘ Enter** or **Ctrl Enter**. Double-click the PDF to return to the source.
3. Select text for [writing skills](docs/guide.en.md#writing-skills) or click an error for a suggested fix. Only confirming **发送给 Codex** sends content to Codex and may use your account quota.
4. Open [**项目工具** (Project tools)](docs/guide.en.md#project-tools) for word counts, version history, reviews, one-file collaboration, Zotero, GitHub sync and ZIP export. Click the coconut to go home.

OpenCoconut is an independent local editor with no affiliation to Overleaf.
