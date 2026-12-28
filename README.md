# 🥥 OpenOverleaf

[![Desktop tests](https://github.com/Yang-Jiashu/OpenOverleaf/actions/workflows/checks.yml/badge.svg)](https://github.com/Yang-Jiashu/OpenOverleaf/actions/workflows/checks.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-13765d)](LICENSE)
**简体中文** · [English](README.en.md) · [贡献指南](CONTRIBUTING.md)

**在本地写 LaTeX 论文，边改边看 PDF。** 支持 macOS、Windows 和 Linux。打开项目就能编辑和编译，无需注册、购买会员或配置 AI。适合准备会议投稿、管理多篇论文，以及从 Overleaf 源码包继续写作。

[快速启动](#快速启动) · [编译速度](#编译速度) · [顶会模板与 CFP](#顶会模板与-cfp) · [导入与保存](#导入与保存) · [写作 Skills](#写作-skills) · [常见问题](#常见问题)

![编辑器实拍。左侧是项目文件树，中间是 LaTeX 源码，右侧是本地编译的 PDF](docs/editor.png)

## 快速启动

安装 [Python 3.9 或更新版本](https://www.python.org/downloads/)和现代浏览器。首次使用需要网络。可选用以下两种方式获取源码。

- **不使用 Git**　[下载源码 ZIP](https://github.com/Yang-Jiashu/OpenOverleaf/archive/refs/heads/main.zip)，解压到可写目录，再运行下表中的启动文件。
- **使用 Git**　在终端运行以下命令，然后按系统选择启动命令。

```sh
git clone https://github.com/Yang-Jiashu/OpenOverleaf.git
cd OpenOverleaf
```

| 系统 | 自动安装引擎的架构 | 如何启动 |
| --- | --- | --- |
| macOS | Apple Silicon、Intel | 双击 `启动.command`，或运行 `sh start.sh` |
| Windows | x64 | 双击 `start.bat`，或在 PowerShell 运行 `py -3 -X utf8 run.py` |
| Linux | x86_64、ARM64 | 在项目目录运行 `sh start.sh` |

启动器会检查本地依赖，缺少时从 npm 和 GitHub 下载指定版本的 CodeMirror、PDF.js 和 [Tectonic](https://github.com/tectonic-typesetting/tectonic/releases/tag/tectonic%400.17.0)，校验下载包后安装到应用目录。已有 `tectonic` 命令也可以直接使用。无需安装 Node.js、Docker 或完整 TeX Live。

浏览器会自动打开 `http://127.0.0.1:<随机端口>`。保持终端运行，退出时按 **Ctrl+C**。若没有自动打开，复制终端中的地址。可先点「新建项目 → 空白文档」测试编译。首次使用某个宏包时可能需要额外下载。

## 编译速度

每次打开新项目都会先完整编译。后续改正文时，编辑器会复用上次成功编译的辅助文件。对于适用的 BibTeX 项目，只有新旧参考文献、交叉引用、目录等辅助文件逐字节一致，才会省去额外排版。引用、页码等发生变化时会自动继续编译。

在 macOS 26.3.1（Apple Silicon、Python 3.9.6、Tectonic 0.17.0）上，用仓库自带的 20 页合成论文测试得到以下结果。

| 本机编译耗时 | [优化前](https://github.com/Yang-Jiashu/OpenOverleaf/tree/5848647) | 优化后 |
| --- | ---: | ---: |
| 修改正文，7 次中位数 | 353 ms | 302 ms |
| 内容不变，7 次中位数 | 352 ms | 0.6 ms（复用已有 PDF） |
| 新项目首次编译，单次 | 410 ms | 463 ms |

在仓库目录运行 `python3 -X utf8 benchmark.py --pages 20 --runs 7` 即可复测。Windows 可用 `py -3 -X utf8 benchmark.py --pages 20 --runs 7`。基准脚本在临时目录生成多文件论文，先预热宏包，再测本地编译调用，不含浏览器等待和绘制。硬件、图表复杂度、分页和参考文献都会影响结果。

- **无改动时**，同一分钟内对同一项目再次编译，检查文件变化后可复用最近一次成功的 PDF。如果浏览器已有这份文件，会跳过下载和重绘，并显示「已复用 PDF」。
- **缓存范围**仅限当前服务进程。最近一次编译的 PDF 和辅助文件各自最多缓存 8 MiB。超出限制仍可正常编译。含符号链接、无法追踪的依赖或大量文件时会跳过部分加速。
- **强制完整编译**可按住 Shift 点击「编译」。提交前或更换编译环境后，建议用它核对最终输出。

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

![可按年份和研究领域检索的会议目录](docs/conferences.png)

</details>

会议条目按届次由社区维护，页面不会自动抓取变更。投稿前请复核当届官网。**通用起稿**另提供空白文档、英文期刊、双栏会议和中文报告，适合起草，不能替代会议的正式样式。

## 导入与保存

| 你的材料 | 在哪里操作 | 原文件会怎样 |
| --- | --- | --- |
| Overleaf 源码 ZIP、项目文件夹或单个 `.tex` | 主页「导入项目」，也可直接拖入 | 复制到用户主目录下的 `OpenOverleaf Projects`，重名时创建新副本 |
| 现有本地或 Git 项目 | 「导入项目 → 直接打开本地主文件」 | **直接保存到原目录**，适合配合 Git 管理 |
| 补充的 `.sty`、`.cls`、`.bib`、字体或图表 | 左侧文件树「上传」或拖到指定目录 | 追加到当前项目。同名文件不会被覆盖 |
| 需要交付或备份的论文 | 顶栏「导出 ZIP」或预览栏「下载 PDF」 | 导出可见项目文件或最后一次成功编译的 PDF |

- 点击左上角 🥥 保存并回到项目列表。可以搜索、排序、置顶、重命名和归档。项目改名仅修改显示名，归档不会删除文件。文件树中删除的文件可从回收站还原。
- 文件树以主文件所在目录为范围。建议把主文件放在项目根目录。有多个入口时，可用「直接打开本地主文件」指定要编译的 `.tex`。
- 只编辑 UTF-8 文本，单个文本上限 8 MiB。普通文件和 ZIP 上传上限 256 MiB，插图弹窗上传上限 128 MiB。ZIP 支持未加密的 Store 或 Deflate，解压后最多 1 GiB、10,000 项。隐藏文件、符号链接和回收站不进入导出包。

## 编辑与预览

- **布局**　拖动分隔线调宽，双击复位。顶栏三个按钮分别控制文件树、源码、PDF。整个页面可缩放至 70%–150%，右侧 PDF 还能单独缩放。
- **编译**　停笔约 120 毫秒后保存，连续输入时约每 1.2 秒触发一次保存。停笔后 200–400 毫秒自动编译，等待时间随上次编译耗时调整。失败时保留上一份 PDF 并显示日志。长文档只绘制视口附近的页。关闭「自动编译」仍会保存源码。
- **插图**　点击「插图」或拖入 PDF、PNG、JPEG。多页 PDF 可以选页、框选裁剪并设置宽度。生成的 `\includegraphics` 引用原文件，保留矢量内容。裁剪只限制显示范围，不能用于擦除敏感信息。

| 操作 | macOS | Windows / Linux |
| --- | --- | --- |
| 立即编译 | ⌘ Enter | Ctrl Enter |
| 忽略缓存完整编译 | ⌘ Shift Enter | Ctrl Shift Enter |
| 查找和替换 | ⌘ F | Ctrl F |
| 切换注释 | ⌘ / | Ctrl / |
| 加粗、斜体 | ⌘ B、⌘ I | Ctrl B、Ctrl I |
| 撤销 | ⌘ Z | Ctrl Z |

## 写作 Skills

可选安装并登录 [Codex CLI](https://developers.openai.com/codex/cli/)，确保启动编辑器的终端能找到 `codex` 命令。macOS 还会尝试查找 ChatGPT 客户端内的 CLI。

在源码或 PDF 上划选文字，点击「✦ Skills」。可选择润色、摘要重写、精简、模拟评审、证据检查、LaTeX 排错或会议投稿检查。选定目标会议后，可以展开查看本次检查使用的规则。只读检查不会替换正文，编辑类建议需点击「替换选区」才会写入。PDF 选文只有在当前源码中唯一匹配且预览最新时才可直接替换。

**隐私**　编辑器只监听本机回环地址。普通保存和编译不调用 AI。点击「发送给 Codex」会提交所选内容或日志、指令和补充要求，并可能使用账号额度。发送前请检查未公开材料、个人路径和会议的 AI 使用政策。

## 常见问题

**首次启动失败？** 检查 Python 版本和应用目录的写入权限。运行 `python3 -X utf8 run.py --setup-only` 可单独验证依赖，Windows 将 `python3` 换为 `py -3`。需要访问 npm 和 GitHub Releases，首次编译还要能下载 Tectonic 宏包。校验失败时请检查网络或代理，勿跳过校验。

**没有弹出本地文件选择器？** Linux 可安装 Zenity、KDialog 或 Python Tk 支持。任何平台都可以在浏览器里导入文件夹副本。用 `--no-browser` 启动可手动打开终端地址。

**模板编译失败？** 先确认主文件和依赖是否完整，查看日志中最早的错误。引擎使用 `--untrusted`，单次超时 600 秒。需要 shell escape、Biber、特定系统字体或指定 TeX Live 版本的项目可能需要调整。Windows 若不能创建符号链接，会尝试在临时目录复制小项目，超过限制时回退到完整编译。请仅打开可信项目。

**更新会影响论文吗？** 默认论文目录与应用源码分开。Git 安装可退出服务后在仓库目录运行 `git pull --ff-only` 再启动。项目索引、布局和默认 Skill 保存在对应的用户目录中。

| 系统 | 设置位置 |
| --- | --- |
| macOS | `~/Library/Application Support/OpenOverleaf/` |
| Windows | `%USERPROFILE%\AppData\Local\OpenOverleaf\` |
| Linux | `~/.local/state/OpenOverleaf/` |

## 维护与许可

欢迎[补充会议条目、模板和 Skills](CONTRIBUTING.md)或[报告规则变化](https://github.com/Yang-Jiashu/OpenOverleaf/issues/new?template=venue.yml)。本地资源更新后在相应栏目点「刷新本地资源」。安装依赖后运行 `python3 -X utf8 -m unittest -v` 执行测试。可选用 Node.js 运行 `node --test tests/scheduling.test.js` 验证连续输入和编译调度。Windows 可用 `py -3` 替代 `python3`。

独立项目，与 Overleaf 无隶属关系，不提供多人实时协作或 Overleaf 云同步。应用代码采用 [MIT](LICENSE) 许可。第三方引擎、浏览器组件与各会议模板遵循各自的许可证。
