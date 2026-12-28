'use strict'
;(() => {
  const dialog = $('figureDialog'), stage = dialog.querySelector('.stage')
  const art = $('art'), sheet = $('sheet'), image = $('image'), info = $('figureInfo')
  let source, path, doc, loading, task, bounds, crop, start, page, objectURL
  let sequence = 0, rendering = 0, writing = false, anchor
  const message = text => { info.textContent = text }

  function resetCrop() {
    start = crop = null
    $('crop').hidden = $('resetCrop').disabled = true
  }
  function release() {
    sequence++
    rendering++
    task?.cancel()
    task = null
    loading?.destroy().catch(() => {})
    loading = doc = source = null
    if (objectURL) URL.revokeObjectURL(objectURL)
    image.removeAttribute('src')
    objectURL = ''
    sheet.width = sheet.height = 0
    art.hidden = $('pdfOptions').hidden = true
    $('insert').disabled = true
    $('dropText').hidden = false
    resetCrop()
  }
  function fit(width, height) {
    const ratio = Math.min((stage.clientWidth - 24) / width, (stage.clientHeight - 24) / height)
    art.style.width = width * ratio + 'px'
    art.style.height = height * ratio + 'px'
    art.hidden = false
    $('dropText').hidden = true
    return ratio
  }
  function ready() {
    $('insert').disabled = !/\.tex$/i.test(file)
    message($('insert').disabled ? '要插图，请先打开 .tex 文件' :
      (path ? '引用现有文件' : '确认后将原文件复制到 figures/ 目录') + '，必要时会在主文件中加入 graphicx。')
  }
  async function showPage() {
    const ticket = ++rendering
    task?.cancel()
    resetCrop()
    $('insert').disabled = true
    const n = Number($('number').value)
    if (!doc || !Number.isInteger(n) || n < 1 || n > doc.numPages) return message('请填写有效页码')
    try {
      const pdfPage = await doc.getPage(n)
      if (ticket !== rendering) return
      page = n
      bounds = pdfPage.getViewport({scale:1})
      const ratio = fit(bounds.width, bounds.height)
      const viewport = pdfPage.getViewport({scale:Math.min(ratio * 2, 3000/Math.max(bounds.width,bounds.height))})
      sheet.width = Math.ceil(viewport.width)
      sheet.height = Math.ceil(viewport.height)
      task = pdfPage.render({canvasContext: sheet.getContext('2d'), viewport})
      await task.promise
      pdfPage.cleanup()
      if (ticket === rendering) ready()
    } catch (e) { if (ticket === rendering) message(e.message) }
  }
  async function choose(blob, existing = '') {
    release()
    const ticket = sequence
    path = existing
    source = blob
    const name = path || blob?.name
    $('figureName').textContent = name || '尚未选择图片'
    $('dropText').textContent = name ? '正在读取…' : '拖入 PDF、PNG 或 JPEG'
    $('library').value = path
    message('')
    if (!name) return
    try {
      if (!/\.(pdf|png|jpe?g)$/i.test(name)) throw Error('支持 PDF、PNG、JPEG')
      if (!path && blob.size > 128 * 1024 * 1024) throw Error('插图上限为 128 MiB')
      if (!blob) blob = await api('figure', {path})
      if (ticket !== sequence) return
      const pdf = /\.pdf$/i.test(name)
      sheet.hidden = !pdf
      image.hidden = pdf
      if (pdf) {
        const data = await blob.arrayBuffer()
        if (ticket !== sequence) return
        loading = pdfjsLib.getDocument({data, isEvalSupported:false, canvasMaxAreaInBytes:32*1024*1024})
        const loaded = await loading.promise
        if (ticket !== sequence) return
        doc = loaded
        $('number').value = 1
        $('number').max = doc.numPages
        $('total').textContent = '/ ' + doc.numPages
        $('pdfOptions').hidden = false
        await showPage()
      } else {
        objectURL = URL.createObjectURL(blob)
        image.src = objectURL
        await image.decode()
        if (ticket !== sequence) return
        fit(image.naturalWidth, image.naturalHeight)
        ready()
      }
    } catch (e) {
      if (ticket === sequence) {
        $('dropText').textContent = '无法预览'
        message(e.message)
      }
    }
  }

  window.openFigure = async (blob = null, existing = '') => {
    anchor = {file, revision, pos:cm.getCursor()}
    $('caption').value = ''
    $('library').replaceChildren(new Option('项目中的图片',''))
    if (!dialog.open) dialog.showModal()
    const list = api('figures')
    choose(blob, existing)
    try {
      const files = await list
      $('library').append(...files.map(f => new Option(f,f)))
      $('library').value = path
    } catch (e) { message(e.message) }
  }
  $('figures').onclick = () => openFigure()
  $('pickFigure').onclick = () => $('upload').click()
  $('closeFigure').onclick = () => dialog.close()
  dialog.onclose = release
  dialog.oncancel = e => { if (writing) e.preventDefault() }
  $('upload').onchange = e => {
    if (e.target.files[0]) choose(e.target.files[0])
    e.target.value = ''
  }
  $('library').onchange = e => choose(null, e.target.value)
  $('size').oninput = e => { $('percent').textContent = e.target.value + '%' }
  $('layout').onchange = e => { $('caption').hidden = e.target.value === 'inline' }
  $('number').oninput = showPage
  $('resetCrop').onclick = resetCrop

  function point(e) {
    const r = sheet.getBoundingClientRect()
    const clamp = x => Math.min(1, Math.max(0,x))
    return [clamp((e.clientX - r.left)/r.width), clamp((e.clientY - r.top)/r.height)]
  }
  sheet.onpointerdown = e => {
    if (writing || e.button !== 0) return
    resetCrop()
    start = point(e)
    sheet.setPointerCapture(e.pointerId)
  }
  sheet.onpointermove = e => {
    if (!start) return
    const [x,y] = point(e)
    const left = Math.min(start[0], x), top = Math.min(start[1], y)
    const width = Math.abs(start[0] - x), height = Math.abs(start[1] - y)
    crop = {left, top, width, height}
    $('crop').hidden = false
    Object.assign($('crop').style, {left:left*100+'%', top:top*100+'%', width:width*100+'%', height:height*100+'%'})
  }
  sheet.onpointerup = () => {
    if (!crop || crop.width < .01 || crop.height < .01) return resetCrop()
    start = null
    $('resetCrop').disabled = false
  }
  sheet.onpointercancel = resetCrop

  function code() {
    const opts = doc ? ['page=' + page] : []
    if (doc && crop) {
      const {left, top, width, height} = crop
      const edges = [left * bounds.width, (1-top-height) * bounds.height,
        (1-left-width)*bounds.width, top*bounds.height]
      opts.push('trim={' + edges.map(x => Math.max(0,x).toFixed(2)+'bp').join(' ') + '}', 'clip')
    }
    opts.push('width=' + Number($('size').value)/100 + '\\linewidth')
    const command = '\\includegraphics[' + opts.join(',') + ']{' + path + '}'
    if ($('layout').value === 'inline') return command
    const caption = $('caption').value.trim()
    return ['','\\begin{figure}[htbp]', '  \\centering', '  ' + command,
      ...(caption ? ['  \\caption{' + caption + '}'] : []), '\\end{figure}', ''].join('\n')
  }
  $('insert').onclick = async () => {
    if (anchor.file !== file || anchor.revision !== revision) return message('文件已改变，请重新选择插入位置')
    if (/[{}%#&$^~\\]/.test(path)) return message('路径含 LaTeX 特殊字符，请重命名或从电脑重新选择')
    writing = true
    const inputs = Array.from(dialog.querySelectorAll('button, input, select')).filter(el => !el.disabled)
    inputs.forEach(el => { el.disabled = true })
    try {
      const same = file === project.main
      const main = same ? cm.getValue() : await api('read', {file:project.main})
      const begin = /^[ \t]*\\begin\s*\{document\}/m.exec(main)
      const preamble = main.slice(0, begin?.index ?? main.length).replace(/%[^\n]*/g,'')
      const needsPackage = !/\\(?:usepackage|RequirePackage)\s*(?:\[[^\]]*\]\s*)?\{[^}]*\bgraphicx\b/.test(preamble)
      if (!begin && needsPackage) throw Error('请先在主文件导言区加入 \\usepackage{graphicx}')
      if (!path) path = await api('upload', {}, source)
      const line = '\\usepackage{graphicx}' + (main.includes('\r\n') ? '\r\n' : '\n')
      if (needsPackage && !same) {
        await api('save', {file:project.main, old:main, text:main.slice(0,begin.index)+line+main.slice(begin.index)})
      }
      let pos = anchor.pos
      if (same && begin) {
        const low = begin.index + begin[0].length, high = main.lastIndexOf('\\end{document}')
        const offset = cm.indexFromPos(pos)
        if (offset < low || (high >= low && offset > high)) pos = cm.posFromIndex(high >= low ? high : low)
      }
      const snippet = code()
      cm.operation(() => {
        cm.replaceRange(snippet, pos, pos, 'figure')
        if (needsPackage && same) {
          const at = cm.posFromIndex(begin.index)
          cm.replaceRange(line, at, at, 'figure')
        }
      })
      dialog.close()
      cm.focus()
      cm.scrollIntoView(cm.getCursor(), 50)
      window.refreshTree?.()
    } catch (e) { message(e.message) }
    finally {
      writing = false
      inputs.forEach(el => { el.disabled = false })
    }
  }

  const isFile = e => Array.from(e.dataTransfer.types).includes('Files')
  document.addEventListener('dragover', e => {
    if (!project || !isFile(e) || e.target.closest('#sidebar')) return
    e.preventDefault()
    if (!document.querySelector('dialog[open]')) {
      $('dropOverlay').textContent = '松开鼠标，导入 ZIP 或插入图片'
      $('dropOverlay').hidden = false
    }
  })
  document.addEventListener('dragleave', e => {
    if (!e.relatedTarget) $('dropOverlay').hidden = true
  })
  document.addEventListener('drop', e => {
    $('dropOverlay').hidden = true
    if (!project || !isFile(e) || e.target.closest('#sidebar')) return
    e.preventDefault()
    const item = e.dataTransfer.files[0]
    if (!item || writing) return
    if (dialog.open) return choose(item)
    if (document.querySelector('dialog[open]')) return
    if (/\.(zip|tar\.gz|tgz)$/i.test(item.name)) return importPackage(item)
    if ($('editor').contains(e.target)) cm.setCursor(cm.coordsChar({left:e.clientX,top:e.clientY}, 'window'))
    openFigure(item)
  })
})()
