# 与 Overleaf 的功能对照

[项目首页](../README.md) · [本地实测](guide.md#编译速度)

下表按写论文时的操作整理。Overleaf 的部分能力受订阅、权限和部署方式影响，具体以各行的官方说明为准。这里没有两个产品的同条件测速。

| 写作场景 | OpenOverleaf 现状 | Overleaf 官方说明 |
| --- | --- | --- |
| 找到长稿中的章节 | 文件树下展开「文件大纲」，点击当前文件的章节标题跳转 | [文件大纲](https://docs.overleaf.com/navigating-in-the-editor/selecting-and-managing-files) |
| 从预览回到源文件 | 编译成功后双击 PDF 回到源码，在编辑栏点「定位 PDF」正向跳转 | [源码与 PDF 跳转](https://docs.overleaf.com/navigating-in-the-editor/working-with-the-pdf-viewer/moving-between-the-editor-and-pdf) |
| 插入引用 | 可编辑项目内的 `.bib` 和随稿 `.bbl`。还缺作者、标题检索和引用键候选 | [搜索参考文献](https://docs.overleaf.com/citing-and-references/adding-citations-and-references/searching-for-references) |
| 同步文献库 | 可手动导入文献，尚无 Zotero 账号连接和刷新 | [Zotero](https://docs.overleaf.com/integrations-and-add-ons/reference-manager-integrations/zotero) |
| 排查语法错误 | 提供编译日志、可选 AI 分析和出错前的 PDF。还缺输入时的语法标记 | [Code Check](https://docs.overleaf.com/troubleshooting-and-support/code-check) |
| 检查字数限制 | 尚无基于 TeXcount 的字数统计 | [Word Count](https://docs.overleaf.com/writing-and-editing/using-word-count) |
| 找回昨天的草稿 | 支持本次编辑的撤销、删除文件的回收站和手动导出 ZIP。还缺项目历史、版本对比和恢复 | [版本历史](https://docs.overleaf.com/writing-and-editing/history-and-versioning) |
| 与合作者一起改稿 | 本地单人编辑，尚无实时多人编辑、行内评论、接受或拒绝修订 | [协作](https://docs.overleaf.com/collaborating/collaborating-in-overleaf) · [修订](https://docs.overleaf.com/collaborating/track-changes) |
| 同步代码仓库 | 本地文件夹可以用外部 Git 工具管理。编辑器尚无仓库同步入口 | [Git 集成](https://docs.overleaf.com/integrations-and-add-ons/git-integration-and-github-synchronization/git-integration) |

个人写作优先建议补引用检索与补全、实时语法检查、可回滚的本地版本历史。准备多人协作时，还需要设计身份验证、权限管理与编辑冲突处理。
