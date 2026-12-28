# OpenOverleaf

在 Mac 上编辑本地 LaTeX 项目。左侧写论文，右侧预览 PDF。停笔 800 毫秒后自动保存并编译，出错时保留上一次成功的 PDF，显示编译日志。独立开源项目，与 Overleaf 无隶属关系。

## 启动

需要 macOS、Python 3.9+（可通过 Xcode Command Line Tools 安装）和网络连接。

```sh
git clone https://github.com/Yang-Jiashu/OpenOverleaf.git
cd OpenOverleaf
bash 启动.command
```

首次启动下载 Tectonic 0.17、CodeMirror 5 和 PDF.js 3。以后可直接双击「启动.command」。保留终端窗口，按 Ctrl+C 退出服务。页面只监听本机随机端口。

1. 从 Overleaf 下载项目源码 ZIP，解压到独立目录。先保留原始 ZIP 作为备份。
2. 点「打开主文件」，选择项目根目录的主 .tex。用左上角菜单切换章节和参考文献。**自动保存直接修改本地源文件**，不会同步回 Overleaf。
3. 按 ⌘ Enter 立即编译。点击「下载 PDF」导出最后一次成功的结果。首次编译可能联网获取缺失宏包。

## 可选 AI

安装并登录支持 exec --ephemeral 和 --ignore-user-config 的 Codex CLI，或使用包含该工具的 ChatGPT Mac 客户端。选中正文后点「AI 助手」，也可以在编译失败后选择分析日志。检查待发送内容，确认后通过 Codex 处理，使用账号额度。日志可能含本地路径及论文片段。建议可修改，点击替换后可用 ⌘ Z 撤销。

## 范围

仅用于自己信任的 UTF-8 项目。Tectonic 使用 --untrusted，单次超时 600 秒。依赖 shell escape、Biber、特定 TeX Live 版本或系统字体的模板可能需要调整。暂不支持多人协作和外部编辑器实时同步。刷新浏览器返回示例，重新打开主文件即可继续。

应用代码采用 MIT 许可证。安装脚本下载的第三方工具遵循各自的许可证。
