// Playwright installs this observer only in the isolated reviewer scene.
// It never drives tools or clicks the approval button.
async () => {
  const pages = $('pages'), before = pages.dataset.documentId
  const source = cm.getValue(), selection = cm.getSelection()
  const start = source.indexOf(selection)
  const prefix = source.slice(0, start), suffix = source.slice(start + selection.length)
  async function firstPage(doc) {
    const page = await doc.getPage(1)
    return (await page.getTextContent()).items.map(i => i.str).join('').replace(/[\s,]/g, '')
  }
  const baseline = await firstPage(preview.doc)
  const evidence = async doc => (await (await doc.getPage(2)).getTextContent()).items.map(t => t.str).join('')
  const originalEvidence = await evidence(preview.doc)
  if (!baseline.includes('959') || !baseline.includes('1500') ||
      !selection.includes('\\LatencyPlot{1500}') || $('voiceExcerpt').textContent !== selection)
    throw Error('Unexpected reviewer paper or shared selection')

  const cue = document.createElement('div')
  cue.setAttribute('role', 'status')
  cue.style.cssText = 'flex:none;padding:12px 14px;min-height:134px;background:#103f39;color:#fff;font-size:15px;line-height:1.45'
  const label = document.createElement('strong'), words = document.createElement('div')
  label.style.cssText = 'display:block;font-size:13px;color:#9aeacd;margin-bottom:5px'
  cue.append(label, words)
  $('voiceCall').after(cue)
  let spoke = false, manual = false, edited = false, checked, rejected
  // Display only observed overlap. Never infer a barge-in from the script.
  let overlap = false
  const begin = MiniAudio.prototype.begin
  MiniAudio.prototype.begin = function(...args) {
    const started = begin.apply(this, args)
    if (started) this.node.port.addEventListener('message', ({data}) => {
      if (data.type === 'speech' && data.epoch === this.epoch && !this.muted &&
          this.sources.size && this.next > this.ctx.currentTime && !edited && $('voiceProposal').hidden)
        overlap = true
    })
    return started
  }
  window.reviewerOverlap = () => overlap
  function show(tag, message) {
    if (label.textContent === tag && words.textContent === message) return
    label.textContent = tag
    words.textContent = message
  }
  function painted(n) {
    const canvas = pages.children[n - 1]?.querySelector('canvas[data-state="ready"]')
    return !document.hidden && preview.proofPage() === n && canvas?.clientWidth &&
      canvas.dataset.documentId === pages.dataset.documentId && canvas.dataset.renderId === pages.dataset.renderId
  }
  window.reviewerVerified = () => !manual && !!checked && checked === preview.doc &&
    !busy && compiled === revision && $('errors').hidden
  $('voiceApply').addEventListener('click', () => { manual = true }, true)
  cm.on('change', (_, change) => {
    if (change.origin !== 'voice-edit') manual = true
    edited = true
    checked = null
  })

  async function update() {
    const state = $('voiceStatus').textContent
    if ($('voiceStop').hidden) return show('审稿演示', edited ? '通话已结束。' : '开始对话后，等连接就绪再说话。')
    if (state === '连接中' || state === '已静音') return show('请稍候', state)
    if (!$('voiceProposal').hidden)
      return show('03 / 05　核对修改', '检查一秒线、P95 和超过一秒的次数。核对后单独说“确认”。')
    if (!edited) {
      if (state === '回答中') spoke = true
      if (!spoke) return show('01 / 05　现在说', '先别改。中位数是 959 毫秒，能写稳定秒开吗？解释一下理由。')
      return show(overlap ? '02 / 05　检测到边听边说' : '02 / 05　现在插话', '等一下，把线降到一秒，超过的标红。保留中位数，把最快和最慢换成 P95 和超线次数，分母写 21。用一句英文重写结论。')
    }
    if (window.reviewerVerified())
      return painted(2) ? show('05 / 05　核对原始数据后说', '结束通话。') :
        show('04 / 05　新版 PDF 已显示，继续说', '翻到第二页。')
    if (manual || !$('errors').hidden)
      return show('未通过核对', '请检查编译结果。手动改稿或点击应用的片段不会导出。')
    if (busy || compiled !== revision || before === pages.dataset.documentId || !painted(1))
      return show('核对中', '等待新版 PDF 首页绘制完成。')
    if (rejected === preview.doc)
      return show('请核对建议', '请补齐一秒线、中位数、P95 和超时次数，再次确认。')
    const text = cm.getValue(), doc = preview.doc
    if (doc.numPages !== 2) { rejected = doc; return }
    const [pdf, raw] = await Promise.all([firstPage(doc), evidence(doc)])
    await new Promise(requestAnimationFrame)
    if (doc !== preview.doc || !painted(1) || compiled !== revision) return
    if (text.startsWith(prefix) && text.endsWith(suffix) && /\\LatencyPlot\s*\{1000\}/.test(text) &&
        ['959','P95','1526','9/21'].every(v => pdf.includes(v)) && raw === originalEvidence)
      checked = doc
    else rejected = doc
  }
  await update()
  async function tick() {
    try { await update() } catch (e) {
      if (!busy) show('请核对预览', '未能读取新版 PDF，请检查编译状态。')
    }
    if (!document.body.dataset.started || !$('voiceStop').hidden) setTimeout(tick, 100)
  }
  setTimeout(tick, 100)
}
