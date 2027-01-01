'use strict'
;(() => {
  const workspace = document.querySelector('main')
  const titles = {projects:'我的项目', templates:'通用起稿', skills:'写作 Skills', venues:'顶会模板与 CFP'}
  const subtitles = {
    templates:'通用文档只用于起草。正式投稿请前往「顶会模板与 CFP」获取当届官方格式。',
    skills:'选择常用 Skill，打开论文后划选文字，在 AI 助手中使用。',
    venues:'按届次查找官方模板和征稿通知（Call for Papers）。点击「投稿要求」查看核对日期与规则摘要。'
  }
  const icons = {
    file:'M5 3h9l5 5v13H5z M14 3v6h5M9 13h6m-6 4h4',
    pin:'M8 3h8M9 3v6l-4 5v1h14v-1l-4-5V3M12 15v6',
    open:'M4 12h15m-6-6 6 6-6 6',
    polish:'M13 5 4 14l-1 5 5-1 9-9zM15 3l2-2 4 4-2 2M12 21h9',
    abstract:'M4 3h16v18H4zM8 7h8M8 11h8m-8 4h5',
    concise:'M3 7h18M3 12h12M3 17h7m11-4-4 4 4 4',
    reviewer:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6',
    evidence:'M3 21V3m0 18h18M7 16v-6m5 6V5m5 11v-3',
    latex:'M8 6l-6 6 6 6M16 6l6 6-6 6M14 3l-4 18',
    'venue-check':'M20 12v8H4V4h12M8 11l4 4 9-10'
  }
  let tab = 'projects', filter = 'all', entries = [], menu, renaming, importing = false, opening = false
  let catalog = {templates:[], skills:[], venues:[]}, prefs = {}

  function el(tag, cls, text) {
    const item = document.createElement(tag)
    if (cls) item.className = cls
    if (text != null) item.textContent = text
    return item
  }
  function icon(name) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg')
    svg.setAttribute('viewBox','0 0 24 24')
    svg.setAttribute('aria-hidden','true')
    const path = document.createElementNS(svg.namespaceURI,'path')
    path.setAttribute('d',icons[name] || icons.file)
    svg.append(path)
    return svg
  }
  function button(label, click, cls = '') {
    const b = el('button', cls, label)
    b.onclick = async e => {
      try { await click(e) } catch (error) { notice(error.message) }
    }
    return b
  }
  function link(label, url) {
    const a = el('a', 'resourceLink', label + ' ↗')
    a.href = url
    a.target = '_blank'
    a.rel = 'noopener noreferrer'
    return a
  }
  function notice(text = '', success = false) {
    $('homeNotice').textContent = text
    $('homeNotice').classList.toggle('success',success)
    $('homeNotice').hidden = !text
  }
  const dateFormat = new Intl.DateTimeFormat('zh-CN',{
    year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false
  })
  const formatDate = ms => ms ? dateFormat.format(ms) : '尚未打开'
  const titlesOrder = new Intl.Collator('zh-CN')
  const projectSearch = $('searchProject'), projectRows = $('projectRows')
  const searchText = entry => (entry.title+' '+entry.main).normalize('NFKC').toLowerCase()
  const pageSize = 24
  let page = 0
  function closeMenu() {
    if (menu) { menu.hidden = true; menu = null }
  }
  document.addEventListener('click',e => {
    if (!e.target.closest('.moreWrap')) closeMenu()
  })
  document.addEventListener('keydown',e => { if (e.key === 'Escape') closeMenu() })

  async function update(entry, changes) {
    const result = await api('update',{key:entry.id, changes})
    Object.assign(entry,result)
    entry.searchText = searchText(entry)
    drawProjects()
    if ('archived' in changes) notice(changes.archived ? '已移至「已归档」，本地文件保留。' : '项目已恢复到「全部」。',true)
  }
  function row(entry) {
    const item = el('div','projectRow')
    const open = button('', () => enter('recent',{key:entry.id}), 'projectOpen')
    open.disabled = entry.missing
    const mark = el('span','fileMark')
    mark.append(icon('file'))
    const name = el('span','projectLabel')
    name.append(el('b','',entry.title), el('small','',entry.missing ? '主文件已移动，请重新打开' : entry.main))
    open.title = entry.title
    open.append(mark,name)
    const when = el('span','projectDate',formatDate($('sortProject').value === 'modified' ? entry.modified : entry.opened))
    const pin = button('',()=>update(entry,{pinned:!entry.pinned}),'pinAction')
    pin.title = entry.pinned ? '取消置顶' : '置顶'
    pin.setAttribute('aria-label',pin.title)
    pin.setAttribute('aria-pressed',entry.pinned)
    pin.append(icon('pin'))
    const more = el('div','moreWrap'), list = el('div','rowMenu')
    list.hidden = true
    const toggle = button('•••', () => {
      const reveal = list.hidden
      closeMenu()
      if (reveal) { menu = list; list.hidden = false }
    },'moreAction')
    toggle.title = '项目操作'
    toggle.setAttribute('aria-label','项目操作 ' + entry.title)
    list.append(
      button('重命名', () => { closeMenu(); nameProject(null,entry) }),
      button('打开所在文件夹', () => { closeMenu(); return api('reveal',{key:entry.id}) }),
      button(entry.archived ? '取消归档' : '归档项目', () => update(entry,{archived:!entry.archived}))
    )
    more.append(toggle,list)
    item.append(open,when,pin,more)
    return item
  }
  function changePage(index, last = false) {
    page = index
    drawProjects()
    $('projectArea').scrollIntoView({block:'start'})
    const rows = projectRows.querySelectorAll('.projectOpen:enabled')
    const focus = last ? rows[rows.length-1] : rows[0]
    ;(focus || projectSearch).focus()
  }
  function pages(total, offset) {
    const pager = el('div','projectPager')
    const previous = button('上一页',()=>changePage(page-1))
    const next = button('下一页',()=>changePage(page+1))
    previous.disabled = !page
    next.disabled = offset+pageSize >= total
    const range = (offset+1)+'–'+Math.min(total,offset+pageSize)+' / '+total+' 个项目'
    pager.append(el('small','',range),el('i'),previous,next)
    return pager
  }
  function drawProjects() {
    closeMenu()
    const q = projectSearch.value.normalize('NFKC').toLowerCase().trim()
    const sort = $('sortProject').value
    const shown = entries.filter(p => p.archived === (filter === 'archived') &&
      (filter !== 'pinned' || p.pinned) && (!q || p.searchText.includes(q)))
    shown.sort((a,b) => b.pinned - a.pinned || (sort === 'title' ? titlesOrder.compare(a.title,b.title) :
      b[sort] - a[sort] || b.modified - a.modified))
    if (tab === 'projects') $('subtitle').textContent =
      entries.filter(p => !p.archived).length + ' 个项目 · 保存在本机'
    const head = el('div','projectRow projectHead')
    head.append(el('span','','项目名称'), el('span','',sort === 'modified' ? '最近修改' : '最近打开'))
    // Filter and sort the full catalogue, but only build the visible page's
    // buttons, dates and menus. Clamp after archiving the last row on a page.
    page = Math.max(0,Math.min(page,Math.ceil(shown.length/pageSize)-1))
    const offset = page*pageSize
    if (!shown.length) {
      projectRows.replaceChildren(el('div','emptyRow',q ? '没有匹配的项目' : filter === 'all'
        ? '拖入 ZIP、.tar.gz、.tgz、文件夹或 .tex 文件，也可以点击「新建项目」开始写作。'
        : filter === 'archived' ? '暂无归档项目' : '点击项目右侧的图钉，即可将常用论文置顶。'))
    } else {
      projectRows.replaceChildren(head,...shown.slice(offset,offset+pageSize).map(row))
      if (shown.length > pageSize) projectRows.append(pages(shown.length,offset))
    }
  }
  async function fetchProjects() {
    entries = await api('projects')
    for (const entry of entries) entry.searchText = searchText(entry)
    drawProjects()
  }
  function nameProject(slug = 'blank', entry = null) {
    renaming = entry
    $('nameHeading').textContent = entry ? '重命名项目' : '新建项目'
    $('confirmName').textContent = entry ? '保存名称' : '创建并打开'
    $('projectName').value = entry?.title || ''
    $('chooseTemplate').hidden = !!entry
    $('templateChoice').value = slug || 'blank'
    $('nameForm').querySelector('small').textContent = ''
    $('templateChoice').onchange()
    $('projectDialog').showModal()
    $('projectName').focus()
    $('projectName').select()
  }
  $('templateChoice').onchange = () => {
    $('nameHint').textContent = renaming ? '只修改列表中的名称，磁盘目录保持不变。' :
      catalog.templates.find(t=>t.id === $('templateChoice').value)?.description || ''
  }
  $('nameForm').onsubmit = async e => {
    e.preventDefault()
    const title = $('projectName').value.trim()
    $('confirmName').disabled = true
    try {
      if (renaming) await update(renaming,{title})
      else await enter('new',{template:$('templateChoice').value,title})
      $('projectDialog').close()
    } catch (err) { $('nameForm').querySelector('small').textContent = err.message }
    finally { $('confirmName').disabled = false }
  }
  function templateCard(t) {
    const card = button('', () => nameProject(t.id), 'templateCard')
    const preview = el('div','cover ' + t.id)
    const paper = el('div','miniPaper')
    const headings = {journal:'Research Article', conference:'Conference Paper', chinese:'中文研究报告'}
    if (t.id === 'blank') paper.append(el('span','blankPlus','＋'))
    else {
      paper.append(el('b','',headings[t.id] || t.title), el('div','miniAuthor'))
      const cols = el('div','miniColumns')
      for (let i = 0; i < (t.layout === '双栏' ? 2 : 1); i++) {
        const col = el('div','miniColumn')
        col.append(el('div','miniTitle'),el('div','miniParagraph'))
        if (t.id === 'journal') col.append(el('span','miniEquation','f (x) = ∑ wᵢ xᵢ'))
        else col.append(el('div','miniTitle'),el('div','miniParagraph'))
        cols.append(col)
      }
      paper.append(cols)
    }
    preview.append(paper)
    const label = el('div','cardLabel')
    label.append(el('b','',t.title),icon('open'))
    card.append(preview,label)
    if (tab === 'templates') card.append(el('p','',t.description))
    card.title = t.description
    return card
  }
  function resource(item, venue) {
    const dialog = $('resourceDialog')
    $('resourceTitle').textContent = item.title
    $('resourceDescription').textContent = item.description
    const body = $('resourceBody'), actions = $('resourceActions')
    body.replaceChildren()
    actions.replaceChildren()
    if (venue) {
      const list = el('ul')
      list.append(...item.requirements.map(text => el('li','',text)))
      body.append(list, el('small','','核对日期 ' + item.checked + ' · 请以官网原文为准'))
      if (item.cfpUrl) actions.append(link('征稿通知', item.cfpUrl))
      if (item.url !== item.cfpUrl && item.templateUrl) actions.append(link('作者指南',item.url))
      if (item.templateUrl) actions.append(link('官方模板',item.templateUrl))
    } else body.textContent = item.prompt
    const use = button(venue ? '设为默认投稿会议' : '设为默认 Skill', async () => {
      const next = {...prefs, ...(venue ? {venue:item.id, skill:'venue-check'} : {skill:item.id})}
      prefs = await api('favorites',{prefs:next})
      window.configureSkills(catalog,prefs)
      dialog.close()
      drawResources()
      notice('已选择「' + item.title + '」。打开项目，划选文字后点「AI 助手」即可使用。',true)
    },'primary')
    actions.append(el('i'),use)
    dialog.showModal()
  }
  const fields = {vision:'计算机视觉', ml:'机器学习', nlp:'自然语言处理', ai:'人工智能', data:'数据挖掘', graphics:'计算机图形学', other:'其他'}
  const featured = ['iccv-2027','cvpr-2027','acl-2027','eccv-2026','icml-2027','iclr-2027','neurips-2026']
  function venueCard(item) {
    const card = el('article','resourceCard venueCard')
    card.dataset.field = item.field
    const label = el('div','cardLabel')
    const acronym = item.title.replace(/\s+\d{4}$/, '')
    label.append(el('b','',acronym),el('span','edition',item.title.slice(acronym.length).trim()),el('i'),el('small','fieldTag',fields[item.field]))
    const actions = el('div','venueActions')
    if (item.templateUrl) {
      const title = item.archived ? '往届模板' : /\.zip$/i.test(item.templateUrl) ? '模板 ZIP' : '官方模板'
      actions.append(link(title,item.templateUrl))
    } else actions.append(el('span','waiting','模板待公布'))
    if (item.cfpUrl) actions.append(link('CFP',item.cfpUrl))
    else actions.append(link('官网',item.url))
    actions.append(el('i'),button('投稿要求',()=>resource(item,true)))
    card.append(label,el('p','',item.description),actions)
    if (prefs.venue === item.id) card.classList.add('chosen')
    return card
  }
  function drawVenues() {
    const home = tab === 'projects'
    const q = $('venueQuery').value.toLowerCase().trim()
    const rank = v => v.archived ? 100 : featured.includes(v.id) ? featured.indexOf(v.id) : 99
    const matches = catalog.venues.filter(v=>home || (
      (!$('venueField').value || v.field === $('venueField').value) && (!$('readyOnly').checked || v.templateUrl) &&
      [v.title,v.id,v.description,fields[v.field]].join(' ').toLowerCase().includes(q)))
      .sort((a,b)=>rank(a) - rank(b))
    $('venues').replaceChildren(...matches.slice(0,home ? 3 : undefined).map(venueCard))
    if (!matches.length) $('venues').append(el('p','emptyRow','未找到匹配的会议，请更换关键词或筛选条件。'))
  }
  $('venueQuery').oninput = $('venueField').onchange = $('readyOnly').onchange = drawVenues
  $('useZip').onclick = () => $('zipPicker').click()
  function resourceCard(item) {
    const card = el('article','resourceCard')
    const top = el('div','cardLabel')
    top.append(icon(item.id))
    top.append(el('b','',item.title))
    if (prefs.skill === item.id) top.append(el('small','defaultBadge','默认'))
    const actions = el('div','resourceActions')
    actions.append(el('small','',item.mode === 'edit' ? '可替换选区' : '只读建议'))
    actions.append(button('查看指令 →',()=>resource(item,false)))
    card.append(top, el('p','',item.description),actions)
    return card
  }
  function drawResources() {
    const home = tab === 'projects'
    $('templates').replaceChildren(...catalog.templates.slice(0,home ? 4 : undefined).map(templateCard))
    $('skills').replaceChildren(...catalog.skills.slice(0,home ? 3 : undefined).map(s=>resourceCard(s)))
    drawVenues()
  }
  async function fetchResources() {
    catalog = await api('catalog')
    const selected = $('venueField').value
    const groups = Object.keys(fields).filter(key=>catalog.venues.some(v=>v.field===key))
    $('venueField').replaceChildren(new Option('全部领域',''), ...groups.map(key=>new Option(fields[key],key)))
    if (groups.includes(selected)) $('venueField').value = selected
    $('templateChoice').replaceChildren(...catalog.templates.map(t=>new Option(t.title,t.id)))
    window.configureSkills(catalog,prefs)
    drawResources()
  }
  function showTab(name) {
    tab = name
    notice()
    closeMenu()
    $('heading').textContent = titles[tab]
    $('subtitle').textContent = subtitles[tab] || ''
    document.querySelectorAll('#homeNav [data-tab]').forEach(b => b.setAttribute('aria-current', b.dataset.tab === tab ? 'page' : 'false'))
    const home = tab === 'projects'
    for (const part of ['projectArea','projectCommands','quickTitle','skillTitle']) $(part).hidden = !home
    $('reloadCatalog').hidden = home
    $('templates').hidden = tab !== 'templates'
    $('skills').hidden = !home && tab !== 'skills'
    $('venues').hidden = !home && tab !== 'venues'
    $('venueTools').hidden = tab !== 'venues'
    if (home) drawProjects()
    drawResources()
    window.scrollTo(0,0)
  }
  function view(editor) {
    document.body.className = editor ? 'is-editor' : 'is-home'
    workspace.hidden = !editor
    for (const id of ['homeNav','community','home']) $(id).hidden = editor
    for (const id of ['editorActions','layoutControls','project']) $(id).hidden = !editor
    window.scrollTo(0,0)
    window.refreshLayout()
  }
  window.showWorkspace = next => {
    for (const d of document.querySelectorAll('dialog[open]')) d.close()
    view(true)
    document.title = next.title + ' · OpenCoconut'
    $('project').title = next.title
    if (location.hash !== '#paper/' + next.id) history.pushState(null,'','#paper/' + next.id)
  }
  async function enter(op, args) {
    if (opening) return
    opening = true
    try {
      const next = await api(op,args)
      if (next) await load(next,next.main)
    } finally { opening = false }
  }
  async function home() {
    if (opening || importing) return
    if (project) {
      window.closeVoice?.()
      for (const d of document.querySelectorAll('dialog[open]')) d.close()
      $('selection').hidden = true
      cm.setOption('readOnly',true)
      try { await save() } catch (e) { return reportSaveError(e) }
      finally { cm.setOption('readOnly',false) }
      noteChange()
      if (busy) busy.controller.abort()
      busy = false
      window.editorFiles?.clear(project)
      project = null
      preview.clear()
      cm.setValue('')
      cm.clearHistory()
      old = ''
      if ($('download').href) URL.revokeObjectURL($('download').href)
      $('download').removeAttribute('href')
    }
    view(false)
    projectSearch.value = ''
    page = 0
    filter = 'all'
    for (const btn of $('filters').children) btn.setAttribute('aria-pressed',btn.dataset.filter === filter)
    document.title = 'OpenCoconut'
    if (location.hash) history.replaceState(null,'',location.pathname)
    showTab('projects')
    try { await fetchProjects() } catch(e) { notice(e.message) }
  }
  document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>showTab(b.dataset.tab))
  document.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>b.closest('dialog').close())
  document.querySelectorAll('[data-filter]').forEach(b=>b.onclick=()=>{
    filter=b.dataset.filter
    page=0
    for (const btn of $('filters').children) btn.setAttribute('aria-pressed',btn===b)
    notice()
    drawProjects()
  })
  projectSearch.oninput = $('sortProject').onchange = () => {
    page = 0
    drawProjects()
  }
  projectSearch.placeholder = '搜索项目或主文件　/'
  projectSearch.title = '按 / 搜索项目，或粘贴 oc: 引用后按回车返回出处'
  projectSearch.setAttribute('aria-keyshortcuts','/')
  document.addEventListener('keydown', e => {
    if (project || tab !== 'projects' || e.isComposing || e.keyCode === 229 ||
        e.ctrlKey || e.metaKey || e.altKey || document.querySelector('dialog[open]')) return
    if (e.key === '/' && !e.target.closest('input,textarea,select,[contenteditable]')) {
      e.preventDefault()
      closeMenu()
      projectSearch.focus()
      projectSearch.select()
      return
    }
    if (e.target === projectSearch && e.key === 'Enter') {
      e.preventDefault()
      const ref = projectSearch.value.trim()
      const target = /^oc:([a-f0-9]{32}):[a-f0-9]{32}$/.exec(ref)
      if (target) {
        if (!e.repeat && !opening) enter('recent',{key:target[1]}).then(() => {
          if (project?.id === target[1]) window.DocumentMemory.open(ref)
        }).catch(error=>notice(error.message))
        return
      }
      if (!e.repeat) projectRows.querySelector('.projectOpen:enabled')?.click()
      return
    }
    if (!['ArrowUp','ArrowDown'].includes(e.key) ||
        e.target !== projectSearch && !e.target.matches('.projectOpen')) return
    e.preventDefault()
    const rows = Array.from(projectRows.querySelectorAll('.projectOpen:enabled'))
    const index = rows.indexOf(e.target)
    const next = index + (e.key === 'ArrowDown' ? 1 : -1)
    if (rows[next]) rows[next].focus()
    else if (index >= 0 && next < 0 && page) changePage(page-1,true)
    else if (index >= 0 && next === rows.length && projectRows.querySelector('.projectPager button:last-child:enabled'))
      changePage(page+1)
    else if (next < 0) projectSearch.focus()
  })
  $('brand').onclick = home
  $('newProject').onclick = () => nameProject()
  $('reloadCatalog').onclick = () => fetchResources().then(()=>notice('已重新读取本地资源。',true)).catch(e=>notice(e.message))
  const imports = $('imports')
  function showImport() {
    $('importState').textContent = ''
    if (!imports.open) imports.showModal()
  }
  async function transfer(job) {
    if (importing) return
    showImport()
    importing = true
    imports.querySelectorAll('button').forEach(b=>b.disabled=true)
    $('importState').textContent = '正在读取项目…'
    try {
      const next = await job()
      if (next) await load(next,next.main)
      $('importState').textContent = ''
    } catch (e) { $('importState').textContent = e.message }
    finally {
      importing = false
      imports.querySelectorAll('button').forEach(b=>b.disabled=false)
    }
  }
  async function uploadDirectory(title, items) {
    const files = items.filter(({path}) => path && !path.split('/').some(p=>p.startsWith('.') || p === '__MACOSX'))
    if (!files.some(f=>/\.tex$/i.test(f.path))) throw Error('文件夹中没有找到 .tex 文件')
    if (files.length > 10000 || files.reduce((sum,item)=>sum+item.blob.size,0) > 1024**3)
      throw Error('文件夹不能超过 1 GiB 或 10,000 个文件')
    if (files.some(f=>f.blob.size > 256*1024**2)) throw Error('单个文件不能超过 256 MiB')
    const token = await api('folderStart',{title})
    try {
      let count = 0
      for (const {path,blob} of files) {
        $('importState').textContent = '正在复制 ' + (++count) + ' / ' + files.length + '  ·  ' + path
        await api('folder',{token,path},blob)
      }
      return await api('folderEnd',{token})
    } catch (e) {
      await api('folderCancel',{token}).catch(()=>{})
      throw e
    }
  }
  async function droppedFolder(root) {
    const files = []
    async function collect(dir, prefix) {
      const reader = dir.createReader()
      while (true) {
        const batch = await new Promise((ok,fail)=>reader.readEntries(ok,fail))
        if (!batch.length) break
        for (const item of batch) {
          if (item.name.startsWith('.') || item.name === '__MACOSX') continue
          const path = prefix + item.name
          if (item.isDirectory) await collect(item,path + '/')
          else if (item.isFile) {
            const blob = await new Promise((ok,fail)=>item.file(ok,fail))
            files.push({path,blob})
          }
        }
      }
    }
    await collect(root,'')
    return uploadDirectory(root.name,files)
  }
  function single(blob) {
    if (/\.(zip|tar\.gz|tgz)$/i.test(blob.name) && blob.size <= 256*1024**2) return api('import',{},blob)
    if (/\.tex$/i.test(blob.name) && blob.size <= 8*1024**2) return api('tex',{},blob)
    throw Error('请选择 ZIP、.tar.gz 或 .tgz（最多 256 MiB）或 .tex（最多 8 MiB）')
  }
  // Dragging a ZIP onto the editor also switches projects after saving.
  window.importPackage = blob => transfer(()=>single(blob))
  $('importButton').onclick = showImport
  $('openFile').onclick = () => transfer(()=>api('open'))
  imports.oncancel = e => { if (importing) e.preventDefault() }
  for (const type of ['zip','folder','tex']) {
    const picker = $(type+'Picker')
    $('import'+type[0].toUpperCase()+type.slice(1)).onclick=()=>picker.click()
    picker.onchange=()=>{
      const files = Array.from(picker.files)
      picker.value = ''
      if (!files.length) return
      if (type !== 'folder') return transfer(()=>single(files[0]))
      const title = files[0].webkitRelativePath.split('/')[0]
      transfer(()=>uploadDirectory(title,files.map(blob=>({blob,path:blob.webkitRelativePath.slice(title.length+1)}))))
    }
  }
  document.addEventListener('dragover',e=>{
    if (project || !Array.from(e.dataTransfer.types).includes('Files')) return
    e.preventDefault()
    if (!document.querySelector('dialog[open]')) {
      $('dropOverlay').textContent = '松开鼠标，导入文件夹、ZIP、.tar.gz、.tgz 或 .tex'
      $('dropOverlay').hidden = false
    }
  })
  document.addEventListener('drop',e=>{
    if (project || !e.dataTransfer.files.length) return
    e.preventDefault()
    $('dropOverlay').hidden = true
    if (document.querySelector('dialog[open]') && !imports.open) return
    const entry = e.dataTransfer.items[0]?.webkitGetAsEntry?.()
    const blobs = Array.from(e.dataTransfer.files)
    transfer(()=>{
      if (blobs.length !== 1) throw Error('请一次拖入一个项目。多个文件请放到同一目录后导入。')
      return entry?.isDirectory ? droppedFolder(entry) : single(blobs[0])
    })
  })
  async function navigate() {
    const match = /^#paper\/([0-9a-f]{32})$/.exec(location.hash)
    if (!match) return home()
    try { await enter('recent',{key:match[1]}) }
    catch (e) { await home(); notice(e.message) }
  }
  window.addEventListener('popstate',navigate)
  async function start() {
    try {
      prefs = await api('favorites')
      await fetchResources()
    } catch (e) {
      await navigate()
      notice('资源未加载，请检查本地资源文件。' + e.message)
      return
    }
    await navigate()
  }
  start()
})()
