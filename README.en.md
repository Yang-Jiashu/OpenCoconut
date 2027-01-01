<h1 align="center"><img src="frontend/assets/coconut.svg" width="46" alt="" align="absmiddle"> OpenCoconut</h1>

<p align="center"><strong>Vibe Coding for LaTeX Papers</strong><br>
OpenCoconut is a source-available, full-duplex voice assistant for writing papers in LaTeX.<br>
Ask for several edits at once. Interrupt anytime, review each diff and say “Confirm” to update the PDF.</p>

<p align="center">
  <a href="https://github.com/Yang-Jiashu/OpenCoconut/releases/latest"><strong>Download desktop</strong></a> ·
  <a href="https://github.com/Yang-Jiashu/OpenCoconut/releases/download/v0.3.0/VoicePlan.zip">Voice demo</a> ·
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

## Three edits in one request

> “Change the square in equation eq:power to a cube. Update the paragraph containing ‘quadratic penalty’ to say ‘cubic penalty’, keeping the equation reference and citation. Then shorten the abstract, mention the cubic penalty and keep the numbers.”

The desktop app supports **2–8 edits per plan**, including edits across files. Each step gets a trial build in a copy, a separate approval and a full PDF update before the next step starts. Pause to revise a step or cancel to keep only the changes already applied.

Drag [VoicePlan.zip](https://github.com/Yang-Jiashu/OpenCoconut/releases/download/v0.3.0/VoicePlan.zip) onto the home screen. Configure your voice service, then select **语音改稿 → 开始对话**. [Setup and tests](docs/guide.en.md#multi-step-voice-editing) · [Example source](tools/demo/plan)

On the main branch, enable the [cross-section assistant](docs/guide.en.md#cross-section-assistant) before a call. Try “Compare the sample sizes in the abstract and results. If they differ, revise the abstract to match the results.” Check each quote, file and line before approving a change.

## Try interrupting the assistant

Drag [Reviewer.zip](https://github.com/Yang-Jiashu/OpenCoconut/releases/download/v0.3.0/Reviewer.zip) onto the home screen. Select the lines between the two `VOICE` comments in `main.tex` and [start a voice call](docs/guide.en.md#voice-editing).

> “The median is 959 ms. Can we say updates consistently take less than a second?”<br>
> Interrupt the reply with “Wait. Lower the threshold to one second. Mark slower updates in red. Keep the median, add P95 and the count over one second, then rewrite the conclusion.”

Review the diff. Say **“Confirm”** or **“Discard”** as a separate turn. After confirming, say **“Show page two”** to check the raw data. Nine of the 21 updates took more than a second.

Ask “What logo is in the top left of page one?” The assistant [checks just that corner](docs/guide.en.md#ask-from-source-or-pdf) in the background. Layout questions use the entire page. Text questions start with the text layer. Turning pages sends no images.

Press `/` on the home page to find a project. In the editor, use `Cmd / Ctrl + P` to open a file or `Cmd / Ctrl + Shift + F` to search the paper. Try a keyword, `Figure 2`, `Section 3` or `#78` and press Enter to jump to the source or PDF. Search runs locally without an API key.

Select text and click **保存摘录** to link one [excerpt](docs/guide.en.md#document-excerpts) to its HTML, PDF and source locations.

## Run locally

Install [Python 3.9+](https://www.python.org/downloads/) and extract the [OpenCoconut desktop ZIP](https://github.com/Yang-Jiashu/OpenCoconut/releases/latest). First launch and new TeX packages require internet access. The interface is in Simplified Chinese.

| macOS | Windows x64 | Linux |
| :---: | :---: | :---: |
| Double-click `启动.command` | Double-click `start.bat` | Run `sh start.sh` |

- **Local editing** — Import an Overleaf source ZIP. Edits save and compile automatically. Double-click the PDF to jump to the source or type `\cite{` to find references. No AI account required.
- **Full-duplex voice** — Built-in MiniCPM-o and OpenAI Realtime calls send audio to the selected service and can share relevant passages, PDF crops or full pages as needed. Charges may apply. Customize permissions before starting a call.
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

[Conference templates](docs/guide.en.md#conference-templates) · [History and reviews](docs/guide.en.md#history-and-reviews) · [Contributing](CONTRIBUTING.md) · [CPM-o notices](third_party/cpmo/README.md)

**[License](LICENSE)**　Source available. Free self-hosting is limited to noncommercial use. Internal business use, paid services, resale and commercial integration require [prior written permission](https://github.com/Yang-Jiashu/OpenCoconut/issues/new?template=licensing.yml). Fees or revenue sharing are negotiated separately. Earlier releases under [MIT](https://github.com/Yang-Jiashu/OpenCoconut/blob/v0.3.0/LICENSE) retain their original terms.

OpenCoconut is an independent project with no affiliation to Overleaf.
