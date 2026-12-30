<h1 align="center"><img src="frontend/assets/coconut.svg" width="46" alt="" align="absmiddle"> OpenCoconut</h1>

<p align="center"><strong>Full-Duplex Vibe Coding for LaTeX</strong><br>
Write locally. Interrupt the assistant, review the diff and say “Confirm”. Keep talking while the PDF builds.</p>

<p align="center">
  <a href="https://github.com/Yang-Jiashu/OpenCoconut/releases/latest"><strong>Download desktop</strong></a> ·
  <a href="https://github.com/Yang-Jiashu/OpenCoconut/releases/download/v0.2.0/Reviewer.zip">Sample paper</a> ·
  <a href="https://marketplace.visualstudio.com/items?itemName=Yang-Jiashu.opencoconut">VS Code</a> ·
  <a href="plugins/opencoconut">Codex plugin</a> ·
  <a href="docs/guide.en.md">User guide</a> ·
  <a href="README.md">简体中文</a>
</p>

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/reviewer.png">
  <img src="docs/reviewer.gif" width="100%" alt="Lowering the threshold from 1.5 to 1 second turns 9 bars red instead of 2 after approval. Page two retains all 21 measurements.">
</picture>

<p align="center">Simulated voice and model, real LaTeX build. Edited for length. See timings below. <a href="tools/demo/reviewer#english">Reproduce it</a></p>

## Try interrupting the assistant

Drag [Reviewer.zip](https://github.com/Yang-Jiashu/OpenCoconut/releases/download/v0.2.0/Reviewer.zip) onto the home screen. Select the lines between the two `VOICE` comments in `main.tex` and [start a voice call](docs/guide.en.md#voice-editing).

> “The median is 959 ms. Can we say updates consistently take less than a second?”<br>
> Interrupt the reply with “Wait. Lower the threshold to one second. Mark slower updates in red. Keep the median, add P95 and the count over one second, then rewrite the conclusion.”

Review the diff. Say **“Confirm”** or **“Discard”** as a separate turn. After confirming, say **“Show page two”** to check the raw data. Nine of the 21 updates took more than a second.

## Run locally

Install [Python 3.9+](https://www.python.org/downloads/) and extract the [OpenCoconut desktop ZIP](https://github.com/Yang-Jiashu/OpenCoconut/releases/latest). First launch and new TeX packages require internet access. The interface is in Simplified Chinese.

| macOS | Windows x64 | Linux |
| :---: | :---: | :---: |
| Double-click `启动.command` | Double-click `start.bat` | Run `sh start.sh` |

- **Local editing** — Import an Overleaf source ZIP. Edits save and compile automatically. Double-click the PDF to jump to the source or type `\cite{` to find references. No AI account required.
- **Full-duplex voice** — Configure MiniCPM-o or OpenAI Realtime in the desktop editor. Microphone audio and shared content go to the selected service. Charges may apply.
- **Plugins** — [VS Code](https://marketplace.visualstudio.com/items?itemName=Yang-Jiashu.opencoconut) refreshes a side-by-side PDF on save. [Codex](plugins/opencoconut#english) can propose edits, compile and navigate pages in an authorized editor.

## How soon does a source edit reach the PDF?

| Document | Median time to display the updated first page |
| --- | ---: |
| [20-page test document](tools/benchmark.tex) | **389 ms** |
| 26-page adaptation of the Gemma 3 technical report | **959 ms** |

Each document ran through 21 warm edits on an Apple M5. Timing starts at a simulated source edit and includes saving, a full build and painting the first page. It excludes speech, model inference, import and the initial build. [Revision](https://github.com/Yang-Jiashu/OpenCoconut/commit/c801eef531d5aa25431d5a5560478b25ad19753b) · [Method](docs/guide.en.md#repeated-body-edits) · [Raw data](docs/benchmarks/edit-latency.csv)

<details>
<summary>Watch a local edit update the title, equation and waveform</summary>

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/waves.png">
  <img src="docs/waves.gif" width="100%" alt="Changing the frequency on line 4 updates the title, equation and waveform.">
</picture>

[Waveform example](tools/demo/waves)
</details>

[Conference templates](docs/guide.en.md#conference-templates) · [History and reviews](docs/guide.en.md#history-and-reviews) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE) · [CPM-o notices](third_party/cpmo/README.md)

OpenCoconut is an independent project with no affiliation to Overleaf.
