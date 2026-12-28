# OpenCoconut 与 Overleaf

[项目首页](../README.md) · [本地实测](guide.md#编译速度)

## 同稿测速

[查看 20 页测试稿](../tools/benchmark.tex) · [用 XeLaTeX 在 Overleaf 打开这份公开测试稿](https://www.overleaf.com/docs?snip_uri=https%3A%2F%2Fraw.githubusercontent.com%2FYang-Jiashu%2FOpenCoconut%2Fmain%2Ftools%2Fbenchmark.tex&engine=xelatex) · [本地测试脚本](../tools/benchmark_ui.py)

这份合成稿包含公式、表格和跨页引用。上方链接使用 [Overleaf 官方导入功能](https://www.overleaf.com/devs) 获取仓库内的公开文件。登录后会创建测试项目，不会上传本地论文。

| 从点编译到新版全文 PDF 首页显示 | 7 次耗时（毫秒，按顺序） | 中位数 |
| --- | --- | ---: |
| OpenCoconut 本机 | 2437、1392、1992、1266、1810、1096、1201 | 1392 ms |
| Overleaf.com 云端 | 尚未实测 | — |

本机环境为 Apple M5、macOS 26.3.1、Chromium 149.0.7827.55 无头模式、Tectonic 0.17.0。此结果只描述该设备和测试稿。Overleaf.com 还受网络和服务负载影响。目前没有跨产品加速倍数。

### 复测方法

1. 两端使用同一个文件，关闭自动编译，停留在 PDF 首页。先编译原稿，确认有 20 页，首页显示 Revision 0，跨页引用已解析。
2. 依次把第二行 `\newcommand{\revision}{0}` 末尾的 0 改为 1 至 7，每次修改后点击普通编译。使用相同的浏览器和窗口大小。两端都保留编译缓存。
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
| 插入引用 | 点击「引用」可跨项目内的多个 BibTeX 文件搜索作者、标题、年份和引用键，按 Enter 插入 | [搜索参考文献](https://docs.overleaf.com/citing-and-references/adding-citations-and-references/searching-for-references) |
| 同步文献库 | 可手动导入文献，尚无 Zotero 账号连接和刷新 | [Zotero](https://docs.overleaf.com/integrations-and-add-ons/reference-manager-integrations/zotero) |
| 排查语法错误 | 点击编译报错跳转到源码，支持 AI 修复建议和确认替换。还缺输入时的语法标记 | [Code Check](https://docs.overleaf.com/troubleshooting-and-support/code-check) |
| 检查字数限制 | 尚无基于 TeXcount 的字数统计 | [Word Count](https://docs.overleaf.com/writing-and-editing/using-word-count) |
| 找回昨天的草稿 | 支持本次编辑的撤销、删除文件的回收站和手动导出 ZIP。还缺项目历史、版本对比和恢复 | [版本历史](https://docs.overleaf.com/writing-and-editing/history-and-versioning) |
| 与合作者一起改稿 | 本地单人编辑，尚无实时多人编辑、行内评论、接受或拒绝修订 | [协作](https://docs.overleaf.com/collaborating/collaborating-in-overleaf) · [修订](https://docs.overleaf.com/collaborating/track-changes) |
| 同步代码仓库 | 本地文件夹可以用外部 Git 工具管理。编辑器尚无仓库同步入口 | [Git 集成](https://docs.overleaf.com/integrations-and-add-ons/git-integration-and-github-synchronization/git-integration) |

个人写作优先建议补输入时的引用补全、实时语法检查、可回滚的本地版本历史。准备多人协作时，还需要设计身份验证、权限管理与编辑冲突处理。
