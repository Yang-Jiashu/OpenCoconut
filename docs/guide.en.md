# OpenCoconut user guide

[Project home](../README.en.md) · [简体中文](guide.md) · **English** · [Contributing](../CONTRIBUTING.md)

**Write LaTeX locally and see the compiled PDF as you edit.** Import an existing project or start from an official conference kit. The editor runs on macOS, Windows and Linux. The interface is in Simplified Chinese. Editing and compiling work without an account. AI assistance is optional.

[Quick start](#quick-start) · [Build performance](#build-performance) · [Conference templates](#conference-templates) · [Project files](#project-files) · [Editing](#editing) · [Writing skills](#writing-skills) · [Troubleshooting](#troubleshooting)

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

## Build performance

### Continuous typing

With auto-build enabled, unambiguous text edits on visible pages reuse PDF glyphs, baselines and column widths. The browser reflows up to five lines on a tinted surface. Supported formulas are typeset locally with optional KaTeX. The launcher tries to install KaTeX on first use and falls back to TeX if unavailable. Multi-paragraph edits, ambiguous positions, overflow and custom macros may require the full build. Downloads always use the last successful PDF.

In Chromium on an Apple Silicon Mac, we warmed up the first page, then inserted and deleted text through CodeMirror. We checked for a visible preview after two animation frames, waited 35 ms and repeated. The timing includes browser scheduling. Backspaces that restored the original text required no new preview and are excluded from the latency samples.

| Operation | Edits | Preview samples | Median | P95 |
| --- | ---: | ---: | ---: | ---: |
| Llama 3 title, 93 pages | 112 | 108 | 30.4 ms | 31.4 ms |
| InstantGS abstract, 16 pages | 40 | 36 | 31.1 ms | 31.5 ms |
| InstantGS inline math | 36 | 36 | 31.0 ms | 31.8 ms |

No sampled frame went blank and no full build started during these typing bursts. Three separate Llama 3 title edits produced median times of 33.3 ms for a local preview, 1.67 s for the TeX first-page proof and 6.86 s for the full build with the first page painted. Results depend on the document, fonts and hardware. These tests cover OpenCoconut only.

### Navigation

Open **文件大纲** below the file tree to jump between sections in the current file. After a successful full build, **定位 PDF** jumps from the editor to the output. Double-click the PDF to return to source, or drag to select text for AI assistance. SyncTeX positions are approximate, especially for figures, math, macros and bibliographies. The index loads on demand and is limited to editable project files, including author-supplied `.bbl` files.

### Previous build measurements

These timings cover [c221ade](https://github.com/Yang-Jiashu/OpenCoconut/commit/c221ade) before the live text preview was introduced.

We edited each title three times in Chromium on the same Apple Silicon Mac after the first build. Each edit started after the previous first page had finished painting. These medians include autosave, the typing delay, compilation, local transfer and rendering. The baseline is [bef82ac](https://github.com/Yang-Jiashu/OpenCoconut/commit/bef82ac).

| Document | Previous first-page update | Quick preview | Full build with first page rendered |
| --- | ---: | ---: | ---: |
| [InstantGS](https://arxiv.org/abs/2612.29510) · 16 pages | 2.08 s | 0.85 s | 1.88 s |
| [Llama 3](https://arxiv.org/abs/2407.21783) · 93 pages | 12.34 s | 1.63 s | 6.28 s |

With automatic compilation enabled, opening a large or multi-file manuscript can show the first page early. On subsequent edits to documents of 12 pages or more, the preview covers the page at the center of the viewport if it falls in the first third and within pages 1–12. One extra Tectonic process uses locally cached packages with a 2.8-second timeout. Strict mode, missing packages, timeouts or resource constraints leave the full build in control.

**References and pagination can change after the preview.** Downloads always use the last successful full PDF. The browser downsamples supported bitmaps over 32 megapixels together with their transparency masks in a display copy, with a 16 MiB cache. Original images, vectors and downloads stay intact.

### Local compiler timings

We imported three arXiv source archives on Apple Silicon running macOS 26.3.1, Python 3.9.6 and Tectonic 0.17.0. These are individual local compiler calls with TeX packages already available. They exclude typing delays, HTTP and browser rendering. Hardware, fonts, packages and figures affect the results.

| Report | Files | Local pages | First build | Title edit | Unchanged PDF reuse |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Llama 3](https://arxiv.org/abs/2407.21783v3) | 157 | 93 | 17.09 s | 6.01 s | 9 ms |
| [GPT-4](https://arxiv.org/abs/2303.08774v6) | 25 | 100 | 4.98 s | 3.25 s | 2 ms |
| [DeepSeek-V3](https://arxiv.org/abs/2412.19437v2) | 24 | 53 | 4.85 s | 3.35 s | 2 ms |

- **Large images.** Two transparent PNGs in Llama 3 contain over 100 million pixels combined. Reusing losslessly encoded image objects reduced median warm build time from 12.02 to 6.02 seconds. Median peak Tectonic RSS fell from about 938 to 273 MiB over three trials per mode. Initial image preparation took about 1.9 seconds. After edits, text and 72 dpi renders matched a full rebuild with the same compatibility settings on all 246 pages across the three reports.
- **Editing.** Saving new content cancels obsolete builds for the same project. Changes to labels, contents or bibliography trigger normal multi-pass compilation. Visible PDF pages get priority, with nearby pages prepared in the direction of scrolling. A labeled previous frame stays visible during updates and zoom changes. Only nearby file tree rows are mounted.
- **Reopening.** The service caches up to four projects. Temporary PDFs share a 96 MiB budget with a 32 MiB per-file limit. Auxiliary files and lossless image objects each have a 16 MiB total budget. The browser keeps up to three reduced page snapshots. Restoration requires matching project files and the same PDF identifier. Reopening across a clock-minute boundary triggers a background recheck. The server cache is released on shutdown.

### Import and benchmark arXiv reports

Download **TeX Source** from the paper page. Drop the `.tar.gz`, `.tgz` or ZIP onto the home page. Only open trusted projects. Benchmarks edit a temporary copy and remove it on exit. Run twice to allow for package downloads. Substitute `py -3` for `python3` on Windows.

```sh
python3 -X utf8 tools/benchmark.py --archive "2407.21783.tar.gz" --runs 3
python3 -X utf8 tools/benchmark.py --archive "2612.29510.tar.gz" --proof-page 1 --runs 3
python3 -X utf8 tools/benchmark.py --pages 20 --runs 7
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
| Click **导出 ZIP** or **下载 PDF** | Export the visible source files or download the most recent successful build. |

The tree starts at the main file's directory. Keep the main file at the project root when possible. Click the coconut icon to return to the project library. Search, pin, rename or archive projects without moving the source directory. Deleted files can be restored from the project trash.

The editor accepts UTF-8 text up to 8 MiB per file. File and project archive uploads are limited to 256 MiB, or 128 MiB through the figure dialog. ZIPs must be unencrypted and use Store or Deflate compression. Extraction is limited to 1 GiB and 10,000 entries. Hidden files, symlinks and trash are excluded from ZIP exports.

## Editing

- Drag a divider to resize panes or double-click to reset it. Hide any pane using the toolbar. Page zoom runs from 70% to 150% and the PDF has separate zoom controls.
- Autosave runs about 120 ms after typing stops or every 1.2 seconds during sustained typing. Auto-compile starts 200–400 ms after the last edit, depending on the previous build time. Turning off auto-compile keeps autosave on. A failed build leaves the last good PDF visible along with the error log.
- Click **引用** to search BibTeX by author, title, year or key. Use the arrow keys and Enter to insert a citation. The search covers up to 24 files, about 4.2 million characters and 5,000 entries.
- Click a recognized error location to jump to the line. **AI 修复建议** previews the error and up to three lines of source. Review the excerpt before sending and approve any replacement separately.
- Only nearby PDF pages are rendered. To add a figure, choose **插图** or drop a PDF, PNG or JPEG. Select a page, crop and set its width. The generated `\includegraphics` references the source file to preserve vector content. Cropping does not redact the source.

| Action | macOS | Windows / Linux |
| --- | --- | --- |
| Compile now | ⌘ Enter | Ctrl Enter |
| Force a full rebuild | ⌘ Shift Enter | Ctrl Shift Enter |
| Find and replace | ⌘ F | Ctrl F |
| Toggle comment | ⌘ / | Ctrl / |
| Bold or italic | ⌘ B or ⌘ I | Ctrl B or Ctrl I |
| Undo | ⌘ Z | Ctrl Z |

## Writing skills

To enable AI, install [Codex CLI](https://developers.openai.com/codex/cli/), sign in and make sure the terminal launching OpenCoconut can find `codex`. Select text in the source or the PDF and click **✦ Skills**. Choose polishing, rewriting, reviewing, LaTeX troubleshooting or a conference checklist. Review the response before clicking **替换选区** (Replace selection). Replacement from the PDF requires a current preview and a unique match in the active source file.

**Privacy.** The server listens on the local loopback interface. Saving and compiling do not invoke AI. **发送给 Codex** sends the selected content or log, instructions and additional request to Codex and may count against your account usage. Review any confidential text, paths and applicable conference policies first.

## Troubleshooting

- **Setup failed.** Check the Python version and write access. Run `python3 -X utf8 run.py --setup-only` to install dependencies separately. On Windows, substitute `py -3` for `python3`. Check access to npm, GitHub Releases and the Tectonic package service. Keep checksum verification enabled.
- **No file picker.** On Linux, install Zenity, KDialog or Python Tk support. Importing a folder through the browser also works. Use `--no-browser` to open the printed URL manually.
- **Build failed.** Check the main file and the first error in the log. The compiler runs with `--untrusted` and a 600-second timeout. Projects requiring shell escape, Biber, specific fonts or a particular TeX Live version may need changes. When symlinks are unavailable on Windows, the compiler tries a temporary copy for small projects and falls back to a full build if needed. Open only projects you trust.
- **Updating.** Stop the server, run `git pull --ff-only` in your clone and relaunch. Back up any local work first. The default project directory is separate from the app. Upgrades reuse existing `OpenOverleaf Projects` and settings folders in place. If both project folders exist, the library lists projects from both. New installations store settings in the following locations.

| System | Settings |
| --- | --- |
| macOS | `~/Library/Application Support/OpenCoconut/` |
| Windows | `%USERPROFILE%\AppData\Local\OpenCoconut\` |
| Linux | `~/.local/state/OpenCoconut/` |

## Contributing and license

[Contribute a skill, template or conference entry](../CONTRIBUTING.md) or [report a change in submission rules](https://github.com/Yang-Jiashu/OpenCoconut/issues/new?template=venue.yml). After modifying the venue JSON, run `python3 -X utf8 tools/sync_venues.py` to update both guides. Install the dependencies and run `python3 -X utf8 -m unittest -v` to test the application. Optionally, use Node.js to run `node --test` for the frontend tests.

OpenCoconut is an independent project with no affiliation to Overleaf. It does not provide real-time collaboration or cloud synchronization. The application is [MIT licensed](../LICENSE). The engine, browser components and conference kits retain their respective licenses.
