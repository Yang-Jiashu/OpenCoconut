# <img src="frontend/assets/coconut.svg" alt="" width="42" align="absmiddle"> OpenCoconut

[简体中文](README.md) · **English** · [User guide](docs/guide.en.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE) · [CPM-o notices](third_party/cpmo/README.md)

**Write LaTeX locally with a live PDF preview.** Automatic saves and background builds keep the last good PDF visible on errors. No account or subscription required. The interface is in Simplified Chinese.

- **While typing** in the title of the 93-page Llama 3 report, [local previews](docs/guide.en.md#build-performance) took about 30 ms at the median.
- **Full builds** took a median of **371 ms** across 21 local edits on an Apple M5, from clicking Compile to seeing the updated first page of a [20-page test document](tools/benchmark.tex). [Method and Overleaf test link](docs/overleaf.md)
- **Undo and redo** can restore a recent full PDF and its source map when the inputs match. [Benchmark details](docs/guide.en.md#build-performance)

![The file tree, LaTeX source and PDF preview side by side](docs/editor.png)

## Quick start

Install [Python 3.9+](https://www.python.org/downloads/), [download the OpenCoconut release ZIP](https://github.com/Yang-Jiashu/OpenCoconut/releases/latest) and extract it. The first launch and build need internet access to download dependencies.

| System | Launch from the extracted folder |
| --- | --- |
| macOS | Double-click `启动.command`. On macOS 12+ with Swift command line tools this builds `OpenCoconut.app`. Double-click the app on subsequent launches. |
| Windows x64 | Double-click `start.bat` |
| Linux | Run `sh start.sh` |

In browser mode, keep the terminal open. Press **Ctrl+C** to exit. [Launch help](docs/guide.en.md#quick-start)

**Updates** run a daily stable release check on ZIP installations. Open **版本与更新** at the bottom of the library to enable automatic downloads for the next launch. [Update guide](docs/guide.en.md#version-updates)

**VS Code** users can download the .vsix from [Releases](https://github.com/Yang-Jiashu/OpenCoconut/releases/latest) and choose **Extensions → … → Install from VSIX…**. Open a .tex file and press **⌘⌥Enter** or **Ctrl+Alt+Enter** for a side-by-side preview. [Extension guide](vscode/README.md)

## Start writing

1. Begin with a [conference template](docs/guide.en.md#conference-templates) or drop a trusted ZIP, arXiv source archive, folder or `.tex` file onto the library. Imports create a copy. Opening a local main file directly edits the original.
2. Type `\cite{` or `\ref{` for suggestions. Click **语法提示** to jump to a marked line. Compile with **⌘ Enter** or **Ctrl Enter**. Double-click the PDF to return to the source.
3. Open **模型设置** to choose local Ollama, DeepSeek, OpenAI, a compatible endpoint or Codex. [Polish selected text](docs/guide.en.md#writing-skills) or review a suggested fix. [Voice editing](docs/guide.en.md#voice-editing) includes a built-in CPM-o duplex client for ModelBest and self-hosted services.
4. Open [**项目工具** (Project tools)](docs/guide.en.md#project-tools) for word counts, version history, reviews, one-file collaboration, Zotero, GitHub sync and ZIP export. Click the coconut to go home.

OpenCoconut is an independent local editor with no affiliation to Overleaf.
