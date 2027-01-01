'use strict'
// Store a quote and plain coordinates only. Editor ranges, session tokens
// and local paths outside the current project never leave the editor.
;(() => {
  const stale = '论文或选区已变化，请重新选择。'
  const stalePDF = 'PDF 版本已变化或尚未编译完成，请核对最新版本后重新定位。'
  const digest = /^[0-9a-f]{64}$/
  const readable = text => typeof text === 'string' && text.length <= 4000 && text.trim() &&
    !/[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]/u.test(text) && Array.from(text).length <= 2000
  const point = p => Number.isSafeInteger(p?.line) && p.line >= 0 && Number.isSafeInteger(p.ch) && p.ch >= 0
  const range = (a,b) => point(a) && point(b) && (a.line < b.line || a.line === b.line && a.ch < b.ch)
  const samePoint = (a,b) => a.line === b.line && a.ch === b.ch
  const copy = ({line,ch}) => ({line,ch})
  const editable = path => typeof path === 'string' && project?.files.includes(path) &&
    !/[:\\\x00-\x1f]/.test(path) && !path.split('/').some(part=>!part || part.startsWith('.'))
  const fits = p => p.line < cm.lineCount() && p.ch <= cm.getLine(p.line).length
  const exactRange = (from,to,quote) => fits(from) && fits(to) && cm.getRange(from,to) === quote
  const validBox = box => Array.isArray(box) && box.length === 4 &&
    box.every(n=>Number.isFinite(n) && n >= 0 && n <= 1) && box[0] < box[2] && box[1] < box[3]

  function edition() {
    if (!preview.doc || busy || pending || dirty || preview.proof || compiled !== revision || !$('errors').hidden)
      throw Error(stalePDF)
    // documentId is a transient canvas generation. Only the digest of the
    // actual PDF bytes can authorize reuse of a rectangle across sessions.
    const tag = preview.etag?.replace(/^"([0-9a-f]{64})"$/,'$1')
    if (!digest.test(tag)) throw Error('当前 PDF 缺少版本标识，请重新编译或从源码选取。')
    return tag
  }

  function pdfSelection(quote) {
    const tag = edition(), pages = $('pages'), selection = window.getSelection()
    if (!selection || selection.rangeCount !== 1 || selection.isCollapsed || selection.toString().trim() !== quote)
      throw Error(stale)
    const {anchorNode,focusNode} = selection
    const node = anchorNode?.nodeType === 1 ? anchorNode : anchorNode?.parentElement
    const sheet = node?.closest('.pdf-sheet'), slot = preview.active.get(sheet)
    const page = Number(sheet?.dataset.pageNumber)
    if (!slot?.ready || !pages.dataset.documentId || sheet.dataset.state !== 'ready' ||
        sheet.dataset.instant != null || slot.canvas.dataset.state !== 'ready' ||
        slot.canvas.dataset.documentId !== pages.dataset.documentId || pages.children[page-1] !== sheet ||
        !Number.isSafeInteger(page) || page < 1 || page > preview.doc.numPages) throw Error(stalePDF)
    if (!slot.layer?.contains(anchorNode) || !slot.layer.contains(focusNode))
      throw Error('请在同一页的 PDF 正文中选择一段文字。')
    const rect = selection.getRangeAt(0).getBoundingClientRect(), area = sheet.getBoundingClientRect()
    if (!(area.width > 0 && area.height > 0)) throw Error(stalePDF)
    const box = [(rect.left-area.left)/area.width,(rect.top-area.top)/area.height,
      (rect.right-area.left)/area.width,(rect.bottom-area.top)/area.height].map(n=>Math.max(0,Math.min(1,n)))
    if (!validBox(box)) throw Error(stalePDF)
    return {kind:'pdf',page,box,edition:tag}
  }

  function capture(active) {
    if (!active || !editable(file) || active.file !== file || active.revision !== revision || cm.getOption('readOnly'))
      throw Error(stale)
    const {text:quote,from,to,pdf} = active
    if (!readable(quote)) throw Error('请选择 1 至 2,000 个字符的原文。')
    const anchors = []
    // Validate the native selection first. A stale PDF range must never
    // degrade into a source quote from whichever file happens to be open.
    if (pdf) anchors.push(pdfSelection(quote))
    if (range(from,to) && exactRange(from,to,quote)) {
      const source = {kind:'source',file,from:copy(from),to:copy(to)}
      if (!pdf) {
        if (cm.listSelections().length !== 1 || !samePoint(from,cm.getCursor('from')) ||
            !samePoint(to,cm.getCursor('to'))) throw Error(stale)
        anchors.push(source)
      } else if (file === project.main && !project.files.some(name=>name !== file && /\.(?:tex|ltx)$/i.test(name))) {
        const text = cm.getValue(), at = cm.indexFromPos(from)
        if (text.indexOf(quote) === at && text.indexOf(quote,at+1) < 0 &&
            window.VoiceLocate?.mask(text.slice(0,at+quote.length)).slice(at) === quote) anchors.push(source)
      }
    }
    if (!anchors.length) throw Error(stale)
    return {quote,anchors}
  }

  let ticket = 0, mark, expiry
  function clear() {
    clearTimeout(expiry)
    mark?.()
    mark = null
  }
  cm.on('change',clear)

  async function showPDF(anchor,current) {
    const {page,edition:tag} = anchor
    if (tag !== edition()) throw Error(stalePDF)
    if (!validBox(anchor.box) || !Number.isSafeInteger(page) || page < 1 || page > preview.doc.numPages)
      throw Error('记录中的 PDF 页码或区域无效。')
    const [left,top,right,bottom] = anchor.box, doc = preview.doc
    const pages = $('pages'), sheet = pages.children[page-1]
    const pdfPage = await doc.getPage(page).catch(()=>null)
    if (!pdfPage || !current() || doc !== preview.doc || edition() !== tag || !sheet ||
        sheet !== pages.children[page-1] || sheet.dataset.instant != null ||
        ['proof','error'].includes(sheet.dataset.state)) throw Error(stalePDF)
    const view = pdfPage.getViewport({scale:1})
    clear()
    window.showPane('previewPane')
    preview.layout()
    sheet.style.aspectRatio = view.width / view.height
    sheet.style.setProperty('--memory-region',[top,1-right,1-bottom,left].map(v=>v*100+'%').join(' '))
    sheet.classList.add('memory-target')
    pages.scrollTo(sheet.offsetLeft+sheet.offsetWidth*(left+right)/2-pages.clientWidth/2,
      sheet.offsetTop+sheet.offsetHeight*(top+bottom)/2-pages.clientHeight/2)
    preview.schedule()
    // The viewer reuses sheet DOM nodes when a new compilation arrives.
    const watcher = new MutationObserver(clear)
    watcher.observe(pages,{attributes:true,attributeFilter:['data-document-id']})
    mark = () => {
      watcher.disconnect()
      sheet.classList.remove('memory-target')
      sheet.style.removeProperty('--memory-region')
    }
    expiry = setTimeout(clear,5000)
    return '已定位 PDF 第 '+page+' 页。'
  }

  async function showSource(anchor,quote,current) {
    const {file:path,from,to} = anchor
    if (!editable(path) || !range(from,to) || !readable(quote)) throw Error('原文引用或源文件位置无效。')
    if (file !== path) {
      // load() normally saves a dirty buffer before navigating. A return
      // link has no write permission, so wait for ordinary autosave instead.
      if (dirty || saving) throw Error('请等当前文件保存完成后再定位。')
      const initial = file
      await load(project,path,()=>current() && !dirty && file === initial && editable(path))
    }
    if (!current() || file !== path || !editable(path) || cm.getOption('readOnly')) throw Error(stale)
    let start = copy(from), end = copy(to)
    const exact = exactRange(start,end,quote)
    if (!exact) {
      const text = cm.getValue(), at = text.indexOf(quote)
      if (at < 0) throw Error('原文已变化，未找到相同引文。')
      if (text.indexOf(quote,at+1) >= 0) throw Error('引文在文件中出现多次，无法唯一定位。')
      start = cm.posFromIndex(at)
      end = cm.posFromIndex(at+quote.length)
    }
    clear()
    window.showPane('sourcePane')
    cm.setCursor(start)
    cm.scrollIntoView(start,64)
    const highlight = cm.markText(start,end,{className:'paper-hit'})
    mark = () => highlight.clear()
    expiry = setTimeout(clear,5000)
    return (exact ? '已定位原文' : '已按唯一引文重新定位')+' · '+path+' 第 '+(start.line+1)+' 行。'
  }

  async function reveal(record,kind,live = () => true) {
    const owner = project, version = revision, id = ++ticket
    if (!owner || !record || record.document_id !== 'opencoconut:'+owner.id) throw Error('请先打开这条记录所属的论文项目。')
    const matches = Array.isArray(record.anchors) && record.anchors.filter(a=>a?.kind === kind)
    if (!['source','pdf'].includes(kind) || matches?.length !== 1) throw Error('记录中没有唯一的可用位置。')
    if (cm.getOption('readOnly')) throw Error(stale)
    const current = () => owner === project && version === revision && id === ticket && live()
    return kind === 'pdf' ? showPDF(matches[0],current) : showSource(matches[0],record.quote,current)
  }
  window.MemoryLocation = {capture,reveal}
})()
