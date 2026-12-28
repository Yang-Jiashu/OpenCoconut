# 🥥 OpenOverleaf

**简体中文** · [English](README.en.md) · [使用指南](docs/guide.md) · [贡献指南](CONTRIBUTING.md) · [MIT](LICENSE)

**在本地写 LaTeX 论文，边改边看 PDF。** 无需注册或订阅。自动保存、编译，出错时保留上一次成功的 PDF。

**边打字边试排**　在 93 页 Llama 3 报告上[连续改标题](docs/guide.md#编译速度)，局部预览中位数约 30 毫秒。全文在后台编译。

![左侧是项目文件树，中间是 LaTeX 源码，右侧是 PDF 预览](docs/editor.png)

## 快速启动

安装 [Python 3.9 或更新版本](https://www.python.org/downloads/)，[下载源码 ZIP](https://github.com/Yang-Jiashu/OpenOverleaf/archive/refs/heads/main.zip) 并解压到可写目录。

| 系统 | 在解压后的目录中启动 |
| --- | --- |
| macOS | 双击 `启动.command` 或运行 `sh start.sh` |
| Windows x64 | 双击 `start.bat` |
| Linux | 运行 `sh start.sh` |

首次启动和编译需要联网下载依赖。浏览器会自动打开本地页面，使用时请保持终端运行。按 **Ctrl+C** 可退出。[启动或编译遇到问题？](docs/guide.md#常见问题)

## 开始写作

- **新建或导入**　从[会议模板](docs/guide.md#顶会模板与-cfp)起稿，或把可信的 Overleaf ZIP、arXiv 源码包、文件夹或 `.tex` 拖到主页。
- **编辑与预览**　按 **⌘ Enter** 或 **Ctrl Enter** 立即编译。点「定位 PDF」跳到排版位置，双击 PDF 回到源码。点击 🥥 返回项目列表。
- **AI 辅助（可选）**　选中源码或 PDF 文字，打开 [Skills](docs/guide.md#写作-skills) 润色或审稿。点击「发送给 Codex」才会提交内容，可能消耗账号额度。

导入会在主目录的 `OpenOverleaf Projects` 中创建副本。「直接打开本地主文件」会**修改原文件**。

OpenOverleaf 是独立项目，与 Overleaf 无隶属关系，不提供云同步或实时协作。
