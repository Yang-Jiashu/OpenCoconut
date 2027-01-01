'use strict'

;(() => {
  const sidebar = $('sidebar')
  const icons = {
    close:'M6 6l12 12M6 18L18 6',
    refresh:'M20 10a8 8 0 1 0 0 5M20 4v6h-6',
    create:'M13 3H5v18h14V9l-6-6v6h6M8 15h8m-4-4v8',
    mkdir:'M2 19V4h7l3 3h10v12H2m7-6h6m-3-3v6',
    upload:'M12 16V3m-6 6 6-6 6 6M3 15v6h18v-6',
    search:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6',
    outline:'M4 5h16M4 12h2m4 0h10M4 19h2m4 0h10',
    trash:'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7',
    arrow:'M8 4l8 8-8 8',
    folder:'M2 19V4h7l3 3h10v12H2M2 10h20',
    file:'M13 3H5v18h14V9l-6-6v6h6',
    text:'M13 3H5v18h14V9l-6-6v6h6M8 13h8m-8 4h6',
    image:'M3 4h18v16H3zM3 16l6-6 5 5 3-3 4 4M15 8h1',
    rename:'M4 16 17 3l4 4L8 20l-5 1 1-5zm10-10 4 4'
  }
  const icon = name => `<svg class="tree-${name === 'search' ? 'glass' : name}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${icons[name]}"/></svg>`
  sidebar.innerHTML = `
    <div class="tree-head"><strong>项目文件</strong><span class="tree-count" id="treeCount"></span><i></i>
      <button id="treeRefresh" title="刷新文件列表" aria-label="刷新文件列表">${icon('refresh')}</button>
      <button id="treeClose" title="收起文件栏" aria-label="收起文件栏">${icon('close')}</button></div>
    <div class="tree-tools">
      <button id="treeCreate" title="新建文件">${icon('create')}新文件</button>
      <button id="treeMkdir" title="新建文件夹">${icon('mkdir')}文件夹</button>
      <button id="treeUpload" title="上传文件，也可拖到文件栏">${icon('upload')}上传</button></div>
    <label class="tree-search">${icon('search')}<input id="treeQuery" type="search" placeholder="搜索文件名或路径" aria-label="搜索项目文件"></label>
    <div id="treeRows"><div id="treeWindow"></div></div>
    <div id="treeNotice" role="status"></div>
    <details id="treeOutline" hidden>
      <summary>${icon('outline')}文件大纲<span class="tree-count" hidden></span><i></i>${icon('arrow')}</summary>
      <div class="outline-rows"><div></div></div>
    </details>
    <details id="treeBin"><summary>${icon('trash')}回收站<span class="tree-count" id="trashCount"></span><i></i>${icon('arrow')}</summary><div id="treeTrash"></div></details>
    <input hidden type="file" multiple id="treePicker">
    <dialog id="treeDialog" aria-labelledby="treeTitle"><form id="treeForm">
      <strong id="treeTitle"></strong>
      <label>目标文件夹<select id="treeDestination"></select></label>
      <label>名称<input id="treeName" autocomplete="off" spellcheck="false"></label>
      <label id="bundleOption" hidden><input type="checkbox" id="unpack"> 解压到当前项目，保留包内目录</label>
      <p id="treeHint"></p>
      <p id="treeError" role="alert"></p>
      <div class="row"><i></i><button type="button" id="treeCancel">取消</button><button id="treeConfirm" class="primary">确定</button></div>
    </form></dialog>`

  window.FileOutline?.attach(cm, $('treeOutline'), () => project && /\.tex$/i.test(file))
  const dialog = $('treeDialog'), search = $('treeQuery'), destination = $('treeDestination'), name = $('treeName')
  const parent = path => path.slice(0, Math.max(0, path.lastIndexOf('/')))
  const basename = path => path.split('/').pop()
  const join = (dir, leaf) => dir ? dir + '/' + leaf : leaf
  const contains = (path, item) => item === path || item.startsWith(path + '/')
  const picture = path => /\.(pdf|png|jpe?g)$/i.test(path)
  const collator = new Intl.Collator('zh', {numeric:true, sensitivity:'base'})
  const expanded = new Set()
  const scroller = $('treeRows'), viewport = $('treeWindow')
  const groups = new Map(), visible = new Map()
  const rowHeight = 32, overscan = 8
  let tree, treeProject, request = 0, target = '', current, operation, editable
  let entries = [], filter = '', filterFrame = 0, scrollFrame = 0, pendingSelection
  let first = 0, last = 0, unfilteredTop = 0, unfilteredFile

  function notice(message = '', error = false) {
    $('treeNotice').textContent = message
    $('treeNotice').classList.toggle('problem', error)
  }

  function reveal(dir) {
    for (; dir; dir = parent(dir)) expanded.add(dir)
  }

  // Build the sorted folder index once per directory listing, never per keystroke.
  function indexTree() {
    editable = new Set(tree.editable || project.files)
    groups.clear()
    function add(path, dir) {
      const folder = parent(path)
      if (!groups.has(folder)) groups.set(folder, [])
      groups.get(folder).push({path, dir, key:path.toLowerCase(), depth:path.split('/').length - 1})
    }
    for (const path of tree.dirs) add(path, true)
    for (const path of tree.files) add(path, false)
    for (const children of groups.values()) {
      children.sort((a,b) => b.dir - a.dir || collator.compare(a.key,b.key))
    }
    $('treeCount').textContent = tree.files.length
  }

  window.refreshTree = async listing => {
    if (!project) return
    const owner = project, switched = treeProject !== owner
    // load() also calls refreshTree on simple tab changes. Other calls (e.g.
    // inserting a figure) still retrieve assets, even if file names look unchanged.
    if (!switched && !listing && tree && current !== file) {
      current = file
      target = parent(file)
      reveal(target)
      if (!visible.has(file)) {
        search.value = ''
        render()
      }
      showRow(file)
      return
    }
    const seq = ++request
    if (switched) {
      treeProject = owner
      tree = current = pendingSelection = null
      search.value = filter = target = ''
      expanded.clear()
      groups.clear()
      visible.clear()
      entries = []
      first = last = 0
      $('treeOutline').open = false
      $('treeBin').open = false
      viewport.replaceChildren()
      viewport.style.paddingBlock = ''
      scroller.scrollTop = 0
      $('treeTrash').replaceChildren()
      notice()
    }
    try {
      const result = listing || await api('tree')
      if (owner !== project || seq !== request) return
      tree = result
      // The editable-file list omits binary assets. Compute local speech hints once per listing.
      owner.logoTerms = window.VoiceIntent?.logoTerms(result.files) || []
      const changed = current !== file
      if (changed) {
        current = file
        target = parent(file)
        reveal(target)
      }
      if (!tree.dirs.includes(target)) target = ''
      indexTree()
      render()
      renderTrash()
      if (changed) showRow(file)
    } catch (e) {
      if (seq === request && owner === project) notice(e.message, true)
    }
  }

  function actionButton(path, action, title) {
    const button = document.createElement('button')
    button.className = 'tree-action' + (action === 'trash' ? ' tree-danger' : '')
    button.title = title
    button.setAttribute('aria-label', title + ' ' + path)
    button.innerHTML = icon(action)
    button.onclick = () => promptAction(action, path)
    return button
  }

  function createRow({path, dir, depth}) {
    const row = document.createElement('div')
    row.className = 'tree-row'
    row.dataset.path = path
    row.style.setProperty('--indent', (6 + Math.min(depth, 8) * 13) + 'px')
    const label = document.createElement('button')
    label.className = 'tree-label'
    label.title = path
    label.innerHTML = dir ? icon('arrow') + icon('folder')
      : icon(picture(path) ? 'image' : editable.has(path) ? 'text' : 'file')
    const text = document.createElement('span')
    text.textContent = basename(path)
    label.append(text)
    if (dir) label.setAttribute('aria-expanded', Boolean(filter || expanded.has(path)))
    if (path === project.main) {
      const badge = document.createElement('small')
      badge.textContent = '主文件'
      label.append(badge)
    }
    label.onclick = async () => {
      notice()
      if (dir) {
        target = path
        if (filter) { search.value = ''; reveal(path) }
        else if (expanded.has(path)) { expanded.delete(path); target = parent(path) }
        else expanded.add(path)
        render()
        showRow(path, true)
        return
      }
      if (cm.getOption('readOnly')) return
      try {
        if (picture(path)) await openFigure(null, path)
        else if (editable.has(path)) {
          if (file !== path) await load(project, path)
          window.showPane('sourcePane')
          cm.focus()
        } else notice('此文件只能管理，无法在文本编辑器中打开。')
      } catch (e) { notice(e.message, true) }
    }
    row.append(label)
    if (!contains(path, project.main)) {
      row.append(actionButton(path, 'rename', '重命名'), actionButton(path, 'trash', '移至回收站'))
    }
    return row
  }

  function render() {
    if (!tree || project !== treeProject) return
    const previous = filter
    filter = search.value.trim().toLowerCase()
    if (filter && !previous) {
      unfilteredTop = scroller.scrollTop
      unfilteredFile = file
    }
    const top = filter !== previous ? (filter ? 0 : unfilteredTop) : scroller.scrollTop
    visible.clear()
    entries = []
    function append(folder) {
      for (const item of groups.get(folder) || []) {
        const i = entries.push(item) - 1
        if (item.dir && (filter || expanded.has(item.path))) append(item.path)
        // A matching descendant also keeps the ancestor chain visible.
        if (filter && entries.length === i+1 && !item.key.includes(filter)) entries.pop()
        else visible.set(item.path, i)
      }
    }
    append('')
    draw(true, top)
    if (!filter && previous && file !== unfilteredFile) showRow(file)
  }

  // Scroller coordinates and the row height are both in unscaled CSS pixels.
  // Padding keeps the native scrollbar accurate without allocating every row.
  function draw(reset = false, top = scroller.scrollTop) {
    if (!tree || project !== treeProject) return
    const height = scroller.clientHeight
    top = Math.max(0, Math.min(top, entries.length * rowHeight - height + 12))
    const from = Math.max(0, Math.floor(top / rowHeight) - overscan)
    const to = Math.min(entries.length, Math.ceil((top + height) / rowHeight) + overscan)
    if (reset || from !== first || to !== last) {
      if (reset || from >= last || to <= first) {
        viewport.replaceChildren(...entries.slice(from,to).map(createRow))
      } else {
        // Preserve overlapping rows and focus during ordinary scrolling.
        for (let i = first; i < from; i++) viewport.firstElementChild.remove()
        for (let i = last; i > to; i--) viewport.lastElementChild.remove()
        if (from < first) viewport.prepend(...entries.slice(from,first).map(createRow))
        if (to > last) viewport.append(...entries.slice(last,to).map(createRow))
      }
      first = from
      last = to
      viewport.style.paddingBlock = first * rowHeight + 'px ' + (entries.length - last) * rowHeight + 'px'
      if (!entries.length) viewport.innerHTML = '<div class="tree-empty">没有匹配的文件</div>'
      scroller.scrollTop = top
    }
    for (const row of viewport.children) {
      const selected = row.dataset.path === current
      row.classList.toggle('active', selected)
      if (selected) row.firstElementChild.setAttribute('aria-current', 'true')
      else row.firstElementChild?.removeAttribute('aria-current')
      row.classList.toggle('target', row.dataset.path === target)
    }
  }

  function showRow(path, focus = false) {
    if (treeProject !== project || !visible.has(path)) return
    const index = visible.get(path)
    if (!scroller.clientHeight) {
      pendingSelection = path
      // The pane can close and reopen within one layout frame.
      requestAnimationFrame(() => {
        if (pendingSelection === path && scroller.clientHeight) showRow(path)
      })
      return
    }
    pendingSelection = null
    const start = index * rowHeight, end = start + rowHeight + 2
    if (start < scroller.scrollTop) scroller.scrollTop = start
    else if (end > scroller.scrollTop + scroller.clientHeight) scroller.scrollTop = end - scroller.clientHeight
    draw()
    if (focus) viewport.children[index-first]?.querySelector('.tree-label')?.focus({preventScroll:true})
  }

  scroller.onscroll = () => {
    if (!scrollFrame) scrollFrame = requestAnimationFrame(() => { scrollFrame = 0; draw() })
  }
  new ResizeObserver(() => {
    if (pendingSelection && scroller.clientHeight && visible.has(pendingSelection)) showRow(pendingSelection)
    else draw()
  }).observe(scroller)
  scroller.onkeydown = e => {
    const index = visible.get(e.target.closest('.tree-row')?.dataset.path)
    if (index == null) return
    const next = {ArrowUp:index-1, ArrowDown:index+1, Home:0, End:entries.length-1}[e.key]
    if (!Number.isInteger(next)) return
    e.preventDefault()
    if (entries[next]) showRow(entries[next].path, true)
  }

  function renderTrash() {
    const bin = $('treeTrash')
    $('trashCount').textContent = tree.trash.length
    bin.replaceChildren()
    if (!tree.trash.length) bin.innerHTML = '<div class="tree-empty">回收站为空</div>'
    for (const {path, id} of tree.trash) {
      const row = document.createElement('div'), button = document.createElement('button')
      row.className = 'tree-row'
      const label = document.createElement('span')
      label.title = label.textContent = path
      button.textContent = '还原'
      button.onclick = () => promptAction('restore', path, id)
      row.append(label, button)
      bin.append(row)
    }
  }

  function promptAction(action, path = '', trashId = '', uploads = [], folder = target) {
    if (!tree || dialog.open || cm.getOption('readOnly')) return
    const titles = {
      create:'新建文件', mkdir:'新建文件夹', upload:'上传文件',
      rename:'重命名或移动', trash:'移至回收站', restore:'还原文件'
    }
    const hints = {
      create:'使用 .tex、.bib 或其他文本文件扩展名。', mkdir:'',
      upload: uploads.map(f => f.name).join('\n'),
      rename:'更改名称或位置后，请检查论文中的引用路径。',
      trash:'“' + path + '” 将移至项目回收站，可在侧栏还原。',
      restore:'还原至 “' + path + '”。若该位置已存在同名文件，将保留原文件。'
    }
    const zip = uploads.length === 1 && /\.zip$/i.test(uploads[0].name)
    $('bundleOption').hidden = !zip
    $('unpack').checked = zip
    if (zip) hints.upload += '\n适用于宏包或素材。不会覆盖同名文件。导入整篇论文请返回主页。'
    operation = {action, path, trashId, uploads, project}
    $('treeTitle').textContent = titles[action]
    $('treeHint').textContent = hints[action]
    $('treeError').textContent = ''
    $('treeConfirm').textContent = {trash:'移至回收站', restore:'还原', upload:'上传'}[action] || '确定'
    $('treeConfirm').classList.toggle('destructive', action === 'trash')
    name.parentElement.hidden = !['create','mkdir','rename'].includes(action)
    destination.parentElement.hidden = ['restore','trash'].includes(action)
    destination.replaceChildren(new Option('项目根目录', ''), ...tree.dirs
      .filter(d => action !== 'rename' || !contains(path,d)).map(d => new Option(d,d)))
    destination.value = action === 'rename' ? parent(path) : folder
    name.value = action === 'rename' ? basename(path) : action === 'create' ? 'untitled.tex' : ''
    if (action === 'mkdir') name.value = '新文件夹'
    dialog.showModal()
    if (!name.parentElement.hidden) {
      name.focus()
      name.setSelectionRange(0, name.value.lastIndexOf('.') > 0 ? name.value.lastIndexOf('.') : name.value.length)
    } else if (action === 'trash') $('treeCancel').focus()
  }

  async function submit({action, path, trashId, uploads, project: original}) {
    if (original !== project) throw Error('项目已切换，请重新操作。')
    const dir = destination.value, leaf = name.value.trim()
    if (!name.parentElement.hidden && (!leaf || /^[.]/.test(leaf) || /[\\/]/.test(leaf)))
      throw Error('请输入有效名称，不要使用隐藏文件或路径分隔符。')
    const to = join(dir, leaf)
    if (action === 'rename' && to === path) {
      dialog.close()
      return
    }
    if (action === 'rename' && (tree.files.includes(to) || tree.dirs.includes(to))) {
      throw Error(to + ' 已存在，请更换名称或目标文件夹。')
    }
    const moving = ['rename','trash'].includes(action) && contains(path, file)
    const movedFile = moving && action === 'rename' ? to + file.slice(path.length) : null
    await save()
    if (moving) await load(project, project.main)
    if (original !== project) throw Error('项目已切换，请重新操作。')
    if (action === 'upload' && $('unpack').checked) {
      if (uploads[0].size > 256 * 1024 * 1024) throw Error('ZIP 上限为 256 MiB')
      const imported = await api('bundle', {folder:dir}, uploads[0])
      dialog.close()
      search.value = ''
      reveal(dir)
      await refreshFiles(true)
      notice('已解压 ' + imported.length + ' 个文件到' + (dir || '项目根目录'))
      return
    }
    if (action === 'upload') {
      const used = new Set([...tree.files, ...tree.dirs])
      for (const f of uploads) {
        const dest = join(dir, f.name)
        if (used.has(dest)) throw Error(dest + ' 已存在或重名，未上传。')
        used.add(dest)
      }
      let sent = 0
      for (const f of uploads) {
        if (original !== project) throw Error('项目已切换，已停止上传。')
        $('treeConfirm').textContent = '上传中 ' + (sent + 1) + '/' + uploads.length
        try {
          await uploadFile(f, join(dir, f.name))
          sent++
        } catch (e) {
          if (sent) await refreshFiles(true)
          operation.uploads = uploads.slice(sent)
          $('treeHint').textContent = operation.uploads.map(f => f.name).join('\n')
          $('treeConfirm').textContent = '重试'
          throw Error('已上传 ' + sent + ' 个文件。' + e.message)
        }
      }
    } else {
      await api('manage', {action, path:path || to, to, trashId})
    }
    dialog.close()
    if (original !== project) return
    search.value = ''
    target = action === 'restore' ? parent(path) : action === 'mkdir' ? to : dir
    reveal(target)
    await refreshFiles(action !== 'mkdir')
    const next = action === 'create' ? to : movedFile
    if (original !== project) return
    if (next && project.files.includes(next)) {
      await load(project, next)
      window.showPane('sourcePane')
    }
    notice({upload:'已上传 ' + uploads.length + ' 个文件', restore:'已还原 ' + path,
      trash:'已移至回收站', mkdir:'已创建 ' + to, create:'已创建 ' + to, rename:'已移至 ' + to}[action])
  }

  $('treeForm').onsubmit = async e => {
    e.preventDefault()
    if ($('treeConfirm').disabled) return
    const controls = Array.from(e.target.elements)
    controls.forEach(c => c.disabled = true)
    dialog.oncancel = event => event.preventDefault()
    $('treeError').textContent = ''
    try { await submit(operation) }
    catch (error) {
      if (dialog.open) $('treeError').textContent = error.message
      else notice(error.message, true)
    } finally {
      controls.forEach(c => c.disabled = false)
      dialog.oncancel = null
    }
  }
  dialog.onclose = () => { operation = null }
  $('treeCancel').onclick = () => dialog.close()
  $('treeCreate').onclick = () => promptAction('create')
  $('treeMkdir').onclick = () => promptAction('mkdir')
  $('treeRefresh').onclick = async () => {
    notice()
    try { await refreshFiles() } catch (e) { notice(e.message, true) }
  }
  search.oninput = () => {
    if (!filterFrame) filterFrame = requestAnimationFrame(() => { filterFrame = 0; render() })
  }
  search.onkeydown = e => {
    if (e.isComposing || e.key !== 'ArrowDown' || !entries.length) return
    e.preventDefault()
    showRow(entries[0].path, true)
  }
  $('treeUpload').onclick = () => $('treePicker').click()
  $('treePicker').onchange = e => {
    const files = Array.from(e.target.files)
    e.target.value = ''
    if (files.length) promptAction('upload', '', '', files)
  }
  for (const type of ['dragenter','dragover','dragleave','drop']) {
    sidebar.addEventListener(type, e => {
      if (!e.dataTransfer.types.includes('Files')) return
      e.preventDefault()
      e.stopPropagation()
      $('dropOverlay').hidden = true
      const leaving = type === 'dragleave' && !sidebar.contains(e.relatedTarget)
      if (type !== 'dragleave' || leaving) sidebar.classList.toggle('dragging', type !== 'drop' && !leaving)
      if (type !== 'drop' || !e.dataTransfer.files.length) return
      const path = e.target.closest('.tree-row')?.dataset.path
      const dir = path ? tree.dirs.includes(path) ? path : parent(path) : target
      promptAction('upload', '', '', Array.from(e.dataTransfer.files), dir)
    })
  }
  if (project) window.refreshTree()
})()
