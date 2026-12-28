# OpenCoconut 与 Overleaf

[项目首页](../README.md) · [本地实测](guide.md#编译速度)

## 同稿测速

[查看 20 页测试稿](../tools/benchmark.tex) · [用 XeLaTeX 在 Overleaf 打开这份公开测试稿](https://www.overleaf.com/docs?snip_uri=https%3A%2F%2Fraw.githubusercontent.com%2FYang-Jiashu%2FOpenCoconut%2Fmain%2Ftools%2Fbenchmark.tex&engine=xelatex) · [本地测试脚本](../tools/benchmark_ui.py)

这份合成稿包含公式、表格和跨页引用。上方链接使用 [Overleaf 官方导入功能](https://www.overleaf.com/devs) 获取仓库内的公开文件。登录后会创建测试项目，不会上传本地论文。

同一台 Apple M5 Mac，使用相同的 20 页稿件，每次只更改版本号。关闭自动编译并保留缓存。**两端计时终点不同，不能用这两组数值计算加速倍数。**

| 2026-12-28 的测试 | 从点击编译开始，各轮耗时（毫秒） | 中位数 |
| --- | --- | ---: |
| OpenCoconut [8cccef1](https://github.com/Yang-Jiashu/OpenCoconut/commit/8cccef1)，第 1 组 | 403、370、354、357、372、372、355 | 370 ms |
| OpenCoconut 8cccef1，第 2 组 | 365、354、371、355、372、358、372 | 365 ms |
| OpenCoconut 8cccef1，第 3 组 | 413、354、371、372、354、396、387 | 372 ms |
| Overleaf.com，首次读取到新版首页文字 | 3854、中断、4259、4076、4234、4168、4568 | 4201 ms |

本机环境为 macOS 26.3.1、Chromium 149.0.7827.55 无头模式、Tectonic 0.17.0。本机从点击「编译」计时，直到新文档的首页画布绘制完成，并再等一帧。每组从新建项目开始，首编预热不计时，每次都核对新版首页文字和 20 页总页数。**21 次合并中位数为 371 ms**，包含保存、编译、传输和绘制。每次修订都生成新 PDF。

同机同一时段穿插复测 [da37e70](https://github.com/Yang-Jiashu/OpenCoconut/commit/da37e70)，两组共 14 次，中位数为 380 ms。此前另一时段的 7 次本地记录为 1324、1228、967、1116、1068、1333、745 ms，中位数 1116 ms。系统负载会影响结果，跨时段的差距无法单独归因于本次优化。另见[复杂文稿和版本复用实测](guide.md#本机编译耗时)。

云端在 Edge 登录 Overleaf，使用 XeLaTeX。计时从触发 Recompile 开始，到通过浏览器辅助功能首次读到新版 Revision 编号并确认 20 页结束。第二轮计时连接中断，稍后可见 Revision 2，该轮未计入中位数。其余 6 轮含浏览器自动化、网络和轮询延迟，实际画面可能更早出现。这组数据无法单独衡量云端编译器耗时。

### 复测方法

1. 两端使用同一个文件，关闭自动编译，停留在 PDF 首页。先编译原稿，确认有 20 页，首页显示 Revision 0，跨页引用已解析。
2. 依次把`\newcommand{\revision}{0}` 末尾的 0 改为 1 至 7，每次修改后点击普通编译。使用相同的浏览器和窗口大小。两端都保留编译缓存。
3. 同机对照建议用同一帧率录屏，按点击到完整编译的新 PDF 首页出现对应版本号的帧差计时。记录每轮数据、失败和超时，再比较成功率和中位数。记录 Overleaf 的套餐、TeX Live 版本、引擎和网络环境。
4. 单独复测 OpenCoconut 时，可用下方命令。脚本在临时项目中点击编译，等新 PDF 的首页画布绘制好并跨过一次动画帧，再验证版本号和页数。保留保存、本地传输和绘制时间。首次打开、局部试排和首页快览均不计入。

```sh
python3 run.py --setup-only
python3 -m pip install playwright
python3 -m playwright install chromium
python3 tools/benchmark_ui.py
```

## 功能对照

下表按写论文时的操作整理。Overleaf 的部分能力受订阅、权限和部署方式影响，具体以各行的官方说明为准。

| 写作场景 | OpenCoconut 现状 | Overleaf 官方说明 |
| --- | --- | --- |
| 找到长稿中的章节 | 文件树下展开「文件大纲」，点击当前文件的章节标题跳转 | [文件大纲](https://docs.overleaf.com/navigating-in-the-editor/selecting-and-managing-files) |
| 从预览回到源文件 | 编译成功后双击 PDF 回到源码，在编辑栏点「定位 PDF」正向跳转 | [源码与 PDF 跳转](https://docs.overleaf.com/navigating-in-the-editor/working-with-the-pdf-viewer/moving-between-the-editor-and-pdf) |
| 插入引用 | 输入 `\cite{` 或 `\ref{` 补全，按作者、标题、年份或键搜索多个 BibTeX 文件 | [搜索参考文献](https://docs.overleaf.com/citing-and-references/adding-citations-and-references/searching-for-references) |
| 同步文献库 | 手动检索本机 Zotero 个人库，预览后写入或刷新项目中的 BibTeX | [Zotero](https://docs.overleaf.com/integrations-and-add-ons/reference-manager-integrations/zotero) |
| 排查语法错误 | 边写边检查括号、公式和环境配对，错误行标红。可从编译日志跳转或请求 AI 建议 | [Code Check](https://docs.overleaf.com/troubleshooting-and-support/code-check) |
| 检查字数限制 | 查看上次成功的 PDF 页数、当前文件和全文估算字词数。计数规则与 TeXcount 有差异 | [Word Count](https://docs.overleaf.com/writing-and-editing/using-word-count) |
| 找回昨天的草稿 | 按文件自动保存版本，支持命名、差异对比和单文件回滚 | [版本历史](https://docs.overleaf.com/writing-and-editing/history-and-versioning) |
| 与合作者一起改稿 | 单文件协作链接、选区批注、接受或拒绝修订。约 2 秒刷新，同时编辑有冲突时手动合并。异地需要安全隧道 | [协作](https://docs.overleaf.com/collaborating/collaborating-in-overleaf) · [修订](https://docs.overleaf.com/collaborating/track-changes) |
| 同步代码仓库 | 在已有 GitHub 克隆中检查远端、快进拉取或勾选文件提交推送 | [Git 集成](https://docs.overleaf.com/integrations-and-add-ons/git-integration-and-github-synchronization/git-integration) |

[查看项目工具的操作步骤和限制](guide.md#项目工具)
