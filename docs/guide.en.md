# OpenCoconut user guide

[Project home](../README.en.md) · [简体中文](guide.md) · **English** · [Contributing](../CONTRIBUTING.md)

**Write LaTeX locally and see the compiled PDF as you edit.** Import an existing project or start from an official conference kit. The editor runs on macOS, Windows and Linux. The interface is in Simplified Chinese. Editing and compiling work without an account. AI assistance is optional.

[Quick start](#quick-start) · [Build performance](#build-performance) · [Conference templates](#conference-templates) · [Project files](#project-files) · [Editing](#editing) · [Project tools](#project-tools) · [Writing skills](#writing-skills) · [Troubleshooting](#troubleshooting)

![The project tree, LaTeX editor and compiled PDF in OpenCoconut](editor.png)

## Quick start

Install [Python 3.9 or newer](https://www.python.org/downloads/). The first launch requires internet access. [Download the source ZIP](https://github.com/Yang-Jiashu/OpenCoconut/archive/refs/heads/main.zip) and extract it to a writable folder, or clone the repository.

```sh
git clone https://github.com/Yang-Jiashu/OpenCoconut.git
cd OpenCoconut
```

| System | Automatic engine installation | Launch from the project folder |
| --- | --- | --- |
| macOS | Apple Silicon and Intel | Double-click `启动.command` or use `sh start.sh` for browser mode |
| Windows | x64 | Double-click `start.bat` or run `py -3 -X utf8 run.py` in PowerShell |
| Linux | x86_64 and ARM64 | Run `sh start.sh` |

**macOS window.** On macOS 12 or later with Swift command line tools, double-click `启动.command` to build and open a separate window. If the tools are unavailable, the launcher opens your browser. To build the app separately, run `sh desktop/macos/build.sh` from the repository root and keep `OpenCoconut.app` alongside `run.py`.

**Browser mode.** Keep the terminal open. If the page does not open automatically, copy the local URL printed in the terminal. Press **Ctrl+C** to stop.

The launcher downloads missing CodeMirror, PDF.js and [Tectonic](https://github.com/tectonic-typesetting/tectonic/releases/tag/tectonic%400.17.0) packages from npm and GitHub, verifies their hashes and installs them in `vendor/`. An existing `tectonic` on your PATH also works. Try **新建项目** (New project) → **空白文档** (Blank document). Tectonic may download additional TeX packages as needed.

At startup, Tectonic compiles a built-in sample in a temporary directory to cache common text, heading and math fonts. It may download missing dependencies. The background task does not read manuscripts. If it fails, you can still open the editor. Set `OPENCOCONUT_PREWARM=0` to skip this step. Running `python3 run.py --setup-only` waits up to 60 seconds for the sample to finish.

## Build performance

Across 21 local edits to a [20-page test paper](../tools/benchmark.tex) on an Apple M5, the median time from clicking **编译** to seeing the updated first page of the full PDF was **371 ms**. See the [benchmark method and Overleaf test link](overleaf.md).

### Continuous typing

With auto-build enabled, unambiguous text edits on visible pages reuse PDF glyphs, baselines and column widths. The browser reflows up to five lines on a tinted surface. Supported formulas are typeset locally with optional KaTeX. The launcher tries to install KaTeX on first use and falls back to TeX if unavailable. Multi-paragraph edits, ambiguous positions, overflow and custom macros may require the full build. Downloads always use the last successful PDF. If a plain-text edit cannot be placed reliably, the preview shows a labeled local draft. The voice panel shows a read-only diff while the complete trial runs. Confirmation is available only after validation.

In Chromium on an Apple Silicon Mac, we warmed up the first page, then inserted and deleted text through CodeMirror. We checked for a visible preview after two animation frames, waited 35 ms and repeated. The timing includes browser scheduling. Backspaces that restored the original text required no new preview and are excluded from the latency samples.

| Operation | Edits | Preview samples | Median | P95 |
| --- | ---: | ---: | ---: | ---: |
| Llama 3 title, 93 pages | 112 | 108 | 30.4 ms | 31.4 ms |
| InstantGS abstract, 16 pages | 40 | 36 | 31.1 ms | 31.5 ms |
| InstantGS inline math | 36 | 36 | 31.0 ms | 31.8 ms |

No sampled frame went blank and no full build started during these typing bursts. Three separate Llama 3 title edits produced median times of 33.3 ms for a local preview, 1.67 s for the TeX first-page proof and 6.86 s for the full build with the first page painted. Results depend on the document, fonts and hardware. These tests cover OpenCoconut only.

### Navigation

Open **文件大纲** below the file tree to jump between sections in the current file. After a successful full build, **定位 PDF** jumps from the editor to the output. Double-click the PDF to return to source, or drag to select text for AI assistance. SyncTeX positions are approximate, especially for figures, math, macros and bibliographies. The index loads on demand and is limited to editable project files, including author-supplied `.bbl` files.

### Repeated body edits

Open **项目工具 → 本机加速** for the hardware profile and process-wide input plan counters. The editor caches instructions to create directories, write files and link sources. New or deleted paths change the plan. Every execution uses fresh data. A plan hit can still require multiple TeX passes.

macOS, Linux and Windows schedule previews according to CPU and memory limits. macOS can use Apple Accelerate to split color and alpha channels of transparent PNGs. Other systems use a portable path. Set `OPENCOCONUT_GRAPH=0` before launch to disable input plans or `OPENCOCONUT_ACCELERATE=0` to disable native PNG processing.

On macOS and Linux with pipe support and enough resources, OpenCoconut can typeset the main file up to the previous edit. The device-specific limit ranges from 64 to 512 KiB. Eligible projects have stable auxiliary files and at least 16 KiB of TeX sources, with or without BibTeX. During rapid editing on higher-capacity machines, the next pass can prepare its input tree and prefix during the current pass. After a longer pause, preparation waits until the current build ends.

Reuse requires matching source bytes, other inputs, temporary overrides and all auxiliary files. Earlier edits or changes to references or figures may require a regular build. An ordinary standby engine uses extra CPU and memory and expires after 20 idle seconds. Native snapshots can stay active longer. Set `OPENCOCONUT_PREAMBLE=0` before launch to disable it. Windows uses regular incremental builds. Faster lossless compression can slightly increase PDF size on projects with large images. Shift-click the build button to bypass these optimizations.

Spoken confirmation requests a build immediately. With auto-build enabled, clicking to accept a suggestion, pasting, inserting a figure or a citation from the search dialog, and replacing all matches schedule a build after about 16 ms. Continuous typing still waits for a pause.

**Measurements by edit location** on Apple M5, Chromium 149 and Tectonic 0.17.0. We alternated builds against `c801eef` in runs of seven edits with cached packages. Times are medians from the build click until the edited page of the new full PDF paints. The script verified the displayed revision after every edit. Import, the first build and the pause before each edit are excluded. [Raw timings](benchmarks/replay-latency.csv)

| Location | Pause | Edits per version | c801eef | This version |
| --- | ---: | ---: | ---: | ---: |
| Expanded 20-page benchmark, page 18 | 1.2 s | 14 | 415 ms | 237 ms |
| 26-page Gemma 3 demo, first page | None | 28 | 1,006.5 ms | 1,000 ms |
| Same Gemma 3 demo, first page | 1.2 s | 28 | 785.5 ms | 903.5 ms |

Later edits to this document without BibTeX can reuse a longer source prefix. The first-page edit still requires processing the following pages. The paused Gemma 3 case had a higher median, so these runs show no consistent speedup on that report. Reproduce the first row with `python3 tools/benchmark_ui.py --body-page 18 --pause-ms 1200`.

**Time to display the first page of the new full PDF**. The previous comparison measured `1e54b07` against `c801eef` on an Apple M5, Chromium 149 and Tectonic 0.17.0 with cached packages. Each cell reports the median of 21 edits across three runs of seven. [Measurements in CSV](benchmarks/edit-latency.csv)

| Operation | Before | After |
| --- | ---: | ---: |
| 20-page benchmark, automatic build on acceptance | 586 ms | 389 ms |
| 26-page Gemma 3 demo, automatic build on acceptance | 1,475 ms | 959 ms |
| Same 26-page report, consecutive manual builds | 1,475 ms | 1,042 ms |
| Same 26-page report, manual builds with a 1.2 s pause before each edit | 787 ms | 753 ms |
| 20-page benchmark, consecutive manual builds | 356 ms | 356 ms |

Automatic timing starts at a simulated voice edit and includes the save and scheduling delay. No model is called. Manual timing starts at the build click. Both timers stop after the first page of the new full PDF paints. The script then checks the revision text. There is no added pause except where shown. Imports, first builds and pre-edit pauses are excluded. Individual runs vary. One consecutive manual build of the 26-page report still took 1,720 ms after optimization.

Install Playwright and Chromium. The tool uses a temporary copy. Use `--auto` to simulate applying a voice suggestion or `--replace-one` to time a single Replace click. Both wait for the target page of the updated full PDF to paint. Omit both for manual builds. For a trusted archive, set `--before` to unique first-page prose in the main source.

```sh
python3 tools/benchmark_ui.py --auto
python3 tools/benchmark_ui.py --replace-one --body-page 3
python3 tools/benchmark_ui.py --archive Gemma3-Report.zip --before "We present the newest" --auto --pause-ms 0
```

### Previous build measurements

These timings cover [c221ade](https://github.com/Yang-Jiashu/OpenCoconut/commit/c221ade) before the live text preview was introduced.

We edited each title three times in Chromium on the same Apple Silicon Mac after the first build. Each edit started after the previous first page had finished painting. These medians include autosave, the typing delay, compilation, local transfer and rendering. The baseline is [bef82ac](https://github.com/Yang-Jiashu/OpenCoconut/commit/bef82ac).

| Document | Previous first-page update | Quick preview | Full build with first page rendered |
| --- | ---: | ---: | ---: |
| [InstantGS](https://arxiv.org/abs/2612.29510) · 16 pages | 2.08 s | 0.85 s | 1.88 s |
| [Llama 3](https://arxiv.org/abs/2407.21783) · 93 pages | 12.34 s | 1.63 s | 6.28 s |

Opening a large or multi-file manuscript can show the first page early. Both manual and automatic builds support this preview. On subsequent edits to documents of 12 pages or more, the preview covers the page at the center of the viewport if it falls in the first third and within pages 1–12. One extra Tectonic process uses locally cached packages with a 2.8-second timeout. Strict mode, missing packages, timeouts or resource constraints leave the full build in control.

**References and pagination can change after the preview.** Downloads always use the last successful full PDF. The browser downsamples supported bitmaps over 32 megapixels together with their transparency masks in a display copy, with a 16 MiB cache. Original images, vectors and downloads stay intact.

### Incremental page builds

On macOS or Linux with standby TeX support, run this once using the Python interpreter that starts OpenCoconut, then restart the app. The installer keeps the optional dependencies under `vendor`.

```sh
python3 tools/setup_page_engine.py
```

For cross-page edits, follow the [native build instructions](../tools/native_build/README.md), run `python3 tools/setup_native_engine.py` and restart. The app detects the optional binary automatically.

Opening a source file can start an isolated XeTeX worker. Eligible large projects can prepare up to four workers during the final pass of the first build. macOS and Linux check memory pressure at launch and before replenishing workers. Single-use workers expire after 20 idle seconds. One group of native checkpoints can remain for up to 30 idle minutes. A file switch can target a chapter the worker has yet to read. Eligible projects have at least 12 pages, at least 16 KiB of TeX sources and a clear SyncTeX location. Edits can change up to five adjacent lines of plain text or one line of an existing simple formula, preserving source line counts.

- **Native engine** workers can wait just before reading the selected chapter. They follow reflow for up to six pages starting at the first affected page, stopping when the page-builder fingerprint matches and at least one later page remains. Unresolved reflow falls back to a regular build.
- **Stock engine** workers support single-page edits on the first 24 pages with at least two later pages remaining. They typeset the next page to check that it stays unchanged.

Both paths check source positions, auxiliary file prefixes and PDF navigation before merging into a complete PDF. Trial results stay private until confirmation. A page fingerprint cannot capture all TeX state, including arbitrary macro side effects. Shift-click Compile for a full run before submission. Set `OPENCOCONUT_NATIVE=0` to disable the native binary or `OPENCOCONUT_PAGE_ENGINE=0` to disable both page optimizations.

### Measuring edits with no matching PDF

The offline workers run in isolated copies and can handle a new edit or voice trial. If an input or cross-reference changes unexpectedly, the editor falls back to normal typesetting. The title-page preview can skip expensive package features. For supported NiceTabular grids, a lighter pass prepares references. The final pass keeps PGF positioning and transforms and skips unused cell anchors. Set `OPENCOCONUT_GRID=0` to disable that final-pass optimization.

Run this on your own source ZIP. Replace the filename and all three snippets. The first snippet must occur once. The tool tests two different changes, one as a trial and one as a manual edit, and rejects PDF reuse. Timings exclude model latency, file import and PDF display. Setup and the default two-second idle interval are reported separately. Use `--pause 0` to edit immediately.

```sh
python3 tools/benchmark_edits.py paper.zip --edit main.tex 'original text' 'trial text' 'manual text'
```

The `incremental_page` field identifies the first replaced page. Zero means a normal build. The `native_cut` flag indicates a successful engine-level stop. The values `full_ms` and `validation_ms` measure a complete PDF build and a trial respectively. Local previews do not count. Compare first builds, immediate edits and edits after idle time separately.

### Immediate edits in the Mac app

An isolated copy of the installed OpenCoconut.app ran the 93-page [Llama 3 report](https://arxiv.org/abs/2407.21783) in WKWebView on an Apple M5 with 16 GiB and macOS 26.3.1. Three consecutive runs each used a fresh project with installed TeX packages. Times are in milliseconds. The prior measurements used the same machine and workflow at a different system load. [Current measurements](benchmarks/xetex-persistence-93p.csv) · [Previous measurements](benchmarks/xetex-snapshots-93p.csv)

| Action | Median at fe1889b | Current median | Current range | Median including file switch |
| --- | ---: | ---: | ---: | ---: |
| Open to the first page of the full PDF | 6,479 | 6,066 | 5,733–6,166 | — |
| Change a coefficient on page 8 | 525 | 505 | 498–535 | 533 |
| Rewrite two lines on page 1 | 492 | 377 | 377–444 | 399 |
| Move text back from page 2 by shortening a paragraph | 680 | 518 | 517–573 | 552 |
| Return to page 8 for three more coefficient changes per run | 456 | 445 | 438–481 | 488 |

Opening excludes app startup and ZIP import. Each operation positions the viewport and switches files, even when returning to the same file. The timer starts at text replacement as soon as the editor unlocks. It includes saving, automatic compilation, transfer and painting. Timing ends one frame after the target canvases of the new full PDF are ready, including both pages for reflow. Gaps between operations were 0–1 ms. Continuous single-character typing has a separate debounce.

All 18 edits took over 300 ms with a median of 473.5 ms. Both `snapshot_run` and `delta_depth` advanced from 1 to 6 in each run. The file grew by 40,876–66,258 bytes per edit. The viewer still receives a full PDF. macOS reported memory pressure warnings at the start of all three runs.

A [separate test](benchmarks/xetex-pause-93p.csv) paused for 82 seconds after the first edit. The next edit took 535 ms to display, or 640 ms including the file switch. The checkpoint counter advanced from 1 to 2. After six edits the app quit and reopened the same project. The restored PDF appeared in 1,630 ms and matched the final PDF byte for byte. To reproduce, supply at least two `--edit` arguments and add `--pause-after-first 82 --reopen` to the example below.

A [fifth run](benchmarks/xetex-restart-edit-93p.csv) used `--reopen-after 1` to quit after the first formula edit. The app restored the PDF in 1,635 ms. Immediately switching files and changing the paragraph took 904 ms from the edit, followed by 647 ms for the cross-page edit. The process checkpoint count restarted at one while PDF delta depth continued from one to two. An attempt with a hidden window aborted before any measurements.

After timing, all 35 PDFs across the five runs matched the corresponding independent full builds on all 3,255 pages for dimensions, words and positions, links, outlines, named destinations and pixels at 72 DPI.

### Engine snapshots and incremental PDF writes

Rebuild the [native engine](../tools/native_build/README.md) on macOS or Linux. For eligible multi-file projects a private process retains copy-on-write XeTeX checkpoints for up to 30 idle minutes. Memory pressure, a date change or stale inputs can end that session sooner. A fresh build computes references and typesets the entire document. Supported templates can process images and references concurrently.

Reopening an unchanged managed project on the same day can restore the full PDF, SyncTeX map, page boundaries and auxiliary files while a new engine prepares in the background. Process memory stays in RAM. A failed environment, engine or project check triggers compilation. Local records contain paper data and live under `checkpoints` in the app state directory, outside project ZIPs. Writes prune records older than 24 hours and retain at most four records totaling 128 MiB. Set `OPENCOCONUT_DISK_CHECKPOINT=0` to disable reads and writes. Quit the app and remove that directory to clear existing records.

Publishing requires checks of page boundaries, source mappings, auxiliary files and navigation. On supported PDFs, a private clone receives new page objects, fonts and cross-reference data. Replaced page content streams are cleared. The writer falls back to a full rewrite after 12 updates, for additions over 1 MiB, for files over 32 MiB or for incompatible structures. For redaction, rebuild from sanitized source to avoid retaining historical objects.

Set `OPENCOCONUT_SNAPSHOT=0` to disable process snapshots or `OPENCOCONUT_PDF_DELTA=0` to disable incremental writes. Windows retains normal builds and applicable table and visible-page optimizations. Other systems and chips were not timed in these runs.

Keep the window visible. This example measures the first formula edit. Repeat `--edit` for subsequent changes and use `1:2` for reflow. Add `--copy-vendor` to copy the installed dependencies to a new path, which may trigger additional operating system checks.

```sh
python3 tools/benchmark_macos.py paper.zip --pages 93 --capture run1 \
  --edit pretraining/model_architecture.tex '= A C^\alpha.' '= D C^\alpha.' 8 '= DC'
```

### Earlier Chromium measurements at 01458e2 and 7fc617e

We used disposable copies of the 93-page [Llama 3 report](https://arxiv.org/abs/2407.21783) on an Apple M5 with 16 GiB of RAM and Chromium 149. Each version used its own native engine. Each column reports medians in milliseconds over three runs with fresh projects and cached TeX packages. [Individual timings](benchmarks/xetex-zero-wait-93p.csv)

| Action | Auto at 01458e2 | Auto at 7fc617e | Immediate click at 7fc617e |
| --- | ---: | ---: | ---: |
| Open project to first page of the full PDF | 12,808 | 9,133 | 9,019 |
| Change a coefficient on page 8 | 6,457 | 640 | 535 |
| Rewrite two lines on page 1 | 6,452 | 756 | 602 |
| Shorten a paragraph so text flows back from page 2 | 1,891 | 1,265 | 1,220 |

Opening excludes ZIP import and browser startup. Changes accumulate. The test positions the viewport, switches source files and writes as soon as the editor unlocks. It never waits for the worker. Timing starts at text replacement and includes scheduling, saving, the request and drawing. The test requires the new full document and waits one more frame after its visible target canvases are ready. Reflow requires both pages. After each measurement the test downloads and checks the PDF before the next switch. Background preparation can overlap these checks. The CSV also reports time from the file switch. Both of the first two edits triggered full builds on the older version.

In one extended automatic run, three further edits back at the formula took 1,586, 1,253 and 1,256 ms. A first build still spends time on large tables and references. For supported templates, estimating label widths saves a draft pass. TeX resolves page numbers and references in the final typesetting run.

Install Python Playwright, Chromium and PyMuPDF. Adapt each `--edit` to your archive with a filename, unique original snippet, replacement, page number or adjacent pair such as `1:2`, and a new visible text marker on the first target page. Omit `--auto` to click immediately. Use `--capture NEW_DIR` to keep complete PDFs.

```sh
python3 tools/benchmark_edit_display.py paper.zip --pages 93 --auto \
  --edit pretraining/model_architecture.tex '= A C^\alpha.' '= D C^\alpha.' 8 '= DC'
```

Use `python3 tools/verify_edit_pdfs.py FULL_DIR INCREMENTAL_DIR --pages 93` to compare text positions, rendered pixels, links and outlines for the same edits. [Earlier backend measurements](benchmarks/xetex-kernel-93p.csv) include trials after a two-second pause and exclude PDF display.

### Local compiler timings

We imported three arXiv source archives on Apple Silicon running macOS 26.3.1, Python 3.9.6 and Tectonic 0.17.0. These are individual local compiler calls with TeX packages already available. They exclude typing delays, HTTP and browser rendering. Hardware, fonts, packages and figures affect the results.

| Report | Files | Local pages | First build | Title edit | Unchanged PDF reuse |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Llama 3](https://arxiv.org/abs/2407.21783v3) | 157 | 93 | 17.09 s | 6.01 s | 9 ms |
| [GPT-4](https://arxiv.org/abs/2303.08774v6) | 25 | 100 | 4.98 s | 3.25 s | 2 ms |
| [DeepSeek-V3](https://arxiv.org/abs/2412.19437v2) | 24 | 53 | 4.85 s | 3.35 s | 2 ms |

- **Image cache.** For supported RGB and RGBA PNG files of at least one megapixel with an explicit display width, the compiler reuses lossless image objects in a temporary directory. It caches up to 32 images within 16 MiB and checks for replacements on every build. Sources stay untouched.
- **Bibliographies.** When a supplied `.bbl` matches the previous BibTeX output byte for byte, the compiler can try one pass. It accepts the result only if all regenerated auxiliary files, including the bibliography and cross-references, are unchanged. Otherwise normal multi-pass compilation continues. If compatibility mode reads the supplied `.bbl` directly, a preloaded pass may also be reused after checking the unchanged bibliography, other inputs and auxiliary files.
- **Large images.** Two transparent PNGs in Llama 3 contain over 100 million pixels combined. Reusing losslessly encoded image objects reduced median warm build time from 12.02 to 6.02 seconds. Median peak Tectonic RSS fell from about 938 to 273 MiB over three trials per mode. Initial image preparation took about 1.9 seconds. After edits, text and 72 dpi renders matched a full rebuild with the same compatibility settings on all 246 pages across the three reports.
- **Editing.** Saving new content cancels obsolete builds for the same project. Changes to labels, contents or bibliography trigger normal multi-pass compilation. Visible PDF pages get priority, with nearby pages prepared in the direction of scrolling. A labeled previous frame stays visible during updates and zoom changes. Only nearby file tree rows are mounted.
- **Build dependencies.** After a successful full build, OpenCoconut records the files read by Tectonic. Within the same clock minute, undo, redo or a change to an unused `.tex` file may restore the complete PDF and matching SyncTeX map. File additions, deletions, renames and changes to figures, bibliographies or styles trigger new checks. Original mode skips revision replay.
- **Cache limits.** Regular builds and recent revisions share four slots. Temporary PDFs share a 96 MiB budget with a 32 MiB per-file limit. Auxiliary files and lossless image objects each have a 16 MiB total budget. A separate slot can hold one pending trial with up to 32 MiB of PDF and 16 MiB of auxiliary files. The browser keeps up to three reduced page snapshots. Restoration requires matching project files and the same PDF identifier. Reopening across a clock-minute boundary triggers a background recheck. The in-memory server cache is released on shutdown. Disk records follow the retention rules above.

**Measured on an Apple M5.** We alternated six title edits per version of the editor using the [16-page InstantGS source](https://arxiv.org/abs/2612.29510), then checked the revised title in each PDF. Reusing the `.brf` file reduced warm builds from two TeX passes to one. The median fell from 1,660 ms on [da37e70](https://github.com/Yang-Jiashu/OpenCoconut/commit/da37e70) to 1,004 ms. All six undo and six redo operations hit the revision cache, with a median of 7.8 ms. Times cover the backend through complete PDF export and exclude saves, HTTP and painting. New inputs, expired or evicted entries and uncertain dependencies require fresh builds.

### Import and benchmark arXiv reports

Download **TeX Source** from the paper page. Drop the `.tar.gz`, `.tgz` or ZIP onto the home page. Only open trusted projects. Benchmarks edit a temporary copy and remove it on exit. Run twice to allow for package downloads. Substitute `py -3` for `python3` on Windows.

```sh
python3 -X utf8 tools/benchmark.py --archive "2407.21783.tar.gz" --runs 3
python3 -X utf8 tools/benchmark.py --archive "2612.29510.tar.gz" --runs 6 --replay
python3 -X utf8 tools/benchmark.py --pages 20 --runs 7 --replay
```

The first command needs a literal `\title{...}` at the beginning of a line in the main file. Replace the filename with your local archive path. The second command generates a multi-file paper.

**Compatibility mode** recognizes some source archives with a matching `.bbl`. If the declared bibliography databases are absent, the compiler can use the supplied bibliography. Adaptations for specific pdfTeX spacing options, fonts, Chinese text and bundled PDF alternatives to EPS figures apply to a temporary input tree. Click **兼容排版** in the preview toolbar to inspect the changes or select **原始模式** for the original instructions. Project and exported sources stay intact. Fonts, pagination and figures may differ from the published arXiv PDF. Adding citations still requires the appropriate databases.

Hold **Shift** and click **编译** to bypass build and image caches in the current mode. Before submitting, check references, equations, figures and page limits.

## Conference templates

Open **顶会模板与 CFP** to search by conference, year or field. **投稿要求** shows a summary of submission rules and when they were checked.

1. Follow the official template link for the correct edition and track. Download the LaTeX kit from the organizer or the linked repository.
2. Choose **导入已下载的模板 ZIP** to import the downloaded ZIP, or drag the extracted project folder onto the home page. For a style-only package, use **上传** (Upload) in an existing project.
3. Check the main file, review mode and anonymity settings. Compile the sample before adding your manuscript.

As of December 28, 2026, [ICCV 2027 has published its CFP](https://iccv.thecvf.com/Conferences/2027/CallForPapers). The 2027 template is still pending. The ICCV 2025 kit is listed separately for reference. We imported the ICCV 2025 and CVPR 2027 official ZIPs on macOS and compiled both samples to five-page PDFs.

<!-- venues:begin -->

| Conference | Call for papers | Template or author kit | Checked |
| --- | --- | --- | --- |
| ICCV 2027 | [CFP](https://iccv.thecvf.com/Conferences/2027/CallForPapers) | Pending | 2026-12-28 |
| CVPR 2027 | [CFP](https://cvpr.thecvf.com/Conferences/2027/CallForPapers) | [LaTeX ZIP](https://media.eventhosts.cc/Conferences/CVPR2027/author-kit-CVPR2027-v1-latex.zip) | 2026-12-28 |
| ECCV 2026 | [CFP](https://eccv.ecva.net/Conferences/2026/CallForPapers) | [Template](https://github.com/paolo-favaro/paper-template) | 2026-12-28 |
| ACL 2027 | [CFP](https://2027.aclweb.org/calls/main/) | [Template](https://github.com/acl-org/acl-style-files) | 2026-12-28 |
| AAAI 2027 | [CFP](https://aaai.org/conference/aaai/aaai-27/main-technical-track-call/) | [Template](https://aaai.org/authorkit27/) | 2026-12-28 |
| ICLR 2027 | [CFP](https://iclr.cc/Conferences/2027/CallForPapers) | [LaTeX ZIP](https://media.iclr.cc/Conferences/ICLR2027/iclr-2027-style-files.zip) | 2026-12-28 |
| ICML 2027 | [CFP](https://icml.cc/Conferences/2027/CallForPapers) | [LaTeX ZIP](https://media.icml.cc/Conferences/ICML2027/styles/icml2027.zip) | 2026-12-28 |
| KDD 2027 | [CFP](https://kdd2027.kdd.org/research-track-call-for-papers/) | [Template](https://www.overleaf.com/latex/templates/association-for-computing-machinery-acm-sig-proceedings-template/bmvfhcdnxfty) | 2026-12-28 |
| SIGGRAPH 2027 | [CFP](https://s2027.siggraph.org/program/technical-papers/) | [Template](https://www.siggraph.org/preparing-your-content/author-instructions/) | 2026-12-28 |
| EMNLP 2026 | [CFP](https://2026.emnlp.org/calls/main_conference_papers/) | [Template](https://github.com/acl-org/acl-style-files) | 2026-12-28 |
| NeurIPS 2026 | [CFP](https://neurips.cc/Conferences/2026/CallForPapers) | [LaTeX ZIP](https://media.neurips.cc/Conferences/NeurIPS2026/Formatting_Instructions_For_NeurIPS_2026.zip) | 2026-12-28 |
| ICCV 2025 (archive) | [CFP](https://iccv.thecvf.com/Conferences/2025/CallForPapers) | [LaTeX ZIP](https://media.eventhosts.cc/Conferences/ICCV2025/ICCV2025-Author-Kit-Feb.zip) | 2026-12-28 |

<!-- venues:end -->

<details>
<summary>Browse the conference directory</summary>

![Conference directory with year and field filters](conferences.png)

</details>

The community maintains these records by edition. Check the official site before submitting. **通用起稿** offers four general starters for early drafts. Switch to the official style for submission.

## Project files

| Action | What happens |
| --- | --- |
| Drop an Overleaf ZIP, arXiv `.tar.gz` or `.tgz`, folder or single `.tex` file onto the home page | The default import folder is `~/OpenCoconut Projects/`. Name collisions create separate copies. |
| Choose **导入项目 → 直接打开本地主文件** (Open local main file) | **Edits are saved to the original directory.** Useful for existing Git checkouts. |
| Drop files onto a folder in the tree or use **上传** | Add class files, bibliography databases, style files, fonts and figures. Existing files are protected against accidental overwrite. |
| Choose **项目工具 → 导出 ZIP** or click **下载 PDF** in the PDF toolbar | Export the visible source files or download the most recent successful build. |

The tree starts at the main file's directory. Keep the main file at the project root when possible. Click the coconut icon to return to the project library. Search, pin, rename or archive projects without moving the source directory. Deleted files can be restored from the project trash.

The editor accepts UTF-8 text up to 8 MiB per file. File and project archive uploads are limited to 256 MiB, or 128 MiB through the figure dialog. ZIPs must be unencrypted and use Store or Deflate compression. Extraction is limited to 1 GiB and 10,000 entries. Hidden files, symlinks and trash are excluded from ZIP exports.

## Editing

- Press `/` on the home page to search projects. Use ↑ and ↓ across pages and Enter to open. In the editor, `Cmd / Ctrl + P` shows recent files. Type a name or path to filter them. To print, download the PDF first.
- Select **↩ 返回** to go back after a search. The editor keeps undo and redo histories for up to six recently edited files in this project, subject to a memory limit. Changes to the file on disk invalidate its cached history. Use version history after leaving a project.
- Drag a divider to resize panes or double-click to reset it. Hide any pane using the toolbar. Page zoom runs from 70% to 150% and the PDF has separate zoom controls.
- Autosave runs about 120 ms after typing stops or every 1.2 seconds during sustained typing. Auto-compile is scheduled after a 200–420 ms pause in typing or about 16 ms after a replacement, comment toggle or formatting action. Turning off auto-compile keeps autosave on. A failed build leaves the last good PDF visible along with the error log.
- Type `\cite{` or `\citep{` for bibliography keys, or `\ref{` or `\eqref{` for labels. Use ↑ and ↓ to choose, Enter or Tab to insert, Esc to dismiss and Ctrl+Space to reopen suggestions.
- Click **引用** to search BibTeX by author, title, year or key. Use the arrow keys and Enter to insert a citation. The search covers up to 24 files, about 4.2 million characters and 5,000 entries. When editing a `.bib` file, search includes unsaved changes and is read-only.
- Local syntax checks mark common mismatched braces, math delimiters and environments in red in the active `.tex` file. Click **语法提示** in the footer to cycle through the marked lines. Compile to check the full document.
- Click a recognized error location to jump to the line. **AI 修复建议** previews the error and up to three lines of source. Review the excerpt before sending and approve any replacement separately.
- Only nearby PDF pages are rendered. To add a figure, choose **插图** or drop a PDF, PNG or JPEG. Select a page, crop and set its width. The generated `\includegraphics` references the source file to preserve vector content. Cropping does not redact the source.

| Action | macOS | Windows / Linux |
| --- | --- | --- |
| Compile now | ⌘ Enter | Ctrl Enter |
| Force a full rebuild | ⌘ Shift Enter | Ctrl Shift Enter |
| Quick open | ⌘ P | Ctrl P |
| Search paper | ⌘ Shift F | Ctrl Shift F |
| Find and replace | ⌘ F | Ctrl F |
| Toggle comment | ⌘ / | Ctrl / |
| Bold or italic | ⌘ B or ⌘ I | Ctrl B or Ctrl I |
| Undo | ⌘ Z | Ctrl Z |

## Project tools

Open **项目工具** in the editor header to access these features.

### Word and page counts

Choose **篇幅与字数统计** or click the current file's estimate in the footer. The project estimate starts at the main file and follows static `\input`, `\include` and `\subfile` paths once each. It includes unsaved edits, headings and captions. Each CJK character counts as one unit. Other words and numbers count individually.

The estimate skips the preamble, comments, math, verbatim blocks, labels and citation keys. Macros are not expanded. Dynamic paths and file or size limits can leave the count incomplete. The page count, when available, comes from the last successful PDF and may predate your edits.

### History and reviews

Open **项目工具 → 历史版本与回滚**. Under **当前文件**, filter by name, author or edit source. Keep a named revision, rename it or release it for rotation. View the full text or compare the selected version with another revision or the current file. Green marks additions and red marks deletions. **回滚到此版本** saves the previous file before restoring and rebuilding. **撤销上次回滚** works across restarts while the backup is available and the file has no later edits.

Under **项目快照**, save a project checkpoint before major changes. It includes sources, references and figures, skipping hidden files and the generated main PDF. Review the affected paths. Later additions are kept unless you opt to remove them. Stop sharing before restoring a project. Restoration creates a backup, ends the voice session and rebuilds. Choose **查看回滚前快照** to review and restore that backup.

File history and reviews follow renames in the file tree. Project snapshots preserve the original paths. File history holds up to 320 entries per project, including 80 pinned entries, and 96 MiB compressed. Project snapshots have separate limits of 40 named checkpoints, 10 rolling backups, 4,096 files per snapshot, 256 MiB per file and 512 MiB of deduplicated named content. Back up the hidden `.opencoconut/` directory separately when moving a project. ZIP exports and built-in GitHub sync omit this directory.

Select a passage or place the cursor on a line and open **批注与修订**. Enter a display name in **署名**, choose **添加批注** for a comment or **提出修订** for a replacement, then click **提交**. Names are self-reported. The owner can mark comments resolved (**标为已解决**) and accept (**接受**) or reject (**拒绝**) suggestions. A suggestion changes the source only when accepted.

### Share one file

Sharing is off by default. Open a `.tex` or `.bib` file and choose **邀请协作 → 共享当前文件 → 复制链接**. Give the complete URL, including its `#` fragment, only to trusted collaborators. **Anyone with the link and access to the guest port can read and directly edit the shared file.** Guest edits autosave. Guests can also comment and suggest changes. Their access is limited to this file.

On the same computer, open the link in a browser. For another computer, use only a trusted [SSH tunnel](https://man.openbsd.org/ssh.1#L) to the **协作端口** (guest port). Keep the main editor port private. On the guest computer, replace both instances of `49152` with the displayed guest port and `user@host` with your authorized SSH account on the editor computer.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:49152:127.0.0.1:49152 user@host
```

Open the original link while the tunnel is running. Press Ctrl+C to close the tunnel. Closing the sharing dialog leaves sharing active. The link expires after eight hours, when the server exits or when the owner clicks **停止共享**. Replacing the file outside the editor also ends sharing.

Editors check for saved changes about every two seconds. Concurrent edits may require a manual merge. Click **对比并合并** to see the disk version on the left and your local draft on the right. Use **复制本地草稿** to copy your draft and paste it somewhere safe. Merge the changes on the right or choose **填入磁盘版本** to fill it with the disk version. Only **保存合并结果** writes the result to disk.

### Zotero Desktop

Keep Zotero Desktop running on the same computer. Under **Settings → Advanced**, enable [Allow other applications on this computer to communicate with Zotero](https://www.zotero.org/support/dev/web_api/v3/local_api).

Open **Zotero 文献同步** and choose a target such as `references.bib`. Search your personal library by title, author or year with **检索**. Check items on the current page, click **预览勾选文献**, review the BibTeX and click **确认写入**. Keys use `zotero_` plus the item ID. **刷新已关联文献** previews updates and skips manually edited entries. OpenCoconut reads local bibliographic metadata, leaves notes and attachments out and makes no changes to Zotero.

### GitHub sync

Use an existing, trusted Git clone with a GitHub `origin` and the main `.tex` file at its root. Install Git and authenticate with [`gh auth login`](https://cli.github.com/manual/gh_auth_login) or a system credential helper. Sync uses HTTPS even for SSH origins. Choose **导入项目 → 直接打开本地主文件** on the home page to edit the clone directly.

**GitHub 双向同步** shows local status first. Click **检查远端差异** to fetch changes for the matching branch.

- To upload, select files, enter a commit message and click **提交并推送**. Check the destination, file list and message for confidential information before confirming. If a push fails, the commit may remain locally. Check the remote before using **推送已有提交**.
- If the remote is ahead and the working tree is clean, choose **拉取并快进** and confirm the fast-forward. Use Git outside the editor for staged changes, diverged branches or conflicts.

## Writing skills

Open **模型设置** on the home screen, in project tools or in the assistant. The selected model handles all writing skills, questions and error fixes across projects. The initial setting preserves the Codex CLI option.

| Service | Configuration |
| --- | --- |
| [Ollama](https://docs.ollama.com/api/chat) | Start Ollama locally. Keep `http://127.0.0.1:11434` and enter the name of an installed local model. The default local server needs no key. |
| [DeepSeek](https://api-docs.deepseek.com/) or [OpenAI](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) | Choose the service. Enter a Chat Completions model ID and your own API key. |
| Custom OpenAI-compatible endpoint | Enter a base URL, model ID and an optional key. The app appends `/chat/completions`. Remote endpoints require HTTPS. |
| [Codex CLI](https://developers.openai.com/codex/cli/) | Install and sign in. Leave the model field empty to use its default. |

Select text in the source or the PDF and click **✦ Skills**. Choose polishing, rewriting, reviewing, LaTeX troubleshooting or a conference checklist. Review the response before clicking **替换选区** (Replace selection). Replacement from the PDF requires a current preview and a unique match in the active source file.

**Sending and credentials.** Saving settings, selecting text and compiling never invoke a model. After confirmation the instructions, excerpt or log and extra request go to the displayed destination. Cloud services may charge for usage. Review confidential text and applicable conference policies first.

To reuse a key after restarting, enter it in model or voice settings, select **在本机记住密钥** and save. The password field stays blank. To remove a saved key, select the same service, check **清除密钥** and save. Without opt-in, manually entered keys are temporary.

OpenCoconut uses macOS Keychain, Windows Credential Manager or Linux Secret Service (requires `secret-tool`). There is no plaintext fallback. Text keys are separate for each provider and base URL and independent of voice keys. You can also save the target first and launch with `OPENCOCONUT_AI_KEY`. Environment keys are never copied automatically to the credential store.

## Codex plugin

The local MCP plugin connects Codex to a running OpenCoconut editor. It uses the editor’s shared selection, review workflow, build queue, PDF viewer and duplex interruption controls. Using the plugin alone requires no microphone or voice API key.

**Install once.** With `python3` and a Codex CLI that supports `codex plugin`, run these commands from the OpenCoconut repository containing `.agents/plugins/marketplace.json`. See the [Codex plugin guide](https://developers.openai.com/codex/plugins/build/).

```sh
codex plugin marketplace add .
codex plugin add opencoconut@opencoconut-local
```

1. Open a paper and select source text or place the insertion cursor. Choose **项目工具 → Codex 插件**, check the excerpt and click **允许 Codex 调用**.
2. In a new Codex chat, try “Use OpenCoconut to polish the shared passage and preserve citations and equations.” Review the diff in OpenCoconut and click **确认应用** to apply.
3. Ask “Use OpenCoconut to compile and show page 2.” To talk at the same time, click **显示语音**, configure a built-in voice service and start a call. Speak over the reply or ask Codex to interrupt it and return to page 1.

**Scope.** Local processes with access to the same user’s grant file can call the tools. Shared text may reach Codex. The plugin sends no microphone audio, page images or voice credentials. Click **共享当前选区或光标** to change the shared target. Sharing again, editing the source or interrupting a reply invalidates earlier edit contexts. The tools provide no direct file writes or general desktop control.

Click **断开 Codex** to keep talking without Codex. Closing the panel also ends the voice call. Only one external client, Codex or CPM-o Desktop, can connect at a time. To uninstall, run `codex plugin remove opencoconut@opencoconut-local`.

**Test the integration.** With Playwright, Chromium and LaTeX set up, run `python3 tests/browser/codex_plugin.py --codex-cli`. It uses an isolated Codex profile, simulated voice events and a real two-page build without calling an online model.

## Voice editing

### Direct calls from the editor

1. Open **模型设置 → 实时语音设置**, choose your provider and enter an API key or a self-hosted endpoint. Voice settings are independent of the text assistant.
2. Open **语音改稿** and check the service and sharing scope. Built-in MiniCPM-o and OpenAI Realtime calls default to automatic mode. Starting a call sends audio to the selected service and allows relevant passages, PDF crops or entire pages to be shared as needed for this call. Charges may apply. Select source or PDF text, or simply name the target.
3. Click **开始对话** and allow microphone access. Try “Shorten this paragraph by one third and keep the equations and citations.”
4. Wait for the suggestion to appear and review the changes. With voice confirmation enabled, say just “确认” (confirm) or “放弃” (discard) in a separate turn. Confirming by voice immediately applies the current call’s suggestion and starts a background build, even with auto-build off. You can keep talking and turning pages.
5. Ask “Did it compile?” or “Show page two.” Say “End call” to turn off the microphone.

To limit sharing, open **自定义权限与模型** before the call. Leave automatic sharing, project passage sharing and protected narration off. Check the current selection. In noisy surroundings, disable voice confirmation and use the buttons. The model can mishear commands and does not verify identity. Manually revised suggestions require button approval.

**返回自动模式** restores the defaults, including on-demand sharing, voice confirmation, undo and automatic local repair trials. The extra text assistant is off by default. Automatic mode is unavailable while Codex is connected or when using CPM-o Desktop. External tools cannot approve suggestions or turn on the editor’s microphone.

### Document excerpts

Select text in the source or PDF and click **保存摘录**. Use **项目工具 → 文档摘录** to link matching quotes from static HTML and export one excerpt as an HTML card and JSON in a ZIP. Paste an `oc:` reference into the home search and press Enter on the original machine. PDF coordinates require the same compiled bytes. Select the original file again for external HTML.

Excerpts are stored in plaintext on this computer, outside the paper. Copying a reference does not send the excerpt anywhere. Deleting an excerpt makes its reference invalid and leaves exported copies intact.

### Ask from source or PDF

After a successful build, click **截图** in the PDF toolbar. Choose a physical page to copy or save as PNG. This works offline without microphone or screen recording access. The screenshot contains only the PDF page.

In automatic mode, ask “What does the first page look like?” or “What logo is in the top left?” The assistant renders the page or the requested corner in the background. Expand **查看画面依据** to inspect the image. “Go to page one” only navigates. Text questions use the text layer first. A whole-page summary of an image-only page can use the full page, while a narrow text lookup cannot automatically expand to the entire page. Each lookup can send up to 6,000 excerpt characters or one image. Charges may apply. Sharing permission ends with the call.

Switch from questions to edits in the same call. Try “看第一页” followed by “把论文标题改成 Coastal Drift”. Review the diff, then say “确认” separately to apply and compile, or use the button. Say “回退” to undo. Simple plain-text title replacements and a single square-to-cube edit can run locally. Model-written drafts require access to the relevant passage. The panel also accepts typed editing requests. With whisper.cpp installed, automatic mode also uses local speech recognition to catch missed page and editing requests. Use **纠正转写** to correct a transcript before resubmitting it.

| Request | Evidence |
| --- | --- |
| “Explain section 3.2 paragraph 2.” | The LaTeX passage and its source location. |
| “What result appears on page 4?” | Highlighted text on the fourth physical PDF page. |
| “Which logo is in the upper left?” | A crop from the current PDF page. Say “do not send an image” to restrict this question to text. |
| “What is in the upper right of the figure on page one?” | Locate the figure on page one, then crop its upper right. If several numbered figures match, reply “the second one”. |
| Highlight a sentence in the PDF and ask for a shorter version. | A unique match in the source. Review the change before confirming. |

“Top right of page 1” uses the sheet as its frame. “Top right of the figure on page 1” uses the figure. “Figure 2” refers to the printed label, while “the second figure on page 1” counts captions on that page. The sidebar shows the page, any figure number, the region and how it was found. A follow-up such as “what about its upper left?” keeps the same figure. Specify the target again after switching projects, changing pages or recompiling.

You can also specify a page and paragraph. Editing requires a current PDF, a unique plain-text match and a matching line and page when SyncTeX is available. An ambiguous range, a paragraph boundary mismatch, a macro or math may prevent the edit. Select a clearer passage or use **定位到源码**. Say “确认” to apply and rebuild or “回退” to undo.

Questions about the font or color of selected words use a tight crop. In **自定义权限与模型**, you can leave automatic sharing off and use protected narration to choose a separate vision assistant.

### Ask about the paper

To suppress direct voice model playback, open **自定义权限与模型** and turn on **只朗读核对过的回答和操作结果** before a call. Locate a passage, then ask “What does this section cover?” or “What problem does this paper address?” Expand **讲解依据** to check S1, S2 and other excerpts against the source files and line numbers. You can also type a question or preview excerpts and select **根据这些摘录回答**.

- **在本机识别问题和改稿指令** is enabled when installed. Short clips from the same microphone go to whisper.cpp locally. The voice service still receives call audio. Without local recognition, retrieval depends on the voice model invoking a tool. Type the question if it misses the request. With CMake, a C++ compiler and curl installed, run `python3 tools/setup_voice_asr.py` from the project root (or use `py -3` on Windows). This downloads and verifies whisper.cpp and a multilingual model of about 141 MiB. Use `--mirror` for an alternate model download.
- **用文字助手讲解并复核** is off by default. The editor reads source quotations. Opting in sends your question and excerpts to the configured text assistant for a Chinese explanation and a second review by the same service. This can incur two text requests per question. Failed checks fall back to quotations or an insufficient-evidence message. Review can miss errors.

During a protected call, the editor suppresses all direct voice model audio and reads answers and action receipts with a local voice. Interrupt or select **再听一遍** to replay. If no local voice is available, read the panel. Ordinary calls retain unchecked duplex audio.

Enabling this mode permits sharing up to 6,000 source characters per request with the voice service. For one-time excerpt sharing, leave automatic sharing, project passage sharing and protected narration off, then preview the excerpts and select **发送这些摘录并讲解**. Turning pages does not share PDF images. Asking questions grants no additional edit permissions.

### Finding passages in long papers

A follow-up can keep the current collection in scope. For example, after “参考文献第一页”, ask “那第二页呢” for the next bibliography page. Specify “PDF page 2” to switch back to physical pages. [Voice architecture and reproducible tests, in Chinese](voice-harness.md)

**Search locally** with **搜论文** or `Cmd + Shift + F` (`Ctrl + Shift + F` on Windows and Linux). Try a keyword, `Section 3.2 paragraph 2`, `eq:power` or `main.tex:35`. Choose with ↑ ↓ and press Enter. Select **↩ 返回** beside the filename to resume writing where you left off. `Cmd / Ctrl + F` still searches the current file.

**Find figures and pages.** Enter `Figure 2` for a compiled number or `第二张图` for the second figure in sequence. Check its caption, references and verified PDF location when available. Enter `#78` for physical page 78 of the current PDF. Search requires no microphone, API key or manuscript upload.

**Find links and references.** After compiling, try “Find the Website link on page 1”, “Find the second link on page 3” or `Find "Llama Team" on page 1` in **搜论文**, the voice panel’s search field or a conversation. The editor highlights the match locally without opening the URL.

“The first page of references” counts from the bibliography. “First in-text citation” locates the marker. “Find the bibliography entry for the first citation” follows its internal PDF destination. With no link, the marker can only be estimated from author–year text or bracketed numbers. Scans, missing coordinates and ambiguous matches can prevent a jump. Sequential searches without bookmarks or destinations check at most the first 256 pages.

| Ask | Check the evidence |
| --- | --- |
| “Explain section 3.2 paragraph 2.” | The editor counts numbered sections and paragraphs in source order. Click S1 under **讲解依据** to select the original passage. |
| “How does this paper set the learning rate?” | The index matches keywords and common Chinese and English research terms. Follow-ups can reuse the matching section. Specify a new scope to switch. |
| “What does page 78 cover?” | Only that physical PDF page is searched. Click an excerpt to highlight it. No image is sent. If enabled, the text assistant can receive up to four excerpts totaling 2,400 characters for typed or locally transcribed questions. |

The first paper-wide search follows literal TeX includes from the main file. Each subsequent search checks file metadata and reuses unchanged indexes. The editor buffer takes precedence for the open file. The source index lives in memory until the call ends. An overview samples multiple sections. A targeted match uses up to four excerpts totaling 2,700 characters.

Source retrieval stops at 96 files, 2.4 million characters or 6,000 blocks per query. Dynamic macros, custom counters and appendices can affect coverage. PDF paragraph boundaries are estimated. When column order is ambiguous, use a page number and keywords.

### Ask about a figure

Ask “Where is Figure 2?” followed by “Which image file does it use?” or “Where is it referenced?” Click a source to select the definition or the referring paragraph. You can also say “Open the source of Figure 2.” These lookups require no vision model.

The local index follows literal includes and reads captions, labels and image paths from standard figure and figure* environments. The compiled list of figures and labels identifies the printed figure number. SyncTeX maps the source lines to physical PDF pages. For uncompiled edits, ask for “the first figure” in source order. Printed numbers and page locations require a successful build. Image paths reflect the literal LaTeX arguments and cannot establish the identity of a logo.

- **本机定位和读图注** prefers captions and paragraphs that cite the figure. The optional text assistant can explain those excerpts. If a location cannot be resolved in source, the editor can search the PDF text layer. “The first figure on page 3” uses numbered captions in reading order on the third physical PDF page.
- **用本次语音模型看图** sends the question and one image of the relevant area to the voice service. Check the model’s observations against the thumbnail. This mode has no independent verification.
- **用 AI 助手看图并复核** uses the configured image-capable assistant for up to two requests with the same crop. The same model reviews its answer. A failed review falls back to available PDF text.

Both model options can incur charges. With automatic sharing off, typed or locally transcribed visual questions follow the selected image setting. If the voice model alone supplied the question, review the thumbnail and click to send. The custom image setting resets to local lookup after each call.

Document-wide PDF text searches for figures check the first 256 pages. You can specify a later page directly. Custom macros, missing captions, subfigures and multi-column layouts may prevent detection or include nearby text in the crop. Check the highlighted region and the evidence. Asking about figures grants no editing permissions.

### Questions about figures and tables on a page

Ask “What do the first figure and the first table on page 13 show?” You can also say “定位到第十三页” and then “第一个表呢”. Numbered captions determine the order of figures and tables separately on that physical page. Each result has its own printed number and excerpts or a message about the missing item. “Figure 7” uses the printed number across the document. Specify the page again after scrolling away or rebuilding. Scanned pages, unnumbered objects and complex layouts can defeat caption detection.

### Removing a logo by voice

Wait for a successful build and start a MiniCPM-o call in automatic mode. Say “定位到第一页，删除 Meta 标志” or navigate to page 1 and say “Remove the Meta logo.” No source selection is required. When the brand matches a unique standalone logo reference, OpenCoconut hides that occurrence in a trial build. It compares page counts, drawing commands and the changed pixels on the requested page. The candidate thumbnail stays local. If local Whisper is installed, up to three short brand names from logo filenames can guide local transcription.

Check the thumbnail, file and line before saying “确认” separately to apply and compile, or “放弃” to discard. Say “回退” while still in the file to undo. The edit uses `\phantom{…}` to preserve the space and keeps the original asset.

You can also ask “第一页左上角是什么标志？” The editor crops the top left 55% of the PDF page along each axis for the voice model. If the observation and visible letters identify a single brand, follow up within 30 seconds with “删掉” or “删掉那个标志之后重新编译”. Speaking during the trial no longer cancels it. Early approvals are ignored. Wait for the thumbnail before confirming.

For a corner edit, all changed pixels must fit inside the requested quarter of the page. When a single clearly named logo matches the request, the candidate goes straight to local review. For 30 seconds in the same call, the editor can reuse the verified position for the same named mark and corner if the project files and PDF are unchanged. Each proposal still needs a new confirmation. Other candidates may require sending a close-up to the voice model under the current call permissions. Charges may apply. The template source stays local. For a corner inside a figure, the difference must lie within that corner of the figure. A boundary estimated from a caption is insufficient.

If you omit the page, the assistant uses the visible page. On page one of the Llama 3 report, “删掉左下角的麦塔标志” points to the wrong corner. If the only match is at the top left, the assistant reports the mismatch and withholds the crop and edit. Within 30 seconds on the same page and revision, say “对，删掉左上角那个” to correct the corner. Check the proposal before confirming. Repeat the full request if the page or revision changed.

The image must be included with a literal `\includegraphics` path from a project source, class or style file and have a name such as `example-logo.pdf`. Shared headers, marks embedded in other images, generated drawings and ambiguous matches are unsupported. Model identification can be wrong. The automatic sharing grant resets after the call.

### Switching passages

After an edit, only the text revised directly by the voice model during this call stays shared. Name the next passage or select the new text and click **共享当前选区或光标**. Each selection is limited to 6,000 characters.

Automatic mode supports switching passages across TeX files. Try “Find the title definition,” “Next paragraph” or “Select the paragraph containing line 12.” The editor searches locally. Only the chosen passage is shared. For multiple matches, pick a candidate in the panel or say “定位第二个”. In custom mode with **允许语音定位并共享本项目的选段** off, click **共享当前选区或光标** to let the model read a new match. Permission expires when the call ends and is unavailable while Codex is connected.

- “Remove the title text” keeps `\title{}`. Deleting the entire definition can break templates that use `\maketitle`. Check the deletion preview and say “确认” separately.
- With spoken confirmation enabled, say “undo” or “redo” to restore an edit and rebuild. Undo while reviewing only discards the pending suggestion. The panel also provides undo and redo buttons.
- The editor retains up to 32 consecutive voice edits in the current file. After typing, switching files, closing the panel or starting a new call, use **查看历史版本** to review previous revisions.
- With voice confirmation enabled, ask to save a named version, restore that version, restore the previous file or undo the last rollback. Check the local diff before confirming in a separate turn. Only the current file changes. History text and diffs stay out of voice tool replies.
- “回到上次编译通过的版本” selects the latest recorded successful build for the file. The next save after a full PDF build marks the prior file contents. Restoring one file cannot guarantee a successful build if other inputs changed.

Lookup does not expand TeX macros. It scans up to 96 `.tex` or `.ltx` files, with limits of 1.25 million characters per file and 3 million total. An incomplete scan requires an explicit choice. The local lookup box also accepts command names, labels and literal keywords.

**Check voice confirmation.** Run `python3 tests/browser/voice_review.py`. It uses synthetic audio and simulated model calls, builds the document and verifies the formula in the PDF. The printed duration covers local tool receipt through applying the edit and replying. It excludes speech recognition, inference, network and compilation.

### Locate, edit and test a voice change

**Local compiler fixes work with passage sharing off.** On connection and after a failed build, built-in CPM-o and OpenAI Realtime sessions check the first error for the current revision. When it is in the open file, a known correction is available and no other task or selection conflicts, the editor tests the change in a local copy. For example, it can comment out a sample section pasted before the document class. Review the diff, then say “确认” to apply and rebuild or “放弃” to discard.

To opt out before a call, open **自定义权限与模型** and uncheck **自动试修当前文件的编译报错**. Ask to fix the first compiler error to target another file. If the model misses the command, click **在本机试修首个报错**. Local trials send no additional source to either model. If the editor cannot determine a fix, inspect the line before deciding whether to share it. In custom mode, enable **允许语音定位并共享本项目的选段** for model-assisted edits across files. For complex edits, enable **本次通话用文字助手后台改稿** and check the displayed model and endpoint.

Try “打开 methods.tex” (open only), “把第二个公式里的平方改成立方” (change the square in the second display to a cube) or “修复第一个编译错误” (fix the first compiler error). Display order counts blocks in the current file. PDF numbers can differ. Use a label such as eq:power across files. If several candidates match, say “定位第二个” to continue with the second.

When the voice model calls paper_task, the editor locates the target, tries a local correction or requests a draft, and checks it in a private project copy. Review the change before saying “确认” to apply and rebuild, or “撤销” to undo. Dictation, deletion previews and quick prose rewrites use separate tools. The voice model can mishear the request or miss the tool call. A successful build cannot verify your scientific claims.

**Reusing a trial build.** If you confirm in the same editor within the same clock minute, OpenCoconut can reuse the full trial PDF and SyncTeX map after checking the exact saved bytes, project files, dependencies and build settings. Undo can also reuse a matching compiled revision, including changes to class and style files. Across a minute boundary, eligible pages can show a labeled preview of the previous layout while a full build runs. First builds and trial builds still require typesetting.

**试编译失败时让文字助手再修一次** is off by default. If enabled and the trial error points inside the proposed change, the editor can send one more request to the same writer with the original selection, instruction, failed suggestion, error category and relative line. This may cost extra. Full logs and neighboring text stay local. Failed trials leave the paper unchanged. Interrupt to cancel unfinished work.

Trials use cached packages and allow 96 MiB, 4,096 entries and 30 seconds. Run a normal build first to populate the package cache. For offline checks, run `python3 tests/browser/voice_agent.py` and `python3 tests/browser/voice_tasks.py` with Playwright and Tectonic. These simulate model calls and verify real PDF output.

### Cross-section assistant

In a main-branch build, configure a text model under **模型设置**. Codex CLI, compatible APIs and Ollama are supported. Choose a model that can follow a JSON schema. Open **语音改稿** in automatic mode, review the destination under **跨章节助手**, select **本次启用** and start the call. Speak or type a question.

* Ask “Compare the sample sizes in Methods and Results.” Expand **查看原文依据** to check the quotes, files and starting lines. Ask “Where did those numbers come from?” to check the current manuscript again.
* Request a conditional edit with “If the sample counts disagree, update Methods and the abstract to match Results.” Check that the counts refer to the same population. Review and approve each diff separately after a trial build. The next step waits for the full PDF.
* Interrupt analysis with a new turn or **停止分析**. Cancel the remaining plan to change its scope. Approved changes stay in place. Voice undo covers the latest voice edit in the current file. Use file history for earlier changes in other files.

Delegation is off by default and expires at the end of the call. Each task can make four text model requests with the question, the previous goal for follow-ups, search hints, headings and up to 6,000 distinct excerpt characters. Excerpts can recur in requests. Cancelled requests may still incur charges. The text agent receives no audio or PDF images. Voice and image sharing follow the call settings. You can inspect, save, reload and clear up to six project-specific search hints on the device. Hints may include short passages. They grant no editing rights.

Retrieval is limited to six queries over reachable source, including literal `\input` and `\include` paths. Dynamic macros or custom numbering can lead to missed evidence. Up to eight exact replacements are supported in eligible prose. Partial passages, complex environments and reference lookup results are read-only. Check the interpretation of quoted evidence yourself. Page layout and logos still use the existing PDF tools.

### Multi-step voice editing

Start desktop v0.3.0 or later. Drag [VoicePlan.zip](https://github.com/Yang-Jiashu/OpenCoconut/releases/download/v0.3.0/VoicePlan.zip) onto the home screen and let the first build finish. The sample files are in [tools/demo/plan](../tools/demo/plan). The numbers and citation are fictional.

1. Start a built-in MiniCPM-o or OpenAI Realtime call. In custom mode, enable voice confirmation and project passage sharing before connecting. For complex rewrites, you can add a text assistant after checking the provider and billing.
2. Ask to cube the expression in eq:power, update the paragraph containing “quadratic penalty” while keeping both references, then shorten the abstract and mention the cubic penalty while keeping the numbers. Expand the list to check the order and targets.
3. Review each diff after the trial build. Say “Confirm” separately for each one. The next step starts after a successful full build. Check the cube, equation reference, citation, 24 tasks and 3 seeds in the PDF.

The voice model proposes 2–8 explicit targets. Progress stays in the current call. Say “Pause” and specify a corrected target and instruction to replace the pending step. Say “Continue” to retry a paused step. After a write, retry only rebuilds. “Cancel the plan” or discarding a proposal stops the remaining work and keeps approved changes. Manual source edits and hanging up also end the plan. File history remains available.

The text assistant receives only the current passage and instruction for each draft. Repeat shared constraints in each step that needs them. Without a writer, the voice model can supply a draft. Check the panel for requests to clarify a target or resume after an error.

Run `python3 tests/browser/voice_plan.py` with Playwright and Tectonic. It simulates microphone input, model calls and writer replies. It checks real source edits, builds and PDF text. A live model may miss a step or select a different target.

### Keep talking while the text assistant edits

Select a passage and open the voice panel. With built-in CPM-o or OpenAI Realtime, open **自定义权限与模型** and enable **本次通话用文字助手后台改稿** before starting a call. Check the displayed text model and endpoint. This option starts off for each call. Configure the text assistant under **模型设置**.

The voice model can delegate a rewrite using a short instruction. The editor sends the shared passage and that instruction to the selected text assistant. Keep talking, navigate or request status while it works. Replacement requests supersede earlier drafts. Changing the shared target, editing the source, clicking **取消改稿** or ending the call discards pending results. Submitted requests may still incur charges.

The draft appears only in the editor. To let the voice model read it after you apply it, click **共享当前选区或光标**.

### Built-in CPM-o duplex

Choose **CPM-o 内置双工** in **语音 → 设置** to use the [embedded CPM-o Desktop protocol codec and audio queue](../third_party/cpmo/README.md). You need a compatible model service. The editor works independently of the Desktop app and Codex.

- **ModelBest** uses a key with MiniCPM-o 5.5 access. Check **在本机记住密钥** and save to restore the selected site on restart. China and International use separate keys. Temporary keys last only for the current page.
- **自托管** connects to a self-hosted semantic-v5 WebSocket service. Start the service first and enter its endpoint. For example, a local worker might use `ws://127.0.0.1:8000/v1/realtime`. Enable **使用排队网关** only for gateways that emit `session.queue_done` before initialization. Remote endpoints require WSS. Use a trusted endpoint that accepts browser connections without custom authorization headers. Keep credentials out of URLs. The editor never forwards the ModelBest key to this endpoint.

The call panel shows microphone and playback levels. Expand the counters to see send intervals, recent round-trip processing time and bytes waiting to leave your device. Acknowledgements track processed inputs. The model may listen for several inputs before speaking. These measurements stay in memory during the call.

- If noise makes the volume fluctuate, turn off **插话时压低助手音量** during the call. Press **打断** to stop playback immediately. When the model returns to listening without an interruption, queued audio can finish playing.
- Press **恢复音频** if audio is suspended. If the input meter moves and the backlog keeps growing, **重连** starts a new session after you finish or discard pending work. The model loses its conversation context. Earlier audio is never replayed. A new connection may incur charges.

**Local checks** require Playwright, Chromium and a working LaTeX setup. Run `python3 tests/browser/minicpm.py` to test attenuation with synthetic audio. Run `python3 tools/benchmark_duplex.py` to compare separate and combined tools. It edits page 16 of an 18-page sample, times tool dispatch through painting the new page, then checks the PDF text. Each mode has two warmups and eleven measured runs. No live microphone, model inference or network delay enters the measurements.

### CPM-o Desktop

Set up a voice endpoint and task model in [CPM-o Desktop](https://github.com/OpenBMB/CPM-o-Desktop/blob/main/docs/user-guide.zh-CN.md). MiniCPM-o 5.5 requires an authorized realtime endpoint using `semantic-v5`. Choose one integration.

- **Foreground tool**. Copy both files in [tools/cpmo_dynamic](../tools/cpmo_dynamic) into `~/.cpm-harness/tools/dynamic/opencoconut/` or the `opencoconut/` subdirectory of your configured `CPM_DYNAMIC_TOOLS_DIR`. Review and approve the tool under **能力 → 热注册**, enable **前台** and start a new session with tool calling enabled.
- **MCP**. Choose CPM-o Desktop under **语音 → 设置** and click **复制 MCP 配置**. Paste it under **能力 → MCP 服务 → 添加 MCP 服务** in the client. Review requests as they appear. The config contains local paths. Refresh it after moving the repository.

Select source text, choose CPM-o Desktop in voice settings, save and click **允许桌面调用**. This grants same-user local processes access to the shared selection, edit proposals, compilation, status, page navigation and PDF zoom. Review edits and click **确认应用** to apply. You can leave screen sharing off. Review the desktop client's own permissions and data handling. Revoke editor access with **断开** and end microphone capture separately in the client.

### Navigating and sharing PDFs

Interrupt by speaking or pressing **打断**. Ask to jump to a source line, select a paragraph or zoom in. Ask to compile and go to page three in one command. The editor keeps the previous preview if the build fails. For manual sharing with automatic sharing and protected narration off, choose **预览待分享的 PDF 页**, review the entire page thumbnail and explicitly send it. See [Ask about a figure](#ask-about-a-figure) for automatic region selection.

Calls send microphone audio and approved content to the selected service. API charges may apply. The editor retrieves paper content within your permissions. The model cannot capture the desktop or operate other apps. Ending the call, closing the panel or going home releases the microphone. Browser users need a loopback address or HTTPS.

- **[OpenAI Realtime](https://developers.openai.com/api/docs/guides/realtime-webrtc/)** defaults to `gpt-realtime-mini`. Check **在本机记住密钥** to reuse the key after restarting. You can also set `OPENCOCONUT_AI_VOICE_KEY` before launch.
- **[CPM-o 内置双工 · ModelBest](https://platform.modelbest.cn/console/docs/api/o5_5)** is experimental. Choose China (.cn) or [International (.ai)](https://platform.modelbest.ai/console/docs/api/o5_5) to match the site that issued your key. Check model access and available credit. For saved keys, the browser uses a single-use ticket and the local server authenticates the WebSocket to the chosen site. Temporary keys use a direct browser connection. To keep sharing a full page with automatic sharing and protected narration off, enable **允许手动分享 PDF 单页** before connecting. In this mode one frame per second carries either the confirmed page or a blank image. The camera is never used. Mute continues to send silence. Interrupt stops local playback. End the call to disconnect.
- **Verification and recording**. In one live Edge test with MiniCPM-o 5.5 on ModelBest.cn, saying “确认” changed x² to x³ in the source and the full two-page PDF. Using microphone activity to estimate speech boundaries, the new first page appeared about 1.57 s after speech began and 1.28 s after it ended. Timing varies with audio framing, network, model load and document complexity. For HTTP 401, check the provider and API key. With Playwright 1.60+, Chromium and a cached example TeX environment, run `python3 tools/record_minicpm.py --check` to test recording offline. Use `python3 tools/record_minicpm.py --output demo.webm` to make a real call in an isolated example. Recording starts after key entry and exports a silent WebM only after the model proposes an edit and the user applies it. Keep private content out of the recording.

**Try interrupting a figure revision.** The [reviewer example](../tools/demo/reviewer) includes three runs of measured data, cues and recording commands. Use `--scene reviewer --with-audio` to record both sides of the conversation with FFmpeg. Screen recordings are silent by default.

## Troubleshooting

- **Setup failed.** Check the Python version and write access. Run `python3 -X utf8 run.py --setup-only` to install dependencies separately. On Windows, substitute `py -3` for `python3`. Check access to npm, GitHub Releases and the Tectonic package service. Keep checksum verification enabled.
- **No file picker.** On Linux, install Zenity, KDialog or Python Tk support. Importing a folder through the browser also works. Use `--no-browser` to open the printed URL manually.
- **Build failed.** Check the main file and the first error in the log. The compiler runs with `--untrusted` and a 600-second timeout. Projects requiring shell escape, Biber, specific fonts or a particular TeX Live version may need changes. When symlinks are unavailable on Windows, the compiler tries a temporary copy for small projects and falls back to a full build if needed. Open only projects you trust.
- **Updating.** Stop the server, run `git pull --ff-only` in your clone and relaunch. Back up any local work first. The default project directory is separate from the app. Upgrades reuse existing `OpenOverleaf Projects` and settings folders in place. If both project folders exist, the library lists projects from both. New installations store settings in the following locations.

| System | Settings |
| --- | --- |
| macOS | `~/Library/Application Support/OpenCoconut/` |
| Windows | `%USERPROFILE%\AppData\Local\OpenCoconut` |
| Linux | `~/.local/state/OpenCoconut/` |

## Contributing and license

[Contribute a skill, template or conference entry](../CONTRIBUTING.md) or [report a change in submission rules](https://github.com/Yang-Jiashu/OpenCoconut/issues/new?template=venue.yml). After modifying the venue JSON, run `python3 -X utf8 tools/sync_venues.py` to update both guides. Install the dependencies and run `python3 -X utf8 -m unittest -v` to test the application. Optionally, use Node.js to run `node --test` for the frontend tests.

OpenCoconut is an independent project with no affiliation to Overleaf. [Noncommercial use](../LICENSE) is free. Internal business use, paid client work, monetized hosting and commercial distribution require prior written permission. You retain your rights in your papers. The engine, browser components and conference kits retain their respective licenses.

## Version updates

Extract the OpenCoconut ZIP from [GitHub Releases](https://github.com/Yang-Jiashu/OpenCoconut/releases/latest) into a writable folder. Older copies without an updater need this one-time upgrade. Keep the existing project directory.

Open **版本与更新** at the bottom of the library. ZIP installations check the public GitHub release metadata at startup at most once per 24 hours. Select manual checks or automatic downloads if preferred. The installer verifies the GitHub asset SHA-256 and packaged version, then prepares dependencies in a separate folder. Fully quit the app or stop the local service and relaunch to activate the update. A failed download leaves the running version intact.

Updates cover the editor and compiler service. To upgrade a native wrapper or launcher, extract a fresh ZIP when indicated in release notes. For recovery, run `python3 run.py --original` or `py -3 run.py --original` on Windows. To stay on the original version, quit and rename `.opencoconut/current` in the installation directory to `current.bak`. Leave manuscript folders untouched.

Git clones default to manual checks. Save local changes before running `git pull --ff-only` in the source repository.

### VS Code extension

Search for [OpenCoconut](https://marketplace.visualstudio.com/items?itemName=Yang-Jiashu.opencoconut) or `@id:Yang-Jiashu.opencoconut` in Extensions. VS Code manages Marketplace updates. The standalone VSIX from GitHub Releases checks for updates separately and asks before installation. [Extension guide](../vscode/README.md)
