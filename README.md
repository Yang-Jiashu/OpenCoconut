<h1 align="center"><img src="frontend/assets/coconut.svg" width="46" alt="" align="absmiddle"> OpenCoconut</h1>

<p align="center"><strong>在本地写 LaTeX，边改边看 PDF。</strong>无需注册或订阅。</p>

<p align="center">
  <a href="https://github.com/Yang-Jiashu/OpenCoconut/releases/latest"><strong>下载正式版</strong></a> ·
  <a href="https://marketplace.visualstudio.com/items?itemName=Yang-Jiashu.opencoconut"><strong>VS Code 插件</strong></a> ·
  <a href="docs/guide.md#codex-插件"><strong>Codex 插件</strong></a> ·
  <a href="docs/guide.md">使用指南</a> ·
  <a href="README.en.md">English</a>
</p>

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/waves.png">
  <img src="docs/waves.gif" width="100%" alt="OpenCoconut 实录。把第 4 行的频率从 2 改为 5，再改为 3，右侧 PDF 自动更新标题、公式和波形。">
</picture>

<p align="center">改第 4 行的一个数字，标题、公式和波形一起更新。<a href="tools/demo/waves">查看示例源码</a></p>

## 打开第一篇论文

安装 [Python 3.9+](https://www.python.org/downloads/)，下载并解压 [`OpenCoconut-*.zip`](https://github.com/Yang-Jiashu/OpenCoconut/releases/latest)。首次启动和下载新宏包需要联网。

| macOS | Windows x64 | Linux |
| :---: | :---: | :---: |
| 双击 `启动.command` | 双击 `start.bat` | 运行 `sh start.sh` |

把 Overleaf 导出的**源码 ZIP** 拖到主页，继续写本地副本。编辑器自动保存并编译。新开一篇？先看 [ICCV、CVPR 等会议的模板与征稿通知](docs/guide.md#顶会模板与-cfp)。

**VS Code** 用户可单独安装[插件](https://marketplace.visualstudio.com/items?itemName=Yang-Jiashu.opencoconut)，打开主 `.tex` 文件，按 **⌘⌥Enter** 或 **Ctrl+Alt+Enter** 并排预览。以后保存就会刷新。

## 改完多久能看到新版 PDF？

| 确认修改后自动编译 | 新 PDF 首页显示耗时（中位数） |
| --- | ---: |
| [20 页测试稿](tools/benchmark.tex) | **389 ms** |
| 26 页 Gemma 3 技术报告演示稿 | **959 ms** |

在 Apple M5 上预热后各测 21 次，含保存、完整编译和首页绘制，不含导入和首次编译。[测试版本](https://github.com/Yang-Jiashu/OpenCoconut/commit/c801eef531d5aa25431d5a5560478b25ad19753b) · [复测方法](docs/guide.md#连续修改正文) · [逐次数据](docs/benchmarks/edit-latency.csv)

## 写论文时的三个快捷操作

- **跳回源码**　双击 PDF 就能定位到对应行。编译出错时，上一版 PDF 仍留在右侧。
- **补全引用**　输入 `\cite{` 搜文献，输入 `\ref{` 找图表和公式。也能[连接 Zotero](docs/guide.md#zotero-和-github)。
- **语音改稿**　选中一段，说“缩短三分之一，保留公式和引用”。看完差异说“确认”，立即写入并后台编译，期间可继续说话。[内置双工需配置模型](docs/guide.md#语音改稿)，服务商可能收费。

[启动帮助](docs/guide.md#快速启动) · [历史与回滚](docs/guide.md#历史批注与协作) · [贡献指南](CONTRIBUTING.md) · [MIT](LICENSE) · [CPM-o 组件许可](third_party/cpmo/README.md)

OpenCoconut 是独立项目，与 Overleaf 无隶属关系。
