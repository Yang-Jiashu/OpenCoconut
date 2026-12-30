# 审稿人追问 · 中位数 959 毫秒，能说稳定秒开吗？

用一段能打断的对话改一张图、一组统计量和一句英文结论。通话前请戴耳机。答复由你连接的语音模型生成。

## 直接试用

下载 [Reviewer.zip](https://github.com/Yang-Jiashu/OpenCoconut/releases/download/v0.3.0/Reviewer.zip)，拖到 OpenCoconut 主页。也可将本目录中的 `main.tex`、`latency.sty` 和 `samples.tex` 打包导入。选中主文件两条 VOICE 注释之间的内容，打开「语音」，使用内置双工，开启语音确认。原始样本和第二页留在选区外。

| 时机 | 你说的话 |
| --- | --- |
| 连接就绪 | 先别改。中位数是 959 毫秒，能写稳定秒开吗？解释一下理由。 |
| 助手说到一半 | 等一下，把线降到一秒，超过的标红。保留中位数，把最快和最慢换成 P95 和超线次数，分母写 21。用一句英文重写结论。 |
| 核对差异后 | 确认。 |
| 新版 PDF 首页出现 | 翻到第二页。 |
| 核对原始记录后 | 结束通话。 |

参考线由 1500 ms 降到 1000 ms，红柱从 2 根增加到 9 根。中位数为 959 ms，P95 为 1526 ms，超过一秒的比例为 9/21。结论要同时说明中位数和超过一秒的情况。若建议有误，可以继续补充要求，或单独说“放弃”。

### 临时改变结论的写法

第一版建议出现后单独说“放弃”，核对源码和 PDF 仍保持原样。接着说“图和统计要求照旧。结论先写二十一次里有九次超过一秒，再写中位数。不要说稳定秒开，别动原始数据”。核对第二版差异，再单独说“确认”。如果模型遗漏前文，可以重复具体要求。

## 跟着提词录一遍

在已安装依赖的仓库根目录运行。需要 Playwright 1.60+ 和 Chromium。使用 Edge 时给命令加上 `--channel msedge`。带声音录制还需 FFmpeg。

~~~sh
python3 tools/record_minicpm.py --scene reviewer --check --with-audio
python3 tools/record_minicpm.py --scene reviewer --with-audio --output reviewer.webm
~~~

第一条只做离线自检，使用两路合成测试音。第二条会打开隔离的示例并预选源码，使用有 MiniCPM-o 5.5 权限的 ModelBest 密钥，可能产生费用。输入密钥并保存后开始录屏。点击开始对话并接通后才会录下麦克风和助手声音。省略 `--with-audio` 可仅录画面。录制期间别打开个人材料。

提词只根据通话和编辑器的状态切换。录制器检查语音确认、修改范围、新版首页和第二页数据。手动点击应用或没有通过检查时不导出。录制限时五分钟。检测到声音重叠后，仍应回听并确认助手确实被打断。

## 数据和模板

[逐次记录](../../../docs/benchmarks/edit-latency.csv)来自 26 页 Gemma 3 报告的自动编译基准。筛选 after、voice-edit、停顿 0 ms 三轮共 21 次。起点是模拟编辑器写入，终点是新版 PDF 首页显示。[测试口径](../../../docs/guide.md#连续修改正文)不包含语音、模型或首次构建耗时。实际演示稿为两页。

模板读入这 21 个值，按参考线自动着色和计数。P95 使用最近秩法，取排序后的第 20 个数。语音模型负责修改选段内的图表参数、指标和文字。可以把参考线改成其他数值验证变化。

## English

Drag [Reviewer.zip](https://github.com/Yang-Jiashu/OpenCoconut/releases/download/v0.3.0/Reviewer.zip) onto the home screen. Select the block between the two `VOICE` comments in `main.tex` and [start a voice call](../../../docs/guide.en.md#voice-editing). Ask why the median alone cannot establish consistent sub-second previews. Interrupt the reply and ask for a 1000 ms limit, red bars over the limit, the median, P95 and the count over the limit out of 21. Request a one-sentence conclusion. Review the diff and say “Confirm”, then “Show page two” and “End call”. To try a revision, say “Discard” after the first proposal, then ask for the same chart and statistics with the count before the median in the conclusion. Confirm only after reviewing the new diff. The PDF uses 21 prior measurements. Its chart and counts are calculated by LaTeX. The recording prompts are in Chinese.
