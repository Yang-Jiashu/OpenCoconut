# 文档位置与证据

要跨会话保留出处，参见[文档摘录](document-memory.md)。下面介绍一次交互中如何定位。

一份 LaTeX 源码可以生成多版 PDF。浮动图可能移到下一页，同一个页眉宏也可能出现在几十页。一次问答先确定当前版本中的目标，再选择能回答问题的证据。

| 用户原话 | 先找什么 | 可以据此做什么 |
| --- | --- | --- |
| 第 3 节的结论 | 主文件引用树中的章节与段落 | 引用原文并跳转源码 |
| 第 3 页的结论 | 本次 PDF 的第 3 个物理页 | 提取和高亮该页文字 |
| 看第一页 | PDF 第 1 页 | 直接渲染整页，不依赖文字层。自动共享开启时发一帧 |
| 翻到第一页 | PDF 第 1 页 | 只定位，不发图 |
| 第 1 页右上角的标志 | 第 1 页的页面边界 | 渲染页内右上角 |
| 第 1 页图上的右上角 | 第 1 页中唯一可定位的插图 | 在插图边界内裁取右上角 |
| 第 1 页第二张图的代码 | 该页第 2 条可识别的编号图注 | 核对印刷图号与同次编译的 SyncTeX 映射 |

## 复用接口

[DocumentAddress](../frontend/js/document-address.js) 只处理位置和证据选择，可以独立于编辑器使用。宿主负责把每次查询关联到具体文档与版本，并提供对应的 PDF、文字、源码或其他索引。

~~~js
const target = {page: 1, pageFigure: true, region: 'top-right', ask: 'visual'}
const plan = DocumentAddress.plan(target)
// plan.scope === 'figure', plan.pixels === true, plan.sourceFirst === false
const hit = {
  page: 1, figure: 7, basis: 'graphic',
  objectBox: [0.1, 0.6, 0.5, 0.9],
  box: [0.28, 0.6, 0.5, 0.765]
}
const address = DocumentAddress.bind('build-42', target, hit)
if (address) console.log(DocumentAddress.describe(address))
// PDF 第 1 页 · 图 7 · 右上角
~~~

页码从 1 开始。两个矩形都用整页左上角为原点，依次记录左、上、右、下，坐标归一化到 0–1。先确定父对象的边界，再把相对方位转成页内坐标。模型看到的图片已经裁好，不能再次取角。

1. [解析请求](../frontend/js/voice-intent.js)时保留原话。区分印刷图号 `figure`、顺序 `ordinal` 和没有指定图号的 `pageFigure`。工具补充的目标不能覆盖原话中的明确页码和方位。
2. [读取 PDF](../frontend/js/voice-pdf.js)时，指定物理页就只在这一页查找。图注与绘制对象共同提供位置。存在多张编号图时先澄清，保留问题、页码、方位和本轮的禁止发图要求。无法确认边界时不会改用页角。
3. [核对证据](../frontend/js/voice-visual.js)时，检查项目、当前编译、预览与本轮会话。位置本身只保留版本和几何信息等元数据。接入长期记忆时，宿主还需保存稳定文档标识和可重新定位的标签或文字锚点。版本变化后应重新查找，旧矩形不再有效。
4. [修改标志](../frontend/js/voice-logo.js)还需要唯一的素材引用、临时编译、局部差异与视觉核对。图注推测的边界可辅助阅读，不能作为删改依据。用户确认后才写入。
