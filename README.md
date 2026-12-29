# <img src="frontend/assets/coconut.svg" alt="" width="42" align="absmiddle"> OpenCoconut

**简体中文** · [English](README.en.md) · [使用指南](docs/guide.md) · [贡献指南](CONTRIBUTING.md) · [MIT](LICENSE) · [CPM-o 组件许可](third_party/cpmo/README.md)

**在本地写 LaTeX，边改边看 PDF。** 无需注册或订阅。自动保存、后台编译，出错时保留上一次成功的 PDF。

- **边打字边看**　在 93 页 Llama 3 报告上连续改标题，[局部试排中位数为 30 毫秒](docs/guide.md#编译速度)。
- **完整编译**　20 页测试稿改动后，从点编译到新版 PDF 首页显示，中位数为 **371 毫秒**。Apple M5，21 次。[同稿测速与 Overleaf 对照](docs/overleaf.md)
- **撤销与重做**　输入与近期版本一致时，可直接恢复完整 PDF 和源码定位。[复测方法](docs/guide.md#本机编译耗时)

![文件树、LaTeX 源码和 PDF 并排显示](docs/editor.png)

## 快速启动

安装 [Python 3.9+](https://www.python.org/downloads/)，[下载正式版 OpenCoconut ZIP](https://github.com/Yang-Jiashu/OpenCoconut/releases/latest) 并解压。首次启动和编译需联网下载依赖。

| 系统 | 在解压目录启动 |
| --- | --- |
| macOS | 双击 `启动.command`。macOS 12+ 装有 Swift 命令行工具时会生成 `OpenCoconut.app`，以后直接双击应用 |
| Windows x64 | 双击 `start.bat` |
| Linux | 运行 `sh start.sh` |

浏览器模式会自动打开本机页面，保留终端，按 **Ctrl+C** 退出。[启动帮助](docs/guide.md#快速启动)

**版本更新**　ZIP 版每天检查一次正式版。主页底部「版本与更新」可开启自动下载，重启生效。[更新说明](docs/guide.md#版本更新)

**VS Code**　在扩展中搜索 [OpenCoconut](https://marketplace.visualstudio.com/items?itemName=Yang-Jiashu.opencoconut) 并安装。打开主 `.tex` 文件，按 **⌘⌥Enter** 或 **Ctrl+Alt+Enter** 并排预览 PDF。[插件说明](vscode/README.md)

## 开始写作

1. 从[顶会模板与 CFP](docs/guide.md#顶会模板与-cfp)起稿，或拖入可信的 ZIP、arXiv 源码包、文件夹或 `.tex`。导入会创建副本，「直接打开」会修改原稿。
2. 输入 `\cite{` 或 `\ref{` 自动补全，点击红色语法提示定位。按 **⌘ Enter** 或 **Ctrl Enter** 编译，双击 PDF 回到源码。
3. 在「模型设置」选择文字助手，[润色选区](docs/guide.md#写作-skills)或解释报错。打开[语音改稿](docs/guide.md#语音改稿)，选「CPM-o 内置双工」连接 ModelBest 或自托管服务，口述修改、编译和翻页。
4. 打开[项目工具](docs/guide.md#项目工具)查看字数、对比和回滚版本、邀请协作者批注修订，或连接本机 Zotero 和 GitHub。点椰子回到项目列表。

OpenCoconut 是独立的本地编辑器，与 Overleaf 无隶属关系。
