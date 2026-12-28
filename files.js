'use strict'

;(() => {
  const sidebar = $('sidebar'), toggle = $('treeToggle'), main = sidebar.parentElement
  const narrow = matchMedia('(max-width:1119px)')
  const icons = {
    close:'M6 6l12 12M6 18L18 6',
    refresh:'M20 10a8 8 0 1 0 0 5M20 4v6h-6',
    create:'M13 3H5v18h14V9l-6-6v6h6M8 15h8m-4-4v8',
    mkdir:'M2 19V4h7l3 3h10v12H2m7-6h6m-3-3v6',
    upload:'M12 16V3m-6 6 6-6 6 6M3 15v6h18v-6',
    search:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6',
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
    <div id="treeRows"></div>
    <div id="treeNotice" role="status"></div>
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

  const dialog = $('treeDialog'), search = $('treeQuery'), destination = $('treeDestination'), name = $('treeName')
  const parent = path => path.slice(0, Math.max(0, path.lastIndexOf('/')))
  const basename = path => path.split('/').pop()
  const join = (dir, leaf) => dir ? dir + '/' + leaf : leaf
  const contains = (path, item) => item === path || item.startsWith(path + '/')
  const picture = path => /\.(pdf|png|jpe?g)$/i.test(path)
  const collator = new Intl.Collator('zh', {numeric:true, sensitivity:'base'})
  const expanded = new Set()
  let tree, treeProject, request = 0, target = '', current, operation

  function notice(message = '', error = false) {
    $('treeNotice').textContent = message
    $('treeNotice').classList.toggle('problem', error)
  }

  function reveal(dir) {
    for (; dir; dir = parent(dir)) expanded.add(dir)
  }

  function setOpen(open) {
    sidebar.hidden = !open
    main.classList.toggle('tree-open', open)
    toggle.setAttribute('aria-expanded', open)
    cm.refresh()
  }
  toggle.setAttribute('aria-controls', 'sidebar')
  toggle.onclick = () => setOpen(sidebar.hidden)
  $('treeClose').onclick = () => setOpen(false)
  narrow.onchange = () => setOpen(!narrow.matches)
  setOpen(!narrow.matches)
  document.addEventListener('pointerdown', e => {
    if (narrow.matches && !sidebar.hidden && !sidebar.contains(e.target) && !toggle.contains(e.target)) setOpen(false)
  })

  window.refreshTree = async listing => {
    if (!project) return
    const seq = ++request, id = project.id
    if (treeProject !== id) {
      treeProject = id
      tree = current = null
      search.value = ''
      expanded.clear()
      $('treeBin').open = false
      $('treeRows').replaceChildren()
      $('treeTrash').replaceChildren()
      notice()
    }
    try {
      const result = listing || await api('tree')
      if (id !== project.id || seq !== request) return
      tree = result
      if (current !== file) {
        current = file
        target = parent(file)
        reveal(target)
      }
      if (!tree.dirs.includes(target)) target = ''
      render()
      renderTrash()
    } catch (e) {
      if (seq === request) notice(e.message, true)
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

  function render() {
    if (!tree) return
    $('treeCount').textContent = tree.files.length
    const query = search.value.trim().toLowerCase()
    const groups = new Map(), editable = new Set(project.files)
    function add(path, dir) {
      const folder = parent(path)
      if (!groups.has(folder)) groups.set(folder, [])
      groups.get(folder).push({path, dir})
    }
    const dirs = new Set()
    for (const path of tree.files) {
      if (query && !path.toLowerCase().includes(query)) continue
      add(path, false)
      for (let d = parent(path); d; d = parent(d)) dirs.add(d)
    }
    for (const path of tree.dirs) {
      if (query && !path.toLowerCase().includes(query)) continue
      for (let d = path; d; d = parent(d)) dirs.add(d)
    }
    for (const d of dirs) add(d, true)
    const list = document.createDocumentFragment()
    function rows(folder, depth) {
      const children = groups.get(folder) || []
      children.sort((a, b) => b.dir - a.dir || collator.compare(a.path, b.path))
      for (const {path, dir} of children) {
        const row = document.createElement('div')
        row.className = 'tree-row'
        row.dataset.path = path
        row.classList.toggle('active', file === path)
        row.classList.toggle('target', dir && path === target)
        row.style.setProperty('--indent', (6 + depth * 13) + 'px')
        const label = document.createElement('button')
        label.className = 'tree-label'
        label.title = path
        label.innerHTML = dir ? icon('arrow') + icon('folder')
          : icon(picture(path) ? 'image' : editable.has(path) ? 'text' : 'file')
        const text = document.createElement('span')
        text.textContent = basename(path)
        label.append(text)
        const open = query || expanded.has(path)
        if (dir) label.setAttribute('aria-expanded', Boolean(open))
        if (path === project.main) {
          const badge = document.createElement('small')
          badge.textContent = '主文件'
          label.append(badge)
        }
        label.onclick = async () => {
          notice()
          if (dir) {
            target = path
            if (query) { search.value = ''; reveal(path) }
            else if (open) { expanded.delete(path); target = parent(path) }
            else expanded.add(path)
            render()
            return
          }
          if (cm.getOption('readOnly')) return
          try {
            if (picture(path)) await openFigure(null, path)
            else if (editable.has(path)) {
              if (file !== path) await load(project, path)
              if (narrow.matches) setOpen(false)
              cm.focus()
            } else notice('此文件只能管理，无法在文本编辑器中打开。')
          } catch (e) { notice(e.message, true) }
        }
        row.append(label)
        if (!contains(path, project.main)) {
          row.append(actionButton(path, 'rename', '重命名'), actionButton(path, 'trash', '移至回收站'))
        }
        list.append(row)
        if (dir && open) rows(path, depth + 1)
      }
    }
    rows('', 0)
    if (list.childElementCount) $('treeRows').replaceChildren(list)
    else $('treeRows').innerHTML = '<div class="tree-empty">没有匹配的文件</div>'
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
    if (zip) hints.upload += '\n适用于宏包或素材。不会覆盖同名文件。导入整篇论文请用顶部「导入 ZIP」。'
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
    if (next && project.files.includes(next)) await load(project, next)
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
  search.oninput = render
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
