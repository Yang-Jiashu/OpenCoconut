# OpenCoconut for VS Code

Save a LaTeX file and see the updated PDF beside your source. If a build fails, the last successful PDF stays open. Select an error in **Problems** to jump to its line.

本地编译 LaTeX，保存后自动刷新右侧 PDF。编译失败时保留上次预览，点击「问题」面板里的报错即可跳转到对应行。

![LaTeX source and its compiled PDF in VS Code](images/preview.png)

## Quick start

1. Install **Python 3.9+** and open a trusted project folder in VS Code 1.96 or later.
2. Open the main `.tex` file. Press **⌘⌥Enter** on macOS or **Ctrl+Alt+Enter** on Windows and Linux. You can also run **OpenCoconut: Compile and Preview PDF**.
3. Save changes to refresh the preview. Use **OpenCoconut: Save PDF As...** to export or **OpenCoconut: Rebuild from Scratch** for a clean build.

The first build needs internet access to download dependencies including Tectonic and PDF.js. New TeX packages may need a connection later. Compilation runs in your workspace without the desktop app.

## 快速开始

1. 安装 **Python 3.9+**，用 VS Code 1.96 或更高版本打开可信的项目文件夹。
2. 打开主 `.tex` 文件，按 **⌘⌥Enter**（Mac）或 **Ctrl+Alt+Enter**（Windows / Linux）。首次编译需要联网下载依赖，之后遇到新宏包也可能需要联网。
3. 保存文件即可刷新预览。要导出 PDF，在命令面板运行 **OpenCoconut: Save PDF As...**。需要全量重编译时选择 **OpenCoconut: Rebuild from Scratch**。

## Working with chapters · 多文件项目

To launch a preview from a chapter, put this comment in its first 20 lines. Adjust the path to point to the main file inside the workspace. Save any other modified chapters before building.

从章节文件启动预览时，在前 20 行写入主文件的相对路径。主文件须位于当前工作区内。编译前请保存其他修改过的章节。

```tex
% !TeX root = ../main.tex
```

- `opencoconut.buildOnSave` controls automatic builds while the preview is open. 控制预览打开时是否保存即编译。
- `opencoconut.python` sets the absolute path to Python. 可指定 Python 的绝对路径，默认使用 `python3` 或 Windows 上的 `py -3`。

VS Code manages Marketplace updates. The [GitHub VSIX](https://github.com/Yang-Jiashu/OpenCoconut/releases/latest) includes a separate update command. For project management and AI writing tools, see the [desktop editor](https://github.com/Yang-Jiashu/OpenCoconut).

商店版由 VS Code 管理更新。GitHub 下载版自带更新命令。项目管理与 AI 润色可在[桌面版](https://github.com/Yang-Jiashu/OpenCoconut)使用。

## License

Free for noncommercial use only. Business use, including internal deployment for work, requires prior written permission. See LICENSE.txt in this extension. [Contact the maintainer](https://github.com/Yang-Jiashu/OpenCoconut/issues/new?template=licensing.yml).
