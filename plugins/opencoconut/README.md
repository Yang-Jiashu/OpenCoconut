# OpenCoconut for Codex

用 Codex 调用正在运行的 OpenCoconut。共享一段 LaTeX，在编辑器里看差异，确认后编译、翻页。通话中可以打断播报，继续下一条指令。

## 安装

使用 [OpenCoconut 桌面版](https://github.com/Yang-Jiashu/OpenCoconut/releases/latest) v0.2.0 或更高版本启动编辑器。电脑需要 `python3` 和支持 `codex plugin` 的 Codex CLI。下列命令从 GitHub 安装插件。

```sh
codex plugin marketplace add Yang-Jiashu/OpenCoconut --ref main
codex plugin add opencoconut@opencoconut-local
```

如果已经在本机克隆了项目，也可以在仓库根目录用 `codex plugin marketplace add .` 代替第一条命令。只需注册一次。

1. 选中一段源码，打开「项目工具 → Codex 插件」，核对选区，点「允许 Codex 调用」。
2. 在 Codex 新对话中输入“用 OpenCoconut 精简这段，保留引用和公式”。在编辑器核对差异，点「确认应用」。
3. 试试“编译并跳到第 2 页”。如需通话，点「显示语音」并配置内置语音服务。使用文字工具无需语音密钥。

## 工具与权限

| 工具 | 编辑器行为 |
| --- | --- |
| `read_selection`、`propose_edit` | 读取主动共享的选区，按本次选区凭据提议修改。写入需用户确认。 |
| `compile`、`compile_and_show` | 编译已确认的版本，可指定成功后显示的 PDF 页。 |
| `show_page`、`zoom_pdf`、`go_to_line` | 定位、缩放和跳行。跳行不会扩大共享范围。 |
| `get_status`、`interrupt_voice` | 查询当前页、编译和通话状态，打断当前回答并继续听。 |

本机 MCP 进程只把工具请求转给已授权的编辑器。共享选段可发送到 Codex。插件不会开启麦克风、读取 PDF 图像或直接写入论文文件。请只在可信的本机用户环境中授权，同一用户下能读到临时授权文件的程序也能发起调用。点「断开 Codex」可以保留内置通话。

## English

Start [OpenCoconut desktop](https://github.com/Yang-Jiashu/OpenCoconut/releases/latest) v0.2.0 or later. Install the plugin using the two commands above. Select text, choose **项目工具 → Codex 插件 → 允许 Codex 调用**, then start a fresh Codex chat. Try “Use OpenCoconut to polish my selection, preserving citations.” Review the diff in the editor and approve it before compiling. The local MCP tools use the running editor and require explicit sharing. Voice is optional.

[中文指南](../../docs/guide.md#codex-插件) · [English guide](../../docs/guide.en.md#codex-plugin) · [Integration test](../../tests/browser/codex_plugin.py) · [License](LICENSE)

仅非商业用途免费。企业内部业务、转售、收费托管及商业产品集成须事先取得书面授权。
