'use strict'
;(() => {
  const pages = $('pages')
  const hint = document.createElement('span')
  hint.id = 'syncHint'
  hint.setAttribute('role', 'status')
  document.body.append(hint)
  let cache, request = 0, timer, unmark, expiry

  function notify(text) {
    clearTimeout(timer)
    hint.textContent = text
    timer = setTimeout(() => { hint.textContent = '' }, 2200)
  }

  function clearMark() {
    clearTimeout(expiry)
    unmark?.()
    unmark = null
  }
  cm.on('change', () => {
    clearMark()
    if (cache?.owner !== project) cache = null
  })

  function ready() {
    return project && preview.doc && !busy && !dirty && !pending && !preview.proof &&
      compiled === revision && $('errors').hidden && !cm.getOption('readOnly')
  }

  function index(token) {
    if (cache?.token !== token || cache.owner !== project) {
      const data = api('sync', {token})
      cache = {token, owner:project, data}
      data.catch(() => { if (cache?.data === data) cache = null })
    }
    return cache.data
  }

  // Reuse the current build's line map for read-only figure lookups too.
  window.sourceMapForBuild = index
  window.navigationHint = notify

  function nearest(map, point, line) {
    let best, distance = Infinity
    const editable = point && new Set(project.files)
    for (const [name, rows] of Object.entries(map || {})) {
      if (point ? !editable.has(name) : name !== file) continue
      for (const [n, page, x, y] of rows) {
        if (n < 1 || page < 1 || page > preview.numPages || (point && page !== point.page)) continue
        // Baselines are much denser than horizontal anchors (about 90 pt
        // apart). A click usually lands a few points above the baseline.
        const score = point ? (x - point.x) ** 2 + 25 * (y - point.y - 3) ** 2 : Math.abs(n - line)
        if (score >= distance) continue
        best = {name, n, page, x, y}
        if (!score) return best
        distance = score
      }
    }
    return best
  }

  function showSource(line) {
    window.showPane('sourcePane')
    const pos = {line, ch:0}
    cm.setCursor(pos)
    cm.scrollIntoView(pos, 80)
    cm.focus()
    const handle = cm.addLineClass(line, 'background', 'sync-line')
    unmark = () => cm.removeLineClass(handle, 'background', 'sync-line')
    expiry = setTimeout(clearMark, 1600)
  }

  function showPDF(node, view, hit) {
    window.showPane('previewPane')
    preview.layout()
    const [x, y] = view.convertToViewportPoint(hit.x + view.viewBox[0], view.viewBox[3] - hit.y)
    const left = x / view.width, top = y / view.height
    node.style.aspectRatio = view.width / view.height
    pages.scrollTo(node.offsetLeft + node.offsetWidth * left - pages.clientWidth / 2,
      node.offsetTop + node.offsetHeight * top - pages.clientHeight * .4)
    preview.schedule()
    // A distant page may still be a placeholder. CSS waits for the final canvas.
    node.style.setProperty('--sync-x', left * 100 + '%')
    node.style.setProperty('--sync-y', top * 100 + '%')
    node.classList.add('sync-target')
    unmark = () => node.classList.remove('sync-target')
    expiry = setTimeout(clearMark, 5000)
  }

  async function jump(point) {
    const id = ++request, owner = project, version = revision, {doc, sync} = preview
    if (!ready()) return notify('请等全文编译成功后再定位')
    if (!sync) return notify('这份 PDF 暂无源码定位信息')
    let tab = loadId
    const line = cm.getCursor().line + 1
    const current = () => id === request && ready() && owner === project && version === revision &&
      doc === preview.doc && sync === preview.sync && tab === loadId
    clearMark()
    hint.textContent = ''
    try {
      const map = await index(sync)
      if (!current() || cm.getCursor().line + 1 !== line) return
      const hit = nearest(map, point, line)
      if (!hit) return notify('此处未找到对应的正文')
      if (point) {
        if (preview.active.get(point.node) !== point.slot || selecting()) return
        if (hit.name !== file) {
          const opening = load(owner, hit.name)
          tab = loadId
          await opening
        }
        if (!current() || hit.name !== file) return
        if (hit.n > cm.lineCount()) return notify('行号已变化，请重新编译')
        showSource(hit.n - 1)
      } else {
        const page = await doc.getPage(hit.page)
        if (!current() || cm.getCursor().line + 1 !== line) return
        const node = pages.children[hit.page - 1]
        if (!node || ['fallback', 'proof', 'error'].includes(node.dataset.state)) return notify('请等待页面更新')
        showPDF(node, page.getViewport({scale:1}), hit)
      }
    } catch {
      if (current()) notify('定位信息不可用，请重新编译')
    }
  }

  function selecting() {
    const selection = window.getSelection()
    return selection && !selection.isCollapsed && pages.contains(selection.anchorNode)
  }

  function target(event) {
    if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || selecting()) return
    const node = event.target.closest('.pdf-sheet')
    const slot = preview.active.get(node)
    if (node?.dataset.state === 'ready' && slot?.ready && slot.canvas.dataset.state === 'ready') return {node, slot}
  }

  // Suppress native word selection on the second press only. Drag selection
  // and the existing writing tools still use the PDF.js text layer.
  pages.addEventListener('mousedown', event => {
    if (event.detail === 2 && ready() && preview.sync && target(event)) event.preventDefault()
  })
  pages.addEventListener('dblclick', event => {
    const source = target(event)
    if (!source || !ready() || !preview.sync) return
    const {node, slot} = source
    const rect = node.getBoundingClientRect()
    const view = slot.view
    const [x, y] = view.convertToPdfPoint((event.clientX - rect.left) * view.width / rect.width,
      (event.clientY - rect.top) * view.height / rect.height)
    return jump({...source, page:Number(node.dataset.pageNumber), x:x - view.viewBox[0], y:view.viewBox[3] - y})
  })
  $('toPdf').onclick = () => jump()
})()
