# 贡献写作工具、会议要求和模板

这些资源由本地应用读取。更新仓库后重新加载页面即可使用新条目。没有定时联网抓取，会议卡片仅反映标注核对日期时的公开要求。提交前请以当届官方通知为准。

欢迎通过 [Pull Request](https://github.com/Yang-Jiashu/OpenOverleaf/pulls) 贡献或纠错，也可以在 [Issues](https://github.com/Yang-Jiashu/OpenOverleaf/issues) 中附上官方链接和需要修改的条目。请勿提交未公开论文、审稿材料或个人凭据。

## 新建 Skill

在本目录创建一个 UTF-8 Markdown 文件，例如 `figure-caption.md`。文件名去掉扩展名就是 ID。所有资源 ID 均以英文小写字母开头，只含小写字母、数字和连字符，最多 64 个字符。

```markdown
# 图注检查

检查图注能否独立说明图中比较。

## review

核对横纵轴、单位、比较对象和误差线定义。只根据选段指出遗漏，无法判断时列出待确认信息。
```

第一行是名称，第二个非空行是一句话说明，第三个非空行用 `## review` 返回建议，或 `## edit` 生成可替换的正文。其余部分作为提示词，最多 8,000 个字符。提示词按纯文本处理。请限定操作范围，说明希望保留的原文信息。不要要求访问外部工具、读取文件或上传内容。新建条目时请在 PR 中附上虚构的输入与预期输出示例。

## 维护投稿规则

在 [venues](venues/) 中按会议及年份创建独立 JSON，参考 [ACL 2027](venues/acl-2027.json)。保持往届数据和新一届要求分开。逐条核对征稿通知、作者指南与模板的适用年份和赛道。

- `title` 和 `description` 写明会议、年份和投稿阶段。
- `url` 指向当届官方通知，`templateUrl` 指向官方模板或下载页。两者必须为 HTTPS。
- `checked` 用 `YYYY-MM-DD` 标记实际核对日期。仅在重新核对原文后更新。
- `requirements` 提供 1–16 条简短中文摘要，单条不超过 300 个字符。说明页数包含哪些材料、截止日期和时区，并区分初投、答辩和定稿。避免复制会议原文。

检查时可对照 [ACL 官方样式仓库](https://github.com/acl-org/acl-style-files)、[ARR 征稿要求](https://aclrollingreview.org/cfp)、[ICML 2027 作者指南](https://icml.cc/Conferences/2027/AuthorInstructions)、[ICLR 2027 作者指南](https://iclr.cc/Conferences/2027/AuthorGuidelines)、[CVPR 2027 作者指南](https://cvpr.thecvf.com/Conferences/2027/AuthorGuidelines) 和 [NeurIPS 2026 主会手册](https://neurips.cc/Conferences/2026/MainTrackHandbook)。

## 新增起稿模板

在 `templates/<id>/` 放入可独立编译的 `main.tex`，并在 [模板目录](../templates/catalog.json) 增加同名 ID、标题、说明、语言和布局。主文件、本目录下每个 Skill 和每份会议记录上限均为 64 KiB。优先贡献原创通用模板。官方样式仅链接到授权发布渠道，请勿直接复制许可不明的模板。

## 提交前验证

在仓库根目录运行以下命令。第一条仅校验资源格式。第二条在已安装 Tectonic 时会试编译所有内置模板，首次编译可能下载缺失宏包。

```sh
python3 -c 'import resources; resources.catalog(strict=True)'
python3 -m unittest -v test_resources
```
