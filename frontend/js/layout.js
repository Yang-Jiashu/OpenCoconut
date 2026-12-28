'use strict'
;(() => {
  const main = $('sidebar').parentElement
  const controls = $('layoutControls'), uiZoom = $('uiZoom')
  const panes = [$('sidebar'), $('sourcePane'), $('previewPane')]
  const labels = ['文件树', '源代码', 'PDF 预览']
  const prefs = {scale:100, visible:[true, true, true], sidebar:236, split:.5}
  const clamp = (n, min, max) => Math.max(min, Math.min(max, n))
  const gripWidth = 6
  let drawerOpen = false, drawer = false, geometry, drag, changed = false
  let frame = 0, writeTimer

  function button(parent, id, text, label) {
    const el = document.createElement('button')
    el.id = id
    el.type = 'button'
    el.title = label
    el.setAttribute('aria-label', label)
    el.innerHTML = text
    parent.append(el)
    return el
  }

  controls.setAttribute('role', 'group')
  controls.setAttribute('aria-label', '编辑器布局')
  const buttons = panes.map((pane, i) => {
    const icon = `<svg width="19" height="17" viewBox="0 0 22 18" fill="none" aria-hidden="true">
      <rect x="1" y="1" width="20" height="16" rx="2.5" stroke="currentColor" stroke-width="1.4"/>
      <rect x="${[3,8.5,14][i]}" y="3" width="5" height="12" rx="1" fill="currentColor"/>
    </svg>`
    const el = button(controls, 'toggle-' + pane.id, icon, labels[i])
    el.setAttribute('aria-controls', pane.id)
    el.onclick = () => setPane(i, pane.hidden)
    return el
  })
  $('treeClose').onclick = () => setPane(0, false)
  document.addEventListener('pointerdown', e => {
    if (drawer && drawerOpen && !panes[0].contains(e.target) && !controls.contains(e.target)) {
      drawerOpen = false
      layout()
    }
  })
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && drawerOpen && !document.querySelector('dialog[open]')) {
      drawerOpen = false
      layout()
      buttons[0].focus()
    }
  })

  uiZoom.setAttribute('role', 'group')
  uiZoom.setAttribute('aria-label', '页面缩放')
  const minus = button(uiZoom, 'uiMinus', '−', '缩小整个页面')
  const reset = button(uiZoom, 'uiReset', '100%', '恢复页面至 100%')
  const plus = button(uiZoom, 'uiPlus', '+', '放大整个页面')
  minus.onclick = () => setScale(prefs.scale - 10)
  reset.onclick = () => setScale(100)
  plus.onclick = () => setScale(prefs.scale + 10)

  const empty = document.createElement('div')
  empty.className = 'empty-workspace'
  const restore = button(empty, 'restorePanes', '恢复三栏', '恢复三栏')
  restore.onclick = () => {
    prefs.visible.fill(true)
    prefs.sidebar = 236
    prefs.split = .5
    layout()
    persist()
  }
  main.append(empty)
  const gutters = [0,1].map(i => {
    const bar = document.createElement('div')
    bar.className = 'pane-divider'
    bar.tabIndex = 0
    bar.setAttribute('role','separator')
    bar.setAttribute('aria-orientation','vertical')
    bar.setAttribute('aria-label','调整' + labels[i] + '宽度')
    bar.title = '拖动调整栏宽，双击复位'
    panes[i].after(bar)
    bar.onpointerdown = e => {
      if (e.button !== 0) return
      e.preventDefault()
      drag = {index:i, x:e.clientX, start:i ? geometry.code : geometry.tree}
      bar.setPointerCapture(e.pointerId)
      main.classList.add('is-resizing')
    }
    bar.onpointermove = e => {
      if (!drag || drag.index !== i) return
      sizePane(i, drag.start + e.clientX - drag.x)
    }
    bar.onlostpointercapture = () => {
      if (!drag) return
      drag = null
      main.classList.remove('is-resizing')
      persist()
    }
    bar.onkeydown = e => {
      if (!['ArrowLeft','ArrowRight'].includes(e.key)) return
      e.preventDefault()
      sizePane(i, (i ? geometry.code : geometry.tree) + (e.key === 'ArrowLeft' ? -20 : 20))
      persist()
    }
    bar.ondblclick = () => {
      if (i) prefs.split = .5
      else prefs.sidebar = 236
      layout()
      persist()
    }
    return bar
  })
  main.classList.add('workspace-panes')
  function sizePane(i, width) {
    const {scale, minTree, maxTree, minCode, rest} = geometry
    if (i === 0) prefs.sidebar = clamp(width, minTree, maxTree) / scale
    else prefs.split = clamp(width, minCode, rest - minCode) / rest
    schedule()
  }

  function persist() {
    changed = true
    clearTimeout(writeTimer)
    writeTimer = setTimeout(() => api('layout', {prefs}).catch(console.warn), 120)
  }
  function setPane(i, open) {
    if (drawer && i === 0) drawerOpen = open
    else prefs.visible[i] = open
    if (i !== 0) drawerOpen = false
    layout()
    persist()
  }
  window.showPane = id => {
    const i = panes.findIndex(p => p.id === id)
    if (i >= 0 && (panes[i].hidden || (i !== 0 && drawerOpen))) setPane(i, true)
  }
  function setScale(value, save = true) {
    prefs.scale = clamp(value, 70, 150)
    minus.disabled = prefs.scale <= 70
    plus.disabled = prefs.scale >= 150
    reset.textContent = prefs.scale + '%'
    document.documentElement.style.setProperty('--ui-scale', prefs.scale / 100)
    // Keep PDF text sharp. Change render resolution instead of enlarging an old bitmap.
    preview.setUiScale(prefs.scale / 100)
    layout()
    if (save) persist()
  }

  function schedule() {
    if (!frame) frame = requestAnimationFrame(() => {
      frame = 0
      layout()
    })
  }
  function layout() {
    const width = main.clientWidth
    if (!width) return
    const height = Math.max(200, Math.floor(innerHeight - main.getBoundingClientRect().top - scrollY))
    main.style.height = height + 'px'
    const scale = prefs.scale / 100
    const header = document.querySelector('header')
    header.classList.toggle('tight', width / scale < 1080)
    header.classList.toggle('narrow', width / scale < 805)
    const [files, code, pdf] = prefs.visible
    const minTree = Math.round(218 * scale), minCode = Math.round(305 * scale)
    const both = code && pdf
    const stacked = both && width < 2 * minCode + gripWidth
    const minContent = both ? 2 * minCode + gripWidth : minCode
    drawer = (code || pdf) && width < minTree + minContent + gripWidth
    if (!drawer) drawerOpen = false
    const showTree = drawer ? drawerOpen : files
    const splitTree = showTree && !drawer && (code || pdf)
    const maxTree = Math.min(Math.round(520 * scale), width - minContent - gripWidth)
    const tree = splitTree ? Math.round(clamp(prefs.sidebar * scale, minTree, maxTree)) : 0
    const rest = width - (splitTree ? tree + gripWidth : 0) - (both ? gripWidth : 0)
    const source = Math.round(clamp(prefs.split * rest, minCode, rest - minCode))
    geometry = {scale, tree, minTree, maxTree, code:source, minCode, rest}
    main.classList.toggle('tree-drawer', drawer)
    main.classList.toggle('stacked', stacked)
    main.classList.toggle('compact-workspace', width / scale < 1140)
    panes.forEach((pane, i) => {
      const visible = i === 0 ? showTree : prefs.visible[i]
      pane.hidden = !visible
      buttons[i].setAttribute('aria-pressed', visible)
      buttons[i].title = (visible ? '收起' : '显示') + labels[i]
    })
    empty.hidden = !!(showTree || code || pdf)
    gutters[0].hidden = !splitTree
    gutters[1].hidden = !both || stacked
    const columns = []
    if (splitTree) columns.push(tree + 'px', gripWidth + 'px')
    if (both && !stacked) columns.push(source + 'px', gripWidth + 'px')
    columns.push('minmax(0,1fr)')
    main.style.gridTemplateColumns = columns.join(' ')
    gutters[0].setAttribute('aria-valuenow', Math.round(tree / width * 100))
    gutters[1].setAttribute('aria-valuenow', Math.round(prefs.split * 100))
    if (code) cm.refresh()
    if (pdf) preview.schedule()
  }

  window.refreshLayout = layout
  const resize = new ResizeObserver(schedule)
  resize.observe(main)
  resize.observe(document.querySelector('header'))
  window.addEventListener('resize', schedule)
  setScale(100, false)
  api('layout').then(saved => {
    if (changed || !saved) return
    if (Array.isArray(saved.visible) && saved.visible.length === 3) prefs.visible = saved.visible.map(Boolean)
    if (Number.isFinite(saved.sidebar)) prefs.sidebar = clamp(saved.sidebar, 218, 520)
    if (Number.isFinite(saved.split)) prefs.split = clamp(saved.split, .05, .95)
    setScale(Number.isFinite(saved.scale) ? saved.scale : 100, false)
  }).catch(console.warn)
})()
