# OpenCoconut 使用指南

[项目首页](../README.md) · **简体中文** · [English](guide.en.md) · [贡献指南](../CONTRIBUTING.md) · [与 Overleaf 的功能对照](overleaf.md)

**在本地写 LaTeX 论文，边改边看 PDF。** 支持 macOS、Windows 和 Linux。打开项目就能编辑和编译，无需注册、购买会员或配置 AI。适合准备会议投稿、管理多篇论文，以及从 Overleaf 源码包继续写作。

[快速启动](#快速启动) · [编译速度](#编译速度) · [顶会模板与 CFP](#顶会模板与-cfp) · [导入与保存](#导入与保存) · [编辑与预览](#编辑与预览) · [写作 Skills](#写作-skills) · [常见问题](#常见问题)

![编辑器实拍。左侧是项目文件树，中间是 LaTeX 源码，右侧是本地编译的 PDF](editor.png)

## 快速启动

安装 [Python 3.9 或更新版本](https://www.python.org/downloads/)。首次启动需要联网。[下载源码 ZIP](https://github.com/Yang-Jiashu/OpenCoconut/archive/refs/heads/main.zip) 并解压到可写目录，或用 Git 获取源码。

```sh
git clone https://github.com/Yang-Jiashu/OpenCoconut.git
cd OpenCoconut
```

| 系统 | 自动安装引擎的架构 | 如何启动 |
| --- | --- | --- |
| macOS | Apple Silicon、Intel | 双击 `启动.command`。浏览器模式可运行 `sh start.sh` |
| Windows | x64 | 双击 `start.bat`，或在 PowerShell 运行 `py -3 -X utf8 run.py` |
| Linux | x86_64、ARM64 | 在项目目录运行 `sh start.sh` |

**macOS 独立窗口**　在 macOS 12 及以上版本，若已安装含 Swift 的命令行工具，双击 `启动.command` 会自动构建并打开独立窗口，否则会打开浏览器。单独构建可在仓库根目录运行 `sh desktop/macos/build.sh`。请将 `OpenCoconut.app` 保留在 `run.py` 旁边。

**浏览器模式**　保留终端窗口，按 **Ctrl+C** 退出。若浏览器未自动打开，请复制终端中的本机地址。

启动器会从 npm 和 GitHub 下载缺少的 CodeMirror、PDF.js 和 [Tectonic](https://github.com/tectonic-typesetting/tectonic/releases/tag/tectonic%400.17.0)，校验后存入 `vendor/`，也可使用系统已有的 `tectonic`。点击「新建项目 → 空白文档」试编译。首次使用某个宏包可能需要下载。

启动时，Tectonic 在独立临时目录里后台编译一个内置小样，提前缓存常用正文字体、标题字体和数学字体。小样不读取论文，缺少字体时会联网。预热失败不影响打开编辑器。设置环境变量 `OPENCOCONUT_PREWARM=0` 可以关闭预热。运行 `python3 run.py --setup-only` 会等待预热结束，最多等待 60 秒。

## 编译速度

### 连续输入

自动编译开启时，可见页上能唯一匹配的短文本会沿用 PDF 字形、基线和栏宽，在浏览器里重排最多五行。浅绿色区域标为「局部试排」。完整的常用公式用本地 KaTeX 试排。首次运行会尝试安装可选的 KaTeX，离线缺包不影响 TeX。跨段修改、位置不明确、超出版面、自定义宏等场景可能需要等正式编译。试排不写入 PDF，下载只用最后一次成功输出。

在 Apple Silicon Mac 的 Chromium 中预热 PDF 后，使用 CodeMirror 连续插入和退格，每次修改后等两个动画帧，再间隔 35 毫秒。计时从触发修改到第二帧回调检查试排可见，包含浏览器调度。下表排除了恢复原文时无需试排的退格。

| 操作 | 输入次数 | 有变化的试排 | 中位数 | P95 |
| --- | ---: | ---: | ---: | ---: |
| 93 页 Llama 3 标题 | 112 | 108 | 30.4 ms | 31.4 ms |
| 16 页 InstantGS 摘要 | 40 | 36 | 31.1 ms | 31.5 ms |
| InstantGS 行内公式 | 36 | 36 | 31.0 ms | 31.8 ms |

这三轮连续输入期间，预览没有出现空白帧，也没有触发整稿编译请求。另测三次独立修改 Llama 3 标题，同一版本的局部试排、TeX 首页快览、完整编译并绘制首页中位数分别为 33.3 毫秒、1.67 秒、6.86 秒。实际速度取决于文档、字体和设备。以上只测试 OpenCoconut。

### 论文导航

展开文件树下方的「文件大纲」可跳到当前文件的章节。全文编译成功后，点「定位 PDF」从光标跳到对应排版位置，双击 PDF 正文返回源码，拖选文字仍可使用 AI。SyncTeX 按行近似定位，公式、图表、宏和参考文献可能存在偏差。首次跳转才解析定位数据。只有项目内的可编辑文件可作为目标，包括随稿提供的 `.bbl`。

### 连续修改正文

打开「项目工具 → 本机加速」可查看硬件、已启用的优化和本地服务启动以来的输入树计划命中数。重复编译时，编辑器按项目文件名及辅助文件布局复用创建临时目录、写入和链接文件的步骤。每次仍读取当前数据。增加或删除文件会触发重新规划。命中一次仅表示复用了准备步骤，整稿仍可能需要多轮排版。

macOS、Linux 和 Windows 会按可用核心和内存决定是否并行快览。Mac 可用 Apple Accelerate 分离透明 PNG 的颜色和透明度通道。其他环境使用通用实现。启动前可分别用 `OPENCOCONUT_GRAPH=0` 关闭输入树计划，用 `OPENCOCONUT_ACCELERATE=0` 关闭原生图像加速。

macOS 和 Linux 在支持管道且资源允许时，可提前排版主文件中上次修改点之前的内容，按设备能力设置 64 至 512 KiB 的上限。适用于辅助文件稳定、TeX 源码合计至少 16 KiB 的稿件，含未使用 BibTeX 的论文。连续编辑时，资源充足的机器可以在当前编译期间准备下次排版。停顿较久或可用核心较少时，等当前编译结束再做准备。

只有文本前缀、其他文件、临时排版设置和全部辅助文件都通过校验后，才能复用预排。新文献、交叉引用变化或改动较早的位置可能需要常规编译。后台最多保留一个待用的引擎，空闲 20 秒后释放。它会占用额外的 CPU 和内存。启动前设置 `OPENCOCONUT_PREAMBLE=0` 可关闭。Windows 仍使用常规增量编译。大图项目还可使用较快的无损 PDF 压缩，文件可能稍大。按住 Shift 点「编译」可跳过上述优化。

说“确认”应用语音建议会立即请求编译。开启自动编译时，点击按钮应用建议、粘贴、插图、从文献弹窗插入引用、全部替换等操作会在约 16 毫秒后请求编译。连续打字仍会等输入停顿。

**按编辑位置复测**　在 Apple M5、Chromium 149、Tectonic 0.17.0 上与 `c801eef` 交替测试。每轮修改 7 次，报告从点「编译」到新版完整 PDF 的目标页绘制完毕的中位数。逐次核对目标页版本号。宏包已缓存，不计首次导入、首次编译和编辑前的停顿。[逐次耗时 CSV](benchmarks/replay-latency.csv)

| 修改位置 | 编辑前停顿 | 每版次数 | c801eef | 本次 |
| --- | ---: | ---: | ---: | ---: |
| 20 页展开的测试稿，第 18 页 | 1.2 秒 | 14 | 415 ms | 237 ms |
| 26 页 Gemma 3 演示稿，首页 | 无 | 28 | 1,006.5 ms | 1,000 ms |
| 同一份 Gemma 3，首页 | 1.2 秒 | 28 | 785.5 ms | 903.5 ms |

无 BibTeX 稿件靠后位置的改动可复用更长的正文前缀。首页改动仍需要重新排版后续内容。本次测试中 Gemma 3 停顿后编辑的中位数上升，未观察到整篇报告稳定提速。可运行 `python3 tools/benchmark_ui.py --body-page 18 --pause-ms 1200` 复测第一行。

**从改动到完整 PDF 首页显示**　下表为上一轮对照，比较 `1e54b07` 和 `c801eef`。Apple M5，Chromium 149，Tectonic 0.17.0，宏包已缓存。每组分三轮，每轮 7 次，报告 21 次的中位数。[逐次耗时 CSV](benchmarks/edit-latency.csv)

| 操作 | 优化前 | 优化后 |
| --- | ---: | ---: |
| 20 页基准稿，确认修改后自动编译 | 586 ms | 389 ms |
| 26 页 Gemma 3 演示稿，确认修改后自动编译 | 1,475 ms | 959 ms |
| 同一份 26 页稿，连续手动编译 | 1,475 ms | 1,042 ms |
| 同一份 26 页稿，每次编辑前停 1.2 秒，手动编译 | 787 ms | 753 ms |
| 20 页基准稿，连续手动编译 | 356 ms | 356 ms |

自动编译从模拟写入语音建议时起算，含保存和调度等待，没有调用模型。手动编译从点击按钮起算。新版完整 PDF 的首页绘制完毕后停止计时，再核对页面上的版本号。除表中注明的停顿外，没有额外等待。导入、首次编译和编辑前的停顿不计入。单次耗时有波动，26 页连续手动编译优化后仍有一次耗时 1,720 ms。

安装 Playwright 和 Chromium 后，可在临时副本上复测。把 `--before` 后的内容换成主文件中仅出现一次的首页正文。去掉 `--auto` 测手动编译，用 `--pause-ms 1200` 在每次编辑前停 1.2 秒。

```sh
python3 tools/benchmark_ui.py --auto
python3 tools/benchmark_ui.py --archive Gemma3-Report.zip --before "We present the newest" --auto --pause-ms 0
```

### 早期版本的编译对照

下表记录 [c221ade](https://github.com/Yang-Jiashu/OpenCoconut/commit/c221ade) 的整页快览和全文计时，未启用局部试排。

在同一台 Apple Silicon Mac 的 Chromium 中打开源码副本，等首轮编译结束后修改标题三次，每次等首页绘制完成再继续。下表为三次中位数，包含自动保存、等待输入结束、编译、本机传输和绘制。旧版为 [bef82ac](https://github.com/Yang-Jiashu/OpenCoconut/commit/bef82ac)。

| 文档 | 旧版看到新首页 | c221ade 快览 | c221ade 全文编译成功且首页绘制完成 |
| --- | ---: | ---: | ---: |
| [InstantGS](https://arxiv.org/abs/2612.29510) · 16 页 | 2.08 秒 | 0.85 秒 | 1.88 秒 |
| [Llama 3](https://arxiv.org/abs/2407.21783) · 93 页 | 12.34 秒 | 1.63 秒 | 6.28 秒 |

首次打开多文件或较长的主稿会尝试快览首页。手动和自动编译都支持快览。编辑至少 12 页的文档时，视口中心位于前 1/3 且不超过第 12 页，才尝试提前排版到当前页。快览最多占用一个额外的 Tectonic 进程，只用本机已缓存的宏包，限时 2.8 秒。原始模式、缺包、超时或资源不足时直接等全文。

**快览中的交叉引用和页码可能变化。** 下载始终使用最后一次编译成功的完整 PDF。浏览器对部分超过 3200 万像素的位图及透明遮罩生成约 300 万像素的预览副本，缓存上限 16 MiB。原图、矢量图和下载文件保持不变。

### 本机编译耗时

在 macOS 26.3.1（Apple Silicon、Python 3.9.6、Tectonic 0.17.0）上，把三份 arXiv 源码包导入独立项目，分别测试首次排版、修改标题和原样重编。下表为本地编译调用的单次计时，已预热宏包，不含输入等待、HTTP 和浏览器绘制。实际速度取决于硬件、宏包、字体及图片。

| 技术报告 | 源文件数 | 本地输出 | 首次编译 | 修改标题后 | 内容未改，复用 PDF |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Llama 3](https://arxiv.org/abs/2407.21783v3) | 157 | 93 页 | 17.09 s | 6.01 s | 9 ms |
| [GPT-4](https://arxiv.org/abs/2303.08774v6) | 25 | 100 页 | 4.98 s | 3.25 s | 2 ms |
| [DeepSeek-V3](https://arxiv.org/abs/2412.19437v2) | 24 | 53 页 | 4.85 s | 3.35 s | 2 ms |

- **插图缓存**　对指定宽度、至少 100 万像素且格式受支持的 RGB 或 RGBA PNG，编译器在临时目录复用无损图片对象。缓存最多 32 张，合计不超过 16 MiB。换图后会重新检查，原文件保持不变。
- **文献核对**　如果随稿的 `.bbl` 与上次 BibTeX 生成的文件完全一致，可以先试排一遍。只有新生成的文献、交叉引用等辅助文件也都与上次一致时才直接采用结果。否则继续多轮排版。
- **大图**　Llama 3 包中两张透明 PNG 合计超过一亿像素。复用无损图片对象后，同一份稿件的热编译中位数从 12.02 秒降到 6.02 秒，Tectonic 峰值常驻内存中位数从约 938 MiB 降到 273 MiB，各测三次。首次准备图片额外花费约 1.9 秒。对这三份报告，修改后的快速编译与相同兼容设置下的完整重编逐页比对，246 页的文本和 72 dpi 渲染结果一致。
- **边写边看**　保存新内容会取消同一项目已过期的编译。引用、目录和页码等辅助文件发生变化时会继续排版。PDF 先绘制可见区域，再沿滚动方向预绘。切换文档或放大时，有标记的旧画面会保留到新页就绪。文件树只生成视口附近的行。
- **依赖复用**　完整排版成功后记录 Tectonic 实际读取的文件。同一分钟内，撤销、重做或修改未被引用的 `.tex` 时，若依赖核对通过，可直接恢复完整 PDF 和对应的 SyncTeX 定位。新建、删除、重命名文件或改动图表、文献和样式都会触发重新检查。原始模式不使用版本回放。按住 Shift 点「编译」可完整重编。
- **缓存上限**　所有项目和近期版本共享 4 个位置。临时 PDF 合计上限 96 MiB，单份 32 MiB。辅助文件和无损图片缓存各有 16 MiB 总预算。浏览器最多保留 3 张缩略画面。重开时先核对项目文件，只有匹配相同 PDF 标识才复用画面。跨分钟会在后台重新核对。退出服务会释放缓存。

**复用能省多少时间？** 在 Apple M5 上对 [InstantGS 的 16 页源码](https://arxiv.org/abs/2612.29510)做 6 轮交错测试。每轮修改标题并从 PDF 首页提取文字核对。与 [da37e70](https://github.com/Yang-Jiashu/OpenCoconut/commit/da37e70) 相比，复用反向引用文件 `.brf` 后，热编译从两遍排版降到一遍，中位数从 1,660 ms 降到 1,004 ms。撤销和重做各 6 次，12 次命中已编译版本，恢复中位数为 7.8 ms。计时范围为后端收到编译任务到返回完整 PDF 文件，排除保存、传输和浏览器绘制。新内容需要重新排版，跨分钟、超出缓存或无法验证时也会重编。

### 导入 arXiv 与复测

从论文页面下载 **TeX Source**，把 `.tar.gz`、`.tgz` 或 ZIP 拖入主页。只打开可信项目。下面的命令用临时副本修改标题，退出时清理。首轮可能需要联网下载宏包，建议再运行一轮。Windows 用 `py -3` 替换 `python3`。

```sh
python3 -X utf8 tools/benchmark.py --archive "2407.21783.tar.gz" --runs 3
python3 -X utf8 tools/benchmark.py --archive "2612.29510.tar.gz" --runs 6 --replay
python3 -X utf8 tools/benchmark.py --pages 20 --runs 7 --replay
```

第一条要求主文件中有独立行开头的 `\title{...}`，请将文件名换成本机下载路径。第二条使用仓库生成的多文件示例。

**兼容排版**只对带有配套 `.bbl` 的部分源码包生效。缺失 BibTeX 数据库时会尝试使用作者提供的文献表。已识别的 pdfTeX 专用字距、字体、中文环境、EPS 配套 PDF 等设置只在临时副本上调整。点击预览栏「兼容排版」可查看本次调整，或切回「原始模式」。源文件和源码导出保持原样。字体、分页和图表可能与 arXiv 发布版不同，新增引用还需要相应的文献数据库。

按住 **Shift** 点击「编译」可绕过编译及大图缓存，按当前排版模式完整重编。提交前请核对参考文献、公式、图表和页数。

## 顶会模板与 CFP

打开 **顶会模板与 CFP**，按会议名、年份或研究领域筛选。CFP 即 Call for Papers（征稿通知）。点「投稿要求」可以查看作者指南、核对日期和规则摘要。

1. 从目标届次的官方入口下载 LaTeX 作者包。如果网页打开的是 GitHub 仓库，按会议说明选择相应版本。
2. 点「导入已下载的模板 ZIP」，或把解压后的项目文件夹拖入主页。项目会导入为本地副本。
3. 确认主文件和评审版本，先编译一次原模板，再替换正文、图表与引用。仅含样式的包可在已有项目左侧「上传」中解压。

**ICCV 2027** 已发布[征稿通知](https://iccv.thecvf.com/Conferences/2027/CallForPapers)。截至 2026-12-28 核对时，当届作者包尚待公布。下表将 ICCV 2025 单列为往届参考。已在 macOS 上实际导入并编译 ICCV 2025 和 CVPR 2027 的官方 ZIP，两份示例均生成 5 页 PDF。

<!-- venues:begin -->

| 会议 | 征稿通知 | 模板或作者包 | 核对日期 |
| --- | --- | --- | --- |
| ICCV 2027 | [CFP](https://iccv.thecvf.com/Conferences/2027/CallForPapers) | 待公布 | 2026-12-28 |
| CVPR 2027 | [CFP](https://cvpr.thecvf.com/Conferences/2027/CallForPapers) | [LaTeX ZIP](https://media.eventhosts.cc/Conferences/CVPR2027/author-kit-CVPR2027-v1-latex.zip) | 2026-12-28 |
| ECCV 2026 | [CFP](https://eccv.ecva.net/Conferences/2026/CallForPapers) | [模板入口](https://github.com/paolo-favaro/paper-template) | 2026-12-28 |
| ACL 2027 | [CFP](https://2027.aclweb.org/calls/main/) | [模板入口](https://github.com/acl-org/acl-style-files) | 2026-12-28 |
| AAAI 2027 | [CFP](https://aaai.org/conference/aaai/aaai-27/main-technical-track-call/) | [模板入口](https://aaai.org/authorkit27/) | 2026-12-28 |
| ICLR 2027 | [CFP](https://iclr.cc/Conferences/2027/CallForPapers) | [LaTeX ZIP](https://media.iclr.cc/Conferences/ICLR2027/iclr-2027-style-files.zip) | 2026-12-28 |
| ICML 2027 | [CFP](https://icml.cc/Conferences/2027/CallForPapers) | [LaTeX ZIP](https://media.icml.cc/Conferences/ICML2027/styles/icml2027.zip) | 2026-12-28 |
| KDD 2027 | [CFP](https://kdd2027.kdd.org/research-track-call-for-papers/) | [模板入口](https://www.overleaf.com/latex/templates/association-for-computing-machinery-acm-sig-proceedings-template/bmvfhcdnxfty) | 2026-12-28 |
| SIGGRAPH 2027 | [CFP](https://s2027.siggraph.org/program/technical-papers/) | [模板入口](https://www.siggraph.org/preparing-your-content/author-instructions/) | 2026-12-28 |
| EMNLP 2026 | [CFP](https://2026.emnlp.org/calls/main_conference_papers/) | [模板入口](https://github.com/acl-org/acl-style-files) | 2026-12-28 |
| NeurIPS 2026 | [CFP](https://neurips.cc/Conferences/2026/CallForPapers) | [LaTeX ZIP](https://media.neurips.cc/Conferences/NeurIPS2026/Formatting_Instructions_For_NeurIPS_2026.zip) | 2026-12-28 |
| ICCV 2025（往届） | [CFP](https://iccv.thecvf.com/Conferences/2025/CallForPapers) | [LaTeX ZIP](https://media.eventhosts.cc/Conferences/ICCV2025/ICCV2025-Author-Kit-Feb.zip) | 2026-12-28 |

<!-- venues:end -->

<details>
<summary>查看会议目录截图</summary>

![可按年份和研究领域检索的会议目录](conferences.png)

</details>

会议条目按届次由社区维护，页面不会自动抓取变更。投稿前请复核当届官网。**通用起稿**另提供空白文档、英文期刊、双栏会议和中文报告，适合起草，不能替代会议的正式样式。

## 导入与保存

| 你的材料 | 在哪里操作 | 原文件会怎样 |
| --- | --- | --- |
| Overleaf ZIP、arXiv `.tar.gz` 或 `.tgz`、项目文件夹或单个 `.tex` | 主页「导入项目」，也可直接拖入 | 默认复制到 `~/OpenCoconut Projects/`，重名时创建新副本 |
| 现有本地或 Git 项目 | 「导入项目 → 直接打开本地主文件」 | **直接保存到原目录**，适合配合 Git 管理 |
| 补充的 `.sty`、`.cls`、`.bib`、字体或图表 | 左侧文件树「上传」或拖到指定目录 | 追加到当前项目。同名文件不会被覆盖 |
| 需要交付或备份的论文 | 顶栏「项目工具 → 导出 ZIP」或预览栏「下载 PDF」 | 导出可见项目文件或最后一次成功编译的 PDF |

- 点击左上角的椰子图标，保存并回到项目列表。可以搜索、排序、置顶、重命名和归档。项目改名仅修改显示名，归档不会删除文件。文件树中删除的文件可从回收站还原。
- 文件树以主文件所在目录为范围。建议把主文件放在项目根目录。有多个入口时，可用「直接打开本地主文件」指定要编译的 `.tex`。
- 只编辑 UTF-8 文本，单个文本上限 8 MiB。普通文件和项目压缩包上传上限 256 MiB，插图弹窗上传上限 128 MiB。ZIP 支持未加密的 Store 或 Deflate。项目压缩包解压后最多 1 GiB、10,000 项。隐藏文件、符号链接和回收站不进入导出包。

## 编辑与预览

- **布局**　拖动分隔线调宽，双击复位。顶栏三个按钮分别控制文件树、源码、PDF。整个页面可缩放至 70%–150%，右侧 PDF 还能单独缩放。
- **编译**　停笔约 120 毫秒后保存，连续输入时约每 1.2 秒触发一次保存。停笔后 200–400 毫秒自动编译，等待时间随上次编译耗时调整。失败时保留上一份 PDF 并显示日志。长文档只绘制视口附近的页。关闭「自动编译」仍会保存源码。
- **插入引用**　在源码栏点「引用」，按作者、题名、年份或引用键搜索项目里的多个 `.bib` 文件。用 ↑ ↓ 选择，按 Enter 在光标处插入引用或补全已有引用。检索上限为 24 个文件、约 419 万字符、5,000 条文献。
- **排查错误**　点击可识别的文件名与行号跳转并高亮。点击「AI 修复建议」会先展示报错及附近最多三行源码。核对模型和内容后确认发送，审阅回复后再决定是否替换。也可展开原始日志自行处理。
- **插图**　点击「插图」或拖入 PDF、PNG、JPEG。多页 PDF 可以选页、框选裁剪并设置宽度。生成的 `\includegraphics` 引用原文件，保留矢量内容。裁剪只限制显示范围，不能用于擦除敏感信息。

| 操作 | macOS | Windows / Linux |
| --- | --- | --- |
| 立即编译 | ⌘ Enter | Ctrl Enter |
| 忽略缓存完整编译 | ⌘ Shift Enter | Ctrl Shift Enter |
| 查找和替换 | ⌘ F | Ctrl F |
| 切换注释 | ⌘ / | Ctrl / |
| 加粗、斜体 | ⌘ B、⌘ I | Ctrl B、Ctrl I |
| 撤销 | ⌘ Z | Ctrl Z |

## 项目工具

### 写作与篇幅

- 输入 `\cite{` 或 `\ref{`，用 ↑ ↓ 选择，按 Enter 或 Tab 插入。Esc 收起，Ctrl+空格重新打开。也可以点「引用」按题名、作者或年份搜文献。
- 输入时会检查括号、数学分隔符和环境配对。点击底栏红色提示逐个定位。宏展开、缺包等问题需要正式编译确认。
- 底栏显示当前文件的估算字词数。点它或「项目工具 → 篇幅与字数统计」查看全文、分文件统计和上次成功生成的 PDF 页数。统计沿主文件中的 `\input` 和 `\include` 查找正文，每个文件只算一次。中日韩文字按字、其他语言按词，排除常见公式和参考文献。动态宏和超大文件可能漏计，投稿请按会议要求复核。

### 历史、批注与协作

1. 在「历史版本与回滚」给当前文件命名存档，或选一个自动版本。右侧可以和当前稿或另一版本比较。「回滚到此版本」只改这一份文件，回滚前的内容也会保留。
2. 划选原文，点「批注」留言或提出替换建议。未划选时使用光标所在行。在「批注与修订」定位原文、处理待办或查看已处理记录。普通输入直接保存，只有「提出修订」的内容需要接受后才写入正文。
3. 打开目标 `.tex` 或 `.bib`，选「邀请协作 → 共享当前文件」。同一台电脑可在另一个浏览器打开复制的链接。来宾能读写该文件和查看批注，但不能审批修订、浏览其他文件、编译、使用 AI 或操作同步。签名由参与者填写，只和信任的人共享。
4. 编辑器约每 2 秒检查一次更新，窗口重新获得焦点时也会检查。若双方同时改了同一文件，点「对比并合并」，在右栏整合两份内容后保存。也可先点「复制本地草稿」另存，再点「填入磁盘版本」，核对后保存。
5. 结束时点「停止共享」。每次只能共享一个文件，关闭对话框仍会继续共享。退出应用、超过 8 小时或文件被外部替换后，需重新邀请。

异地协作需要安全隧道。已有 SSH 访问权限的合作者可在自己的电脑运行 `ssh -N -L 127.0.0.1:PORT:127.0.0.1:PORT user@host`，把两个 `PORT` 替换成邀请窗口里的同一个协作端口，再打开完整邀请链接。**只转发协作端口，切勿转发编辑器主页端口。** OpenCoconut 不托管云端房间，也不做逐字符自动合并。

历史按项目内路径保存，改名后原有记录仍在旧路径下。每个项目最多保留 320 个版本，其中最多 80 个命名版本，压缩快照共 96 MiB。较早的自动版本会轮换。历史和批注位于项目的 `.opencoconut/`，不会进入应用导出的 ZIP 或内置 GitHub 同步。使用外部 Git 时请把该目录加入 `.gitignore`。交稿前可用「项目工具 → 导出 ZIP」备份所有可见文件。

### Zotero 和 GitHub

- **Zotero**　启动桌面版，在「设置 → 高级」开启[允许本机应用与 Zotero 通信](https://www.zotero.org/support/dev/web_api/v3/local_api)。在「Zotero 文献同步」选定项目内的 `.bib`，检索个人库，勾选并预览后确认写入。以后点「刷新已关联文献」更新。引用键采用 `zotero_条目ID`，手动改过、缺失或重复的条目会跳过。只从本机读取文献信息，不回写 Zotero，不导入附件和笔记。
- **GitHub**　用「直接打开本地主文件」选择已有可信 Git 克隆根目录的 `.tex`。`origin` 需指向 GitHub.com。先用 [`gh auth login`](https://cli.github.com/manual/gh_auth_login) 登录，或在未安装 gh 时使用支持的系统 Git 凭证助手。应用通过 HTTPS 同步当前同名分支。导入 ZIP 会生成副本，无法保留原仓库连接。
- 打开「GitHub 双向同步」先看本地状态。点「检查远端差异」后，可以快进拉取，或勾选文件、写提交说明、核对仓库与清单后推送。不会强制推送。分支分叉、暂存区有改动或提交包含不支持的文件时，请在外部 Git 客户端处理。推送到公开仓库前务必核对论文和图表的公开范围。

## 写作 Skills

从主页、「项目工具」或「AI 助手」右上角打开**模型设置**。一处保存，所有项目的润色、提问、评审和报错修复都用所选模型。未配置时保留 Codex CLI 选项。

| 服务 | 填法 |
| --- | --- |
| [Ollama](https://docs.ollama.com/api/chat) | 先启动本机 Ollama，选择 Ollama，保留 `http://127.0.0.1:11434`，填写已安装的本地模型名。本机默认服务可留空密钥。 |
| [DeepSeek](https://api-docs.deepseek.com/) 或 [OpenAI](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) | 选择服务，填写支持 Chat Completions 的模型 ID 和自己的 API Key。 |
| 自定义 · OpenAI 兼容 | 填写服务基地址和模型 ID，按需提供密钥。程序会追加 `/chat/completions`。远程服务须使用 HTTPS。 |
| [Codex CLI](https://developers.openai.com/codex/cli/) | 安装并登录，模型名可留空沿用默认值。 |

在源码或 PDF 上划选文字，点击「✦ Skills」。可选择润色、摘要重写、精简、模拟评审、证据检查、LaTeX 排错或会议投稿检查。选定目标会议后，可以展开查看本次检查使用的规则。只读检查不会替换正文，编辑类建议需点击「替换选区」才会写入。PDF 选文只有在当前源码中唯一匹配且预览最新时才可直接替换。

**发送和密钥**　保存设置、选中文字和编译都不会请求模型。确认发送时，助手把指令、选段或日志及补充要求发到显示的目标，云端服务可能收费。发送前请核对未公开材料和会议政策。

服务、地址和模型名保存在本机应用数据目录。手填密钥仅保存在服务进程内存中，退出后失效。切换服务或基地址时请重新填写密钥。也可先保存目标，再设置 `OPENCOCONUT_AI_KEY` 并重启服务。环境密钥绑定原服务和地址，勾选清除密钥并保存后不再自动加载。

## Codex 插件

让 Codex 调用正在运行的 OpenCoconut。插件通过本机 MCP 连接编辑器，复用共享选区、修改确认、编译队列、PDF 预览和双工打断。单独使用插件无需麦克风或语音密钥。

**安装一次**　准备好 `python3` 和支持 `codex plugin` 的 Codex CLI。在含有 `.agents/plugins/marketplace.json` 的 OpenCoconut 项目根目录执行以下命令。[Codex 本地插件文档](https://developers.openai.com/codex/plugins/build/)

```sh
codex plugin marketplace add .
codex plugin add opencoconut@opencoconut-local
```

1. 打开论文，选中一段源码或放好插入光标。点「项目工具 → Codex 插件」，核对上方内容，点「允许 Codex 调用」。
2. 在 Codex 新对话中说“用 OpenCoconut 润色共享段落，保留公式和引用，给我看差异”。回编辑器核对，点「确认应用」才会写入。
3. 再说“用 OpenCoconut 编译并翻到第 2 页”。要同时通话，点「显示语音」，配置内置语音服务并开始对话。可以插话，也可以让 Codex “打断当前回答，翻到第 1 页”。

**共享范围**　同一系统用户下获得本机授权文件的进程可以调用工具。共享文本可发送给 Codex。插件不传音频、PDF 图像或语音密钥。换段后点「共享当前选区或光标」。重新共享、修改源码或打断后，先前读取的选区凭据失效。工具不提供直接写文件或操作桌面的能力。

点「断开 Codex」保留内置通话，关闭面板会同时结束通话。CPM-o Desktop 外部连接和 Codex 需二选一。要卸载插件，执行 `codex plugin remove opencoconut@opencoconut-local`。

**验证**　安装 Playwright、Chromium 和编译环境后，运行 `python3 tests/browser/codex_plugin.py --codex-cli`。测试用隔离配置启动 Codex 和编辑器，模拟语音事件，实际编译两页示例，不请求在线模型。

## 语音改稿

### 在编辑器中直接通话

1. 在「模型设置 → 实时语音设置」选择服务，填写密钥或自托管地址。语音模型和文字助手分别配置。
2. 选中源码或把光标放在插入点，点「语音」核对共享内容和模型。内置 MiniCPM-o 和 OpenAI Realtime 默认勾选「说“确认”后应用并编译」。语音模型可能听错口令，也不会验证声纹或身份。周围嘈杂时，建议在开始前取消勾选。
3. 点「开始对话」并允许使用麦克风。试着说“把这段缩短三分之一，保留公式和引用”或“在这里写一个交叉熵公式”。
4. 等侧栏显示建议，核对差异。启用语音确认时，再对着麦克风单独说一次“确认”或“放弃”。即使已关闭自动编译，说“确认”也会立即写入本次通话的建议并在后台编译。编译时可继续通话、翻页。
5. 说“编译成功了吗”或“翻到第二页”检查结果。说“结束通话”可关闭麦克风。

随时可以点「确认应用」或「放弃」。手动改过的建议只能用按钮处理。写入后可在编辑器撤销。Codex 和 CPM-o Desktop 的外部工具不能确认建议或打开编辑器的麦克风。

### 切换共享段落

应用建议后，编辑器只会继续共享本次通话中由语音模型直接改写的文字，不会自动扩大选区。要换段，先选中目标，再点「共享当前选区或光标」。每次最多共享 6,000 个字符。

通话前勾选「允许语音定位并共享本项目的选段」，可说“定位论文标题定义”“找引言”“下一段”或“选中第 12 行所在段落”。定位器在本机查找项目的 TeX 文件，只把命中的选段交给语音模型。重名时看侧栏列表，再说“定位第二个”。关闭此选项时只在本机定位，点「共享当前选区或光标」才能改新位置。授权仅对本次通话有效，连接 Codex 时不可用。

- 只想隐藏标题，说“去掉标题文字”。编辑器保留 `\title{}`，模板仍可调用它。“删除标题定义”会提议删除整条命令，部分模板的 `\maketitle` 会因此报错。先看红色删除范围，再单独说“确认”。
- 开启语音确认时，单独说“回退”或“重做”即可执行并重新编译。还有待审建议时，“回退”只放弃当前建议。也可以点「撤销改稿」或「重做」。
- 当前文件最多保留 32 次连续的语音修改。手动编辑、换文件、关闭面板或开始新通话后，点「查看历史版本」核对更早的改动。不会替你撤销键盘输入。

定位器不执行 TeX 宏。它查找当前文件、主文件和项目中的其他 `.tex`、`.ltx` 文件，最多 96 个文件、共 300 万个字符，单文件上限 125 万个字符。检索不完整时须选定候选。可直接在语音面板的定位框中输入宏名、标签或原文关键词。

**复测语音确认**　运行 `python3 tests/browser/voice_review.py`。测试用合成音频和模拟模型调用驱动编辑器，实际编译并核对 PDF 公式。打印的耗时从编辑器收到确认工具调用算到写入并返回，不含语音识别、推理、网络和编译时间。

### 用语音定位、改稿和试编译

在内置 CPM-o 或 OpenAI Realtime 通话前，勾选「允许语音定位并共享本项目的选段」。需要复杂改写时，再勾选「本次通话用文字助手后台改稿」，核对模型和地址。只处理已经共享的选区时，可以关闭跨文件共享。

| 可以这样说 | 编辑器如何处理 |
| --- | --- |
| “打开 methods.tex” | 只打开项目里的文件。指定“第十二行”可以选中一行。 |
| “把第二个公式里的平方改成立方” | 按当前文件的行间公式源码块计数，和 PDF 编号可能不同。跨文件可说“定位公式标签 eq:power”。 |
| “把包含 baseline 的段落精简一半” | 同名时先列出候选。说“定位第二个”继续，核对后再确认。 |
| “修复第一个编译错误” | 根据当前版本的报错定位文件和行。简单错误在本机生成建议，其余交给已授权的文字助手，或提示语音模型起草。 |

收到语音模型的 paper_task 调用后，编辑器在本机副本试编译，检查公式环境和引用等常见遗漏。通过后仍要核对内容，单独说“确认”才会写入并正式编译。需要回退就说“撤销”。只定位、删除预览、听写和快速润色等工具有各自的流程。语音模型可能听错、选错工具或没有调用工具，试编译也无法证明论文内容正确。

「试编译失败时让文字助手再修一次」默认关闭。开启后，仅当报错指向建议内部时，编辑器才会向同一文字助手额外提交一次原选段、要求、失败建议、错误类别和相对行号，可能额外计费。不会附上整份日志或相邻正文。失败时保留原稿，点「打断」可取消尚未完成的任务。

试编译使用已缓存的宏包，限 96 MiB、4,096 个目录项和 30 秒。大型项目可能需要等待。首次使用可先完成一次常规编译以缓存宏包。离线测试可运行 `python3 tests/browser/voice_agent.py` 和 `python3 tests/browser/voice_tasks.py`，两者模拟模型的工具调用，使用真实 TeX 和 PDF。

### 边说边改

使用内置 CPM-o 或 OpenAI Realtime 时，可在开始通话前勾选「本次通话用文字助手后台改稿」，核对文字助手的模型和地址。默认关闭，每次通话需单独启用。在「模型设置」中可以更换文字助手。

语音模型可以直接转交改写要求，编辑器把已共享的选段与要求发给文字助手。等待时可继续说话、翻页或查询状态。补充要求时可说“改成缩短四分之一，仍然保留全部引用”。新任务替换旧任务。点击「取消改稿」、切换共享选区、改动源码或结束通话会丢弃未返回的结果。已发出的请求仍可能计费。

后台返回的建议只在编辑器展示。应用后如需让语音模型读取新文字，点「共享当前选区或光标」。点「打断」会停播并丢弃尚未返回的后台改稿，已经展示的差异仍可核对。只想取消后台任务时可以点「取消改稿」。

### CPM-o 内置双工

在「语音 → 设置」选「CPM-o 内置双工」。编辑器内置了 [CPM-o Desktop 的协议编解码和音频队列](../third_party/cpmo/README.md)。无需安装桌面客户端，也不需要 Codex。模型服务需另行配置。

- **ModelBest**　填写有 MiniCPM-o 5.5 权限的密钥。密钥只保留在页面内存。切换并保存其他服务或刷新页面会清除密钥。
- **自托管**　先启动兼容 semantic-v5 的双工模型服务，再填它的 WebSocket 地址，例如 `ws://127.0.0.1:8000/v1/realtime`。该地址仅为示例。直连 worker 时保持「使用排队网关」关闭。使用会发送 `session.queue_done` 的网关时勾选它。远程地址须使用 WSS。当前浏览器直连要求端点支持无额外鉴权头的连接。只使用受信任的服务，勿将密钥放进地址。编辑器不会向它转发 ModelBest 密钥。

保存后选中段落，点「开始对话」。插话时，本机音频线程先压低播报音量，服务发出让位信号后停止播放。若环境噪声造成音量波动，可在语音设置中关闭「插话时自动压低助手音量」。点「打断」会立即停播并要求下一帧优先听你说。

**本地复测**　安装 Playwright 和 Chromium，准备好编译环境后，用 `python3 tests/browser/minicpm.py` 测试合成音频的音量变化。用 `python3 tools/benchmark_duplex.py` 对比两次工具调用与一次联合调用。脚本在临时 18 页论文中修改第 16 页，从发出工具指令计时到新页面绘制，再核对文字。每种方式预热 2 次、计时 11 次。测试不启用真实麦克风和模型，结果不含语音识别、推理与网络耗时。

### 使用 CPM-o Desktop

由 [CPM-o Desktop](https://github.com/OpenBMB/CPM-o-Desktop/blob/main/docs/user-guide.zh-CN.md) 负责收音和打断。按官方向导配置语音端点和任务模型。MiniCPM-o 5.5 需要有效的实时端点及相应权限，协议选 `semantic-v5`。接入方式二选一。

- **前台工具**　将 [tools/cpmo_dynamic](../tools/cpmo_dynamic) 里的两个文件放到官方桌面版默认目录 `~/.cpm-harness/tools/dynamic/opencoconut/`。配置了 `CPM_DYNAMIC_TOOLS_DIR` 时用该目录下的 `opencoconut/`。在「能力 → 热注册」检查并批准装载，开启「前台」，再建启用工具调用的新会话。
- **MCP**　在编辑器「语音 → 设置」选 CPM-o Desktop，点「复制 MCP 配置」。在官方客户端「能力 → MCP 服务 → 添加 MCP 服务」粘贴并导入，按需批准工具请求。配置含本机路径，移动仓库后需重新复制。

选中源码，打开「语音 → 设置」，选择 CPM-o Desktop 并保存。点「允许桌面调用」，用桌面端说“读一下选中的公式，先别改”。工具可读已共享的选区、预览修改、编译、查状态、翻页和缩放，无法获得整页图像。改稿必须点「确认应用」。本机同一系统用户下的进程在授权期间可使用此通道。点「断开」撤销授权，另在桌面端结束语音。无需共享屏幕。请核对桌面端其他工具的权限以及模型的数据处理设置。

### 翻页与分享 PDF

通话时可直接插话、静音或点「打断」。试着说“跳到第 50 行”“选中当前段落”“编译后翻到第 3 页”或“放大 PDF”。编译和翻页可以一次完成，编译失败会保留原来的预览。要讨论图表，点「预览待分享的 PDF 页」，核对整页缩略图后确认发送。

麦克风音频及授权的材料会发送给所选服务，可能产生费用。模型不能自行截图、共享页面或操作其他应用。结束通话、关闭面板、切换文件或返回主页都会关闭麦克风。浏览器模式需本机地址或 HTTPS。

- **[OpenAI Realtime](https://developers.openai.com/api/docs/guides/realtime-webrtc/)** 默认模型为 `gpt-realtime-mini`，可更换。密钥保留到本地服务退出，也可用 `OPENCOCONUT_AI_VOICE_KEY` 启动时加载。
- **[CPM-o 内置双工 · ModelBest](https://platform.modelbest.cn/console/docs/api/o5_5)** 为实验性接入。按密钥的签发站点选择中国站（.cn）或[国际站（.ai）](https://platform.modelbest.ai/console/docs/api/o5_5)。切换站点需重新输入密钥，请确认有模型权限和可用额度。使用官方本地浏览器 WebSocket 鉴权，默认纯语音。需要看图时，通话前勾选「允许手动分享 PDF 单页」。确认后每秒发送同一张已选页面图像，停止共享后改为发送空白画面。静音时仍会发送静音数据，点「结束」断开。未使用摄像头。
- **验证与录屏**　已在 Edge 中用 ModelBest 中国站的 MiniCPM-o 5.5 实测两页示例。说“确认”后，源码和正式 PDF 中的 x² 均变为 x³。按麦克风活动估算，从开口到新版 PDF 首页显示约 1.57 秒，从说完算约 1.28 秒。仅测了一次，耗时会随语音分帧、网络、模型负载和稿件而变化。HTTP 401 表示鉴权失败，请核对平台与密钥。安装 Playwright 1.60+ 和 Chromium 后，在仓库根目录执行 `python3 tools/record_minicpm.py --check` 可离线检查示例、编译及录屏，需已缓存示例宏包。运行 `python3 tools/record_minicpm.py --output demo.webm` 可在隔离示例里自行通话。工具在输入密钥后开始录制浏览器页面，收到真实改稿调用并确认应用后才导出无声 WebM。录制期间请勿打开私人材料。

**想试试边听边改图？** [审稿人追问示例](../tools/demo/reviewer)包含三轮实测、分步提词和录制命令。用 `--scene reviewer --with-audio` 可以录下麦克风和助手声音，需要 FFmpeg。默认录屏保持静音。

## 常见问题

**首次启动失败？** 检查 Python 版本和应用目录的写入权限。运行 `python3 -X utf8 run.py --setup-only` 可单独验证依赖，Windows 将 `python3` 换为 `py -3`。需要访问 npm 和 GitHub Releases，首次编译还要能下载 Tectonic 宏包。校验失败时请检查网络或代理，勿跳过校验。

**没有弹出本地文件选择器？** Linux 可安装 Zenity、KDialog 或 Python Tk 支持。任何平台都可以在浏览器里导入文件夹副本。用 `--no-browser` 启动可手动打开终端地址。

**模板编译失败？** 先确认主文件和依赖是否完整，查看日志中最早的错误。引擎使用 `--untrusted`，单次超时 600 秒。需要 shell escape、Biber、特定系统字体或指定 TeX Live 版本的项目可能需要调整。Windows 若不能创建符号链接，会尝试在临时目录复制小项目，超过限制时回退到完整编译。请仅打开可信项目。

**更新会影响论文吗？** 默认论文目录与应用源码分开。Git 安装可退出服务后在仓库目录运行 `git pull --ff-only` 再启动。升级会沿用已有的 `OpenOverleaf Projects` 和旧设置目录，不会移动论文。新旧项目目录并存时，主页会列出两边的项目。下表为新安装的设置位置。

| 系统 | 设置位置 |
| --- | --- |
| macOS | `~/Library/Application Support/OpenCoconut/` |
| Windows | `%USERPROFILE%\AppData\Local\OpenCoconut` |
| Linux | `~/.local/state/OpenCoconut/` |

## 维护与许可

欢迎[补充会议条目、模板和 Skills](../CONTRIBUTING.md)或[报告规则变化](https://github.com/Yang-Jiashu/OpenCoconut/issues/new?template=venue.yml)。本地资源更新后在相应栏目点「刷新本地资源」。安装依赖后运行 `python3 -X utf8 -m unittest -v` 执行测试。用 Node.js 运行 `node --test` 验证前端。Windows 可用 `py -3` 替代 `python3`。

独立项目，与 Overleaf 无隶属关系，不连接 Overleaf 云端项目。应用代码采用 [MIT](../LICENSE) 许可。第三方引擎、浏览器组件与各会议模板遵循各自的许可证。

## 版本更新

从 [GitHub Releases](https://github.com/Yang-Jiashu/OpenCoconut/releases/latest) 下载名称以 OpenCoconut 开头的 ZIP，完整解压到可写文件夹。以前没有「版本与更新」的安装需要首次换用这个包，保留原项目目录即可。

主页底部的「版本与更新」显示当前版本。默认在启动时检查稳定版，每 24 小时最多一次。检查仅向 GitHub 请求公开发布信息。可改成仅手动检查，也可选择自动下载。点击「下载更新」后，等显示已准备好，再完全退出应用或停止本地服务，重新打开即可。无需卸载。检查和下载失败时可继续使用当前版本。

安装器核对 GitHub 提供的 SHA-256 和包内版本，准备好依赖后才切换启动目录。旧版文件、论文和设置保留。更新的是编辑器和编译服务。若发行说明要求升级原生窗口或启动器，请另存新版 ZIP 并从新目录启动。

如遇启动异常，在原始解压目录运行 `python3 run.py --original`，Windows 用 `py -3 run.py --original`。要恢复原始版本，可退出后把解压目录下的 `.opencoconut/current` 改名为 `current.bak`。请勿改动论文文件夹下的同名目录。Git 克隆默认仅手动检查，请先保存自己的修改，然后在源码仓库用 `git pull --ff-only` 更新。

### VS Code 插件

在扩展中搜索 [OpenCoconut](https://marketplace.visualstudio.com/items?itemName=Yang-Jiashu.opencoconut) 或输入 `@id:Yang-Jiashu.opencoconut` 安装。商店版由 VS Code 管理更新。也可以从 GitHub Releases 下载 `.vsix` 文件，选择「扩展 → … → 从 VSIX 安装」。

打开可信的本地项目，在主文件按 **⌘⌥Enter** 或 **Ctrl+Alt+Enter**。保存后自动编译，出错时保留上一版预览，在「问题」面板点错误可跳回源码。子文件可在开头写 `% !TeX root = ../main.tex` 指定主文件。

GitHub 下载版插件激活时每天检查一次正式版，确认后才安装。可关闭 `opencoconut.checkUpdates`，或运行 `OpenCoconut: Check for Extension Updates` 手动检查。项目管理、语音和 AI 改稿仍在桌面版使用。
