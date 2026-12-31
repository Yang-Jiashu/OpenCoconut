<h1 align="center"><img src="frontend/assets/coconut.svg" width="46" alt="" align="absmiddle"> OpenCoconut</h1>

<p align="center"><strong>像 Vibe Coding 一样写论文</strong><br>
OpenCoconut 是一款开源的全双工 LaTeX 论文写作助手。<br>
一句话安排多处修改，随时打断。逐步核对差异，说“确认”就能看到更新的 PDF。</p>

<p align="center">
  <a href="https://github.com/Yang-Jiashu/OpenCoconut/releases/latest"><strong>下载桌面版</strong></a> ·
  <a href="https://github.com/Yang-Jiashu/OpenCoconut/releases/download/v0.3.0/VoicePlan.zip">下载语音示例</a> ·
  <a href="https://marketplace.visualstudio.com/items?itemName=Yang-Jiashu.opencoconut">VS Code</a> ·
  <a href="plugins/opencoconut">Codex 插件</a> ·
  <a href="docs/guide.md">使用指南</a> ·
  <a href="README.en.md">English</a>
</p>

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/reviewer.png">
  <img src="docs/reviewer.gif" width="100%" alt="把参考线从 1.5 秒降到 1 秒。核对源码差异并确认后，PDF 中的红柱从 2 根变为 9 根，第二页保留全部 21 条记录。">
</picture>

<p align="center">语音与模型为模拟，PDF 由编辑器实际编译。动图已剪辑，耗时见下表。<a href="tools/demo/reviewer">查看示例和复现方法</a></p>

## 一句话改三处

> “先把公式 eq:power 里的平方改成立方。再把含有 quadratic penalty 的那段改成三次惩罚，保留公式和文献引用。最后精简摘要，写明用了三次惩罚，保留实验数字。”

桌面版支持一次安排 **2–8 处修改**，可跨文件。每一步先在副本试编译，等你确认后才写入。正式编译通过，再处理下一处。说“暂停”可以改口，取消计划会保留已确认的改动。

把 [VoicePlan.zip](https://github.com/Yang-Jiashu/OpenCoconut/releases/download/v0.3.0/VoicePlan.zip) 拖到主页。通话前开启 **语音确认** 和 **定位并共享项目选段**。复杂改写建议再开启文字助手。[配置与复测](docs/guide.md#多步骤语音改稿) · [示例源码](tools/demo/plan)

## 试着打断 AI

把 [Reviewer.zip](https://github.com/Yang-Jiashu/OpenCoconut/releases/download/v0.3.0/Reviewer.zip) 拖到主页，选中 `main.tex` 两条 `VOICE` 注释之间的内容，打开[语音](docs/guide.md#语音改稿)。

> “中位数是 959 毫秒，能写稳定秒开吗？”<br>
> 趁助手还在解释，插一句“等一下，把参考线降到一秒，超过的标红。保留中位数，补上 P95 和超线次数，再改写结论。”

看完差异，单独说 **“确认”** 或 **“放弃”**。确认后说 **“翻到第二页”**，核对原始数据。图里有 9 次超过一秒，单看中位数就漏掉了这一点。

通话前开启[依据原文问答](docs/guide.md#长文档定位与追问)，问“第 3.2 节第二段讲了什么？”或“图 2 在哪一页？”。说“定位到图 2 的源码”可选中插图定义。优先查 LaTeX，默认不发图。识别画面中的图标需选择 [PDF 看图模型](docs/guide.md#pdf-看图)。

主页按 `/` 找项目。写作时按 `⌘ / Ctrl + P` 找文件，按 `⌘ / Ctrl + Shift + F` 搜论文。输入关键词、`图 2`、`第 3 节` 或 `#78`，回车跳到源码或 PDF。检索在本机完成，无需密钥。

## 在本地运行

安装 [Python 3.9+](https://www.python.org/downloads/)，下载并解压 [OpenCoconut 桌面版 ZIP](https://github.com/Yang-Jiashu/OpenCoconut/releases/latest)。首次启动和获取新宏包需要联网。

| macOS | Windows x64 | Linux |
| :---: | :---: | :---: |
| 双击 `启动.command` | 双击 `start.bat` | 运行 `sh start.sh` |

- **本地编辑**　导入 Overleaf 源码 ZIP，自动保存和编译。双击 PDF 跳回源码，输入 `\cite{` 搜文献。无需 AI 账号。
- **全双工语音**　在桌面版配置 MiniCPM-o 或 OpenAI Realtime。麦克风音频与共享内容会发往所选服务，可能产生费用。
- **插件**　[VS Code](https://marketplace.visualstudio.com/items?itemName=Yang-Jiashu.opencoconut) 保存后刷新并排预览。[Codex](plugins/opencoconut) 可在已授权的编辑器中提议修改、编译和翻页。

## 写入源码后，多久能看到 PDF？

| 测试文档 | 新版 PDF 首页显示耗时中位数 |
| --- | ---: |
| [20 页测试稿](tools/benchmark.tex) | **389 ms** |
| 26 页 Gemma 3 技术报告改编稿 | **959 ms** |

Apple M5 预热后各测 21 次。从模拟写入到新版首页显示，含保存、完整编译和绘制，不含语音、模型响应、导入或首次编译。[测试版本](https://github.com/Yang-Jiashu/OpenCoconut/commit/c801eef531d5aa25431d5a5560478b25ad19753b) · [复测方法](docs/guide.md#连续修改正文) · [逐次数据](docs/benchmarks/edit-latency.csv)

<details>
<summary>看一次本地编辑实录 · 改一个数字，标题、公式和波形同步更新</summary>

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/waves.png">
  <img src="docs/waves.gif" width="100%" alt="修改第 4 行的频率，标题、公式和波形随 PDF 刷新。">
</picture>

[波形示例源码](tools/demo/waves)
</details>

[顶会模板与征稿通知](docs/guide.md#顶会模板与-cfp) · [历史与回滚](docs/guide.md#历史批注与协作) · [贡献指南](CONTRIBUTING.md) · [MIT](LICENSE) · [CPM-o 组件许可](third_party/cpmo/README.md)

OpenCoconut 是独立项目，与 Overleaf 无隶属关系。
