# 一起维护 OpenCoconut

发现规则变化，可以[提交会议更新](https://github.com/Yang-Jiashu/OpenCoconut/issues/new?template=venue.yml)。有可复用的写作指令或可编译模板，也欢迎发起 Pull Request。

代码分为 [Python 后端](backend/)、[前端](frontend/)和 [macOS 窗口](desktop/macos/)。测试见 [tests/python](tests/python/) 和 [tests/js](tests/js/)。请勿提交 `vendor/` 中的下载文件或本机构建的 `OpenCoconut.app`。

## 修改资源

请先看[格式、示例和验证方法](skills/README.md)。

| 内容 | 文件 | 验收方式 |
| --- | --- | --- |
| 写作 Skill | `skills/<id>.md` | 用虚构选段检查指令和操作模式。只需给建议时使用 review。 |
| 会议规则 | `skills/venues/<会议>-<年份>.json` | 核对官网、届次、赛道、页数口径、匿名和声明要求。有变更时在 PR 中附对应原文链接。 |
| 论文模板 | `templates/<id>/main.tex` 与 `templates/catalog.json` | 新建独立项目后能编译。不要将第三方未授权样式打包进仓库。 |

## 提交前

1. 用分支提交聚焦单一用途的修改，保留其他会议与旧届次信息。
2. 在仓库根目录运行下列命令。第一条会校验资源并更新[中文指南](docs/guide.md)和[英文指南](docs/guide.en.md)中的会议表格，请一并提交更改。安装本机依赖后，测试还会试编译模板。
3. 打开相应栏目，点「刷新本地资源」，确认新增条目和外部链接显示正确。
4. 在 PR 里列出来源、测试方式和适用范围。只使用人工构造的示例，移除未公开论文、评审内容、个人目录和密钥。

```sh
python3 -X utf8 tools/sync_venues.py
python3 -X utf8 -m unittest -v
```

Windows 请使用 PowerShell。

```powershell
py -3 -X utf8 tools/sync_venues.py
py -3 -X utf8 -m unittest -v
```

修改前端后，在根目录运行 `node --test`。GitHub Actions 会在 macOS、Windows 和 Linux 上检查资源结构、链接格式和两份使用指南中的会议表格，并运行应用测试。会议规则是否适用、官网是否有新版本，仍需人工确认。请勿仅修改核对日期。

改动编辑器布局、写作工具或协作逻辑时，可以在临时项目中运行浏览器回归。脚本使用独立的项目目录和模拟的 Zotero 数据。把 `webkit` 作为脚本的最后一个参数即可验证 WebKit。

```sh
python3 run.py --setup-only
python3 -m pip install playwright
python3 -m playwright install chromium webkit
python3 tests/browser/layout.py
python3 tests/browser/writing.py
python3 tests/browser/workspace.py
```

## Stable releases

Update VERSION and vscode/package.json together. Use three numeric components. Review `git ls-files` for private data before packaging. With Node 24 and `@vscode/vsce@4.1.1` installed, run `python3 tools/package_release.py` from a clean checkout. Test the ZIP launcher and install the generated VSIX in a separate VS Code profile.

After the checks pass on main, pushing an approved tag matching VERSION (for example v0.1.1) runs the release workflow. It validates versions, packages the tracked sources, verifies the artifacts and publishes the ZIP, VSIX and SHA256SUMS to GitHub Releases. Keep the asset names and launcher interface compatible with earlier clients. For corrections publish a new patch version.

For a Marketplace release, run `python3 tools/package_release.py --marketplace` from the reviewed commit. Test the VSIX in `dist/marketplace/` before uploading it in the [publisher dashboard](https://marketplace.visualstudio.com/manage). This build uses VS Code's update settings. The GitHub workflow publishes only to GitHub.

## Licensing contributions

Keep third-party notices intact and identify material you did not author. For new contributions, please state in the pull request whether you own or control the rights and agree to the [noncommercial license](LICENSE) and to the maintainer offering your contribution as part of this project under separate commercial terms. The maintainer should obtain written permission before including outside contributions in commercial licenses. Copyright stays with the contributor.

For commercial inquiries, [open a public request](https://github.com/Yang-Jiashu/OpenCoconut/issues/new?template=licensing.yml) with the product, deployment type and intended use. Keep customer data and financial terms private. A public request does not authorize commercial use.
