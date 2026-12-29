# OpenCoconut for VS Code

Compile local LaTeX projects with the OpenCoconut engine. A PDF preview opens beside the source, with zoom and page controls. Errors appear in Problems and the last successful PDF stays visible.

## Quick start

1. Install Python 3.9 or later. In VS Code, choose **Extensions → … → Install from VSIX…** and select the file from [GitHub Releases](https://github.com/Yang-Jiashu/OpenCoconut/releases/latest).
2. Open your trusted project folder and its main .tex file. Run **OpenCoconut: Compile and Preview PDF** or press **Ctrl+Alt+Enter** (**⌘⌥Enter** on macOS). The first run downloads pinned dependencies and may fetch TeX packages.
3. Save a .tex, .bib, .cls or .sty file to refresh the preview. Add **% !TeX root = ../main.tex** in the first 20 lines of a chapter to start a preview there. The main file must be inside the open folder.

Use **OpenCoconut: Rebuild from Scratch** for a clean build or **OpenCoconut: Save PDF As...** to export. The preview uses saved files. Save other modified chapters before compiling.

## Settings

- **opencoconut.python** sets an absolute Python executable path. The default is python3 on macOS/Linux and py -3 on Windows.
- **opencoconut.buildOnSave** toggles automatic compilation while a preview is active.
- **opencoconut.checkUpdates** checks GitHub Releases once daily on activation. **OpenCoconut: Check for Extension Updates** checks immediately. Installation requires approval and verifies the VSIX SHA-256 digest published by GitHub.

The extension runs a local Python worker. It does not need the desktop app. Use the [standalone editor](https://github.com/Yang-Jiashu/OpenCoconut) for the project library, voice editing and writing skills.
