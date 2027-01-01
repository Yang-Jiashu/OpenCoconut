'use strict'
// Capture one complete, compiled PDF page, even if it is outside the viewer.
;(() => {
  const download = $('download'), pages = $('pages')
  const open = document.createElement('button')
  open.id = 'pdfSnapshotOpen'
  open.setAttribute('aria-haspopup','dialog')
  open.textContent = '截图'
  document.querySelector('#previewPane > nav .zoom').before(open)

  const dialog = document.createElement('dialog')
  dialog.id = 'pdfSnapshot'
  dialog.setAttribute('aria-labelledby','snapshotHeading')
  dialog.innerHTML = `
    <nav><strong id="snapshotHeading">PDF 截图</strong><i></i><button id="snapshotClose">关闭</button></nav>
    <div class="snapshot-pages">
      <button id="snapshotPrev" aria-label="上一页">‹</button>
      <input id="snapshotNumber" aria-label="截图页码" type="number" min="1" inputmode="numeric" required>
      <span id="snapshotTotal"></span>
      <button id="snapshotNext" aria-label="下一页">›</button>
    </div>
    <div class="snapshot-paper"><img id="snapshotImage" hidden></div>
    <small id="snapshotStatus" role="status"></small>
    <div class="snapshot-tools">
      <button id="snapshotCopy">复制图片</button>
      <a id="snapshotSave">保存 PNG</a>
      <i></i><button id="snapshotVoice" class="primary"></button>
    </div>
    <small id="snapshotHint"></small>`
  document.body.append(dialog)
  const number = $('snapshotNumber'), prev = $('snapshotPrev'), next = $('snapshotNext')
  const image = $('snapshotImage'), status = $('snapshotStatus'), copy = $('snapshotCopy')
  const save = $('snapshotSave'), voice = $('snapshotVoice')
  let source, task, png, url
  const ready = () => project && preview.doc && !busy && !pending && !dirty && !preview.proof &&
    compiled === revision && $('errors').hidden && !download.hidden && download.hasAttribute('href')
  const live = () => dialog.open && ready() && source?.owner === project && source.doc === preview.doc &&
    source.version === revision && source.edition === pages.dataset.documentId
  function clear() {
    task?.abort()
    task = png = null
    if (url) URL.revokeObjectURL(url)
    url = null
    image.hidden = true
    image.removeAttribute('src')
    save.removeAttribute('href')
    save.setAttribute('aria-disabled','true')
    copy.disabled = voice.disabled = true
  }
  function update() {
    open.hidden = download.hidden || !download.hasAttribute('href')
    open.disabled = !ready()
    open.title = open.disabled ? '请先完成当前版本的编译' : '按页码截图，复制或保存 PNG'
    if (dialog.open && !live()) dialog.close()
  }
  function updateVoice() {
    const mode = window.pdfVoiceMode()
    voice.dataset.mode = mode
    voice.disabled = !png || mode === 'blocked'
    voice.textContent = mode === 'offline' ? '打开语音改稿' : '发送此页并提问'
    $('snapshotHint').textContent = mode === 'send'
      ? '截图仅在本机。点发送后，语音模型会收到这页图片，可能计费。'
      : '截图仅在本机。若要发图，请在语音改稿中勾选「本次允许自动共享论文依据」再开始通话。'
    return mode
  }
  async function showPage() {
    clear()
    if (!live()) return dialog.close()
    const page = number.valueAsNumber, count = source.doc.numPages
    updateVoice()
    prev.disabled = !number.validity.valid || page <= 1
    next.disabled = !number.validity.valid || page >= count
    if (!number.validity.valid) {
      status.textContent = '请输入 1 到 '+count+' 之间的整数页码。'
      return
    }
    const controller = task = new AbortController()
    const current = () => task === controller && live() && number.valueAsNumber === page
    status.textContent = '正在截取第 '+page+' 页…'
    try {
      const blob = await window.VoiceVisual.renderPDF(source.doc,{page,box:[0,0,1,1]},controller.signal,
        canvas => new Promise(resolve => canvas.toBlob(resolve,'image/png')))
      if (!current()) return
      if (!blob) throw Error()
      url = URL.createObjectURL(blob)
      image.alt = 'PDF 第 '+page+' 页截图'
      image.src = url
      await image.decode()
      if (!current()) return
      image.hidden = false
      png = blob
      save.href = url
      save.download = download.download.replace(/\.pdf$/i,'')+'-p'+page+'.png'
      save.removeAttribute('aria-disabled')
      copy.disabled = false
      status.textContent = '第 '+page+' 页 · '+image.naturalWidth+' × '+image.naturalHeight+' px'
      updateVoice()
    } catch {
      if (!current()) return
      clear()
      status.textContent = '截图失败，请重新选择页码或重新编译。'
    }
  }
  open.onclick = () => {
    if (!ready() || dialog.open) return
    source = {owner:project, doc:preview.doc, version:revision, edition:pages.dataset.documentId}
    number.max = preview.numPages
    number.value = preview.proofPage() || 1
    $('snapshotTotal').textContent = '/ '+preview.numPages+' 页'
    copy.hidden = !window.ClipboardItem || !navigator.clipboard?.write
    dialog.showModal()
    showPage()
  }
  $('snapshotClose').onclick = () => dialog.close()
  dialog.onclose = () => {
    if (dialog.open) return
    clear()
    source = null
  }
  number.oninput = showPage
  prev.onclick = () => { number.stepDown(); showPage() }
  next.onclick = () => { number.stepUp(); showPage() }
  save.onclick = event => {
    if (!live() || !png) event.preventDefault()
  }
  copy.onclick = async () => {
    if (!live() || !png) return
    const blob = png
    try {
      await navigator.clipboard.write([new ClipboardItem({'image/png':blob})])
      if (live() && png === blob) status.textContent = '已复制第 '+number.value+' 页截图。'
    } catch {
      if (live() && png === blob) status.textContent = '无法写入剪贴板，请点「保存 PNG」。'
    }
  }
  voice.onclick = () => {
    if (!live() || !png) return
    const prior = voice.dataset.mode, mode = updateVoice(), page = number.valueAsNumber
    if (mode === 'blocked' || prior !== mode) return
    dialog.close()
    if (mode === 'send') window.askPDFSnapshot(page)
    else window.openVoice()
  }
  const observer = new MutationObserver(update)
  observer.observe(download,{attributes:true,attributeFilter:['hidden','href']})
  observer.observe(pages,{attributes:true,attributeFilter:['data-document-id']})
  observer.observe($('status'),{childList:true,attributes:true,attributeFilter:['class']})
  update()
})()
