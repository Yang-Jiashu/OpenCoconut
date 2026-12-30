<h1 align="center"><img src="frontend/assets/coconut.svg" width="46" alt="" align="absmiddle"> OpenCoconut</h1>

<p align="center"><strong>Write LaTeX locally and watch the PDF update as you edit.</strong> No account or subscription required.</p>

<p align="center">
  <a href="https://github.com/Yang-Jiashu/OpenCoconut/releases/latest"><strong>Download</strong></a> ·
  <a href="https://marketplace.visualstudio.com/items?itemName=Yang-Jiashu.opencoconut"><strong>VS Code extension</strong></a> ·
  <a href="docs/guide.en.md#codex-plugin"><strong>Codex plugin</strong></a> ·
  <a href="docs/guide.en.md">User guide</a> ·
  <a href="README.md">简体中文</a>
</p>

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/waves.png">
  <img src="docs/waves.gif" width="100%" alt="OpenCoconut recording. Changing the frequency on line 4 from 2 to 5 to 3 updates the title, equation and plot in the PDF.">
</picture>

<p align="center">Change one digit on line 4 to update the title, equation and plot. <a href="tools/demo/waves">View the example</a></p>

## Open your first paper

Install [Python 3.9+](https://www.python.org/downloads/), then download and extract [`OpenCoconut-*.zip`](https://github.com/Yang-Jiashu/OpenCoconut/releases/latest). The first launch and new TeX packages need internet access. The editor interface is in Simplified Chinese.

| macOS | Windows x64 | Linux |
| :---: | :---: | :---: |
| Double-click `启动.command` | Double-click `start.bat` | Run `sh start.sh` |

Drag an **Overleaf source ZIP** onto the home screen to work on a local copy. Starting a new paper? Browse [official templates and calls for papers for ICCV, CVPR and more](docs/guide.en.md#conference-templates).

**Using VS Code?** Install the [extension](https://marketplace.visualstudio.com/items?itemName=Yang-Jiashu.opencoconut), open your main `.tex` file and press **⌘⌥Enter** or **Ctrl+Alt+Enter**. The side-by-side PDF refreshes on save.

## How soon can I see the updated PDF?

| Automatic build after accepting an edit | Median time to the new PDF’s first page |
| --- | ---: |
| [20-page test document](tools/benchmark.tex) | **389 ms** |
| 26-page demo based on the Gemma 3 technical report | **959 ms** |

We measured 21 edits per document on an Apple M5 with cached packages. Timings include saving, a full build and rendering the first page. They exclude import and the first build. [Tested revision](https://github.com/Yang-Jiashu/OpenCoconut/commit/c801eef531d5aa25431d5a5560478b25ad19753b) · [Method](docs/guide.en.md#repeated-body-edits) · [Raw data](docs/benchmarks/edit-latency.csv)

## Three things to try

- **Jump to the source.** Double-click the PDF to return to the corresponding line. If a build fails, the last good PDF stays visible.
- **Find a citation.** Type `\cite{` to search references or `\ref{` to find figures and equations. You can also [connect Zotero](docs/guide.en.md#zotero-desktop).
- **Edit by voice.** Select a passage and say “Cut this by a third. Keep the equations and citations.” Review the diff and say “Confirm” to apply it. Keep talking while LaTeX builds. [Built-in duplex voice](docs/guide.en.md#voice-editing) requires a model service that may charge for usage.

[Launch help](docs/guide.en.md#quick-start) · [Version history](docs/guide.en.md#history-and-reviews) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE) · [CPM-o notices](third_party/cpmo/README.md)

OpenCoconut is an independent project with no affiliation to Overleaf.
