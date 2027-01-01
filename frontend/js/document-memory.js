'use strict'
// Local citations link selected excerpts across source, PDF and static HTML.
;(() => {
  const dialog = $('documentMemory'), body = $('memoryBody'), back = $('memoryBack')
  const message = $('memoryStatus')
  let owner, generation = 0, records = [], query = ''
  const node = (tag,text = '',cls = '') => {
    const el = document.createElement(tag)
    el.className = cls
    el.textContent = text
    return el
  }
  const row = (...elements) => {
    const el = node('div','','mem-actions')
    el.append(...elements)
    return el
  }
  const fold = text => text.trim().replace(/\s+/gu,' ')
  const alive = id => id === generation && dialog.open && project === owner
  const notice = (text,problem = false) => {
    message.classList.toggle('mem-error',problem)
    message.textContent = text
  }
  const button = (title,action,cls = '') => {
    const b = node('button',title,cls)
    b.onclick = async () => {
      if (project !== owner || !dialog.open) return
      const id = generation
      b.disabled = true
      try { await action() }
      catch (error) { if (alive(id)) notice(error.message,true) }
      finally { b.disabled = false }
    }
    return b
  }
  function show(title,previous) {
    generation++
    $('memoryHeading').textContent = title
    back.hidden = !previous
    back.onclick = previous || null
    body.replaceChildren()
    notice('')
    dialog.scrollTop = 0
  }
  function start() {
    owner = project
    records = []
    query = ''
    if (!dialog.open) dialog.showModal()
  }
  dialog.addEventListener('close',() => {
    if (dialog.open) return
    generation++
    owner = null
    records = []
    back.onclick = null
    body.replaceChildren()
  })
  $('memoryClose').onclick = () => dialog.close()
  async function request(command,params = {}) {
    const id = generation
    if (!alive(id)) throw Error('请重新打开文档摘录')
    const result = await api('documentMemory',{command,...params})
    if (!alive(id)) throw Error('文档已切换')
    return result
  }
  function error(text) {
    start()
    show('文档摘录')
    notice(text,true)
  }
  const label = a => a.kind === 'pdf' ? 'PDF 第 '+a.page+' 页' :
    a.kind === 'html' ? 'HTML '+(a.fragment ? '#'+a.fragment : '第 '+(a.index+1)+' 段') :
      a.file+' 第 '+(a.from.line+1)+' 行'
  const origins = item => item.anchors.map(label).join('　/　')
  const excerpt = item => node('blockquote',item.quote || '仅记录 PDF 区域，未保存图片。')
  function summary(item) {
    body.append(node('div',origins(item),'mem-origin'),excerpt(item))
    if (item.note) body.append(node('p',item.note,'mem-note'))
  }
  async function init(ready) {
    start()
    show('文档摘录')
    const id = generation
    try {
      records = await request('list')
      ready()
    } catch (e) { if (alive(id)) notice(e.message,true) }
  }
  function open(ref) {
    return init(() => {
      const hit = ref && records.find(item => item.ref === ref)
      if (hit) return detail(hit)
      library()
      if (ref) notice('没有这条引用，可能已从本机删除。',true)
    })
  }
  function library() {
    show('文档摘录')
    const input = node('input')
    input.type = 'search'
    input.placeholder = '查找摘录、备注或 oc: 引用'
    input.setAttribute('aria-label','搜索文档摘录')
    input.value = query
    const entries = node('div','','mem-entries')
    const draw = () => {
      query = input.value
      const term = fold(query).toLowerCase()
      const hits = records.filter(item =>
        fold([item.ref,item.note,item.quote,origins(item)].join(' ')).toLowerCase().includes(term))
      entries.replaceChildren()
      for (const item of hits) {
        const b = button('',()=>detail(item),'mem-hit')
        b.append(node('small',origins(item)),node('span',item.note || item.quote))
        entries.append(b)
      }
      if (!hits.length) entries.append(node('p',!records.length ?
        '在源码或 PDF 里划选一段文字，点「保存摘录」。也可以从 HTML 文件选择一段。' : '没有匹配的摘录。','mem-empty'))
    }
    input.oninput = draw
    const tools = row(input,button('从 HTML 摘录',()=>pickHTML()))
    const files = project.files.filter(path=>/\.html$/i.test(path))
    if (files.length) {
      const select = node('select')
      select.setAttribute('aria-label','项目中的 HTML')
      for (const path of files) select.append(new Option(path,path))
      body.append(row(select,button('读取项目 HTML',()=>readProject(select.value))))
    }
    body.append(tools,entries,
      node('small','本项目共 '+records.length+' 条 · 仅存于本机。'))
    draw()
    input.focus()
  }
  function write(draft,previous = library) {
    show('保存摘录',previous)
    summary(draft)
    const note = node('textarea')
    note.maxLength = 400
    note.placeholder = draft.quote ? '记下这段为什么重要（可选）' : '写一句备注，方便以后找回这个区域'
    note.setAttribute('aria-label','摘录备注')
    const matches = draft.quote ? records.filter(item => fold(item.quote) === fold(draft.quote)) : []
    const candidate = matches.length === 1 && matches[0]
    const compatible = candidate && draft.anchors.some(a => !candidate.anchors.some(b=>a.kind===b.kind)) &&
      draft.anchors.every(a => {
        const prior = candidate.anchors.find(b=>a.kind===b.kind)
        return (!prior || JSON.stringify(prior) === JSON.stringify(a)) &&
          (a.kind !== 'source' || draft.quote === candidate.quote)
      })
    const persist = async item => {
      const result = await request('save',{...draft,note:item ? item.note : note.value.trim(),link:item?.id})
      records = [result,...records.filter(r=>r.id !== result.id)]
      detail(result)
      notice(item ? '已关联新出处，原引用保持有效。' : '已存于本机。')
    }
    if (compatible) {
      const link = button('关联原记录',()=>persist(candidate))
      note.oninput = () => { link.disabled = !!note.value.trim() }
      body.append(node('p','已有相同引文 · '+origins(candidate)+(candidate.note ? '\n原备注 · '+candidate.note : ''),'mem-note'),
        row(link,node('small','保留原备注，或填写新备注另存。')))
    } else if (matches.length) body.append(node('small','已有相同引文，当前出处会单独保存。'))
    body.append(note,row(button(compatible ? '另存一条' : '保存到本机',()=>persist(null),'primary'),
      node('small','不会写入论文或发给模型。')))
    note.focus()
  }

  async function readProject(path,existing) {
    if (!project.files.includes(path) || !/\.html$/i.test(path)) throw Error('请核对项目中的 HTML 文件。')
    if (path === file && (dirty || saving)) throw Error('请等 HTML 保存后再读取。')
    const id = generation
    const html = await api('read',{file:path})
    if (alive(id)) await inspectHTML(html,existing,path)
  }
  async function inspectHTML(html,existing,path) {
    const {edition,rows} = await request('html',{html})
    if (!existing) return chooseBlock(edition,rows,path)
    const anchor = existing.anchors.find(a=>a.kind==='html')
    const exact = anchor.edition === edition
    const matches = rows.filter(r => !r.truncated && fold(existing.quote) === r.text &&
      (!exact || r.index === anchor.index && r.fragment === anchor.fragment))
    if (matches.length !== 1) throw Error('无法唯一核对引文，请核对原始 HTML 文件。')
    const match = matches[0]
    show('HTML 原文',()=>detail(existing))
    body.append(node('small',exact ? '已核对文件版本和段落。' : '文件版本不同，仅按唯一引文重新定位，请核对。'))
    for (const r of rows.slice(Math.max(0,match.index-1),match.index+2))
      body.append(node(r === match ? 'blockquote' : 'p',r.text))
  }
  function pickHTML(existing) {
    const input = node('input')
    input.type = 'file'
    input.accept = '.html,.htm,text/html'
    const id = generation
    input.onchange = async () => {
      const file = input.files[0]
      if (!file || !alive(id)) return
      try {
        if (file.size > 2000000) throw Error('请选择 2 MB 以内的 UTF-8 HTML。')
        const html = new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer())
        if (!alive(id)) return
        await inspectHTML(html,existing)
      } catch (e) { if (alive(id)) notice(e.message,true) }
    }
    input.click()
  }
  function chooseBlock(edition,rows,path) {
    show('选择 HTML 段落',library)
    const search = node('input'), list = node('div','','mem-entries')
    search.type = 'search'
    search.placeholder = '按原文或 HTML 元素 ID 查找'
    search.setAttribute('aria-label','查找 HTML 段落')
    const draw = () => {
      list.replaceChildren()
      const q = search.value.toLowerCase().trim()
      const hits = rows.filter(r=>(r.fragment+' '+r.text).toLowerCase().includes(q))
      for (const r of hits.slice(0,100)) {
        const a = {kind:'html',index:r.index,edition,fragment:r.fragment,file:path}
        const b = button('',()=>write({quote:r.text,anchors:[a]},()=>chooseBlock(edition,rows,path)),'mem-hit')
        b.append(node('small',label(a)+(r.truncated ? ' · 超过 2,000 字，无法保存' : '')),node('span',r.text))
        b.disabled = r.truncated
        list.append(b)
      }
      if (hits.length > 100 || !hits.length) list.append(node('p',hits.length ? '仅列出前 100 段，可按关键词缩小范围。' : '未找到段落。'))
    }
    search.oninput = draw
    body.append(node('small','仅读取静态正文，不运行网页脚本。保存后只保留选段与位置。'),search,list)
    draw()
    search.focus()
  }

  function detail(item) {
    show('摘录出处',library)
    summary(item)
    const jump = row()
    for (const a of item.anchors) {
      if (a.kind === 'html') jump.append(a.file ? button('定位 HTML',()=>readProject(a.file,item)) :
        button('核对 HTML 原文件',()=>pickHTML(item)))
      else jump.append(button(a.kind === 'pdf' ? '定位 PDF' : '定位源码',async () => {
        const id = generation
        await MemoryLocation.reveal(item,a.kind,()=>alive(id))
        if (alive(id)) dialog.close()
      }))
    }
    const reference = node('input')
    reference.readOnly = true
    reference.value = item.ref
    reference.setAttribute('aria-label','文档引用')
    reference.onclick = () => reference.select()
    const copy = button('复制引用',async () => {
      reference.select()
      try { await navigator.clipboard.writeText(item.ref); notice('在本机 OpenCoconut 主页粘贴引用，按回车即可返回。') }
      catch { notice('已选中引用，请按 ⌘C 或 Ctrl+C 复制。') }
    })
    const download = button('导出 HTML + JSON',async () => {
      const blob = await request('export',{key:item.id})
      const a = node('a')
      a.href = URL.createObjectURL(blob)
      a.download = 'evidence-'+item.id.slice(0,8)+'.zip'
      a.click()
      setTimeout(()=>URL.revokeObjectURL(a.href),60000)
    },'primary')
    const remove = button('删除',() => {
      show('删除这条摘录？',()=>detail(item))
      summary(item)
      body.append(node('p','仅删除本机摘录。原文和导出副本会保留，原引用将失效。'),
        button('确认删除',async () => {
          await request('delete',{key:item.id})
          records = records.filter(r=>r.id !== item.id)
          library()
        },'mem-danger'))
    },'mem-danger')
    body.append(jump,row(reference,copy),row(download,remove),
      node('small','在本机主页粘贴引用可返回出处。导出的 ZIP 仅含本条摘录、备注和定位信息。'))
  }
  function region(location) {
    const tag = preview.etag?.replace(/^"([0-9a-f]{64})"$/,'$1')
    if (!/^[0-9a-f]{64}$/.test(tag) || busy || pending || dirty || preview.proof || compiled !== revision ||
        location.edition !== $('pages').dataset.documentId) return error('请先编译并重新定位 PDF 区域。')
    const {page,box} = location
    init(()=>write({quote:'',anchors:[{kind:'pdf',page,box,edition:tag}]}))
  }
  window.workspaceTools.memory = () => open()
  window.DocumentMemory = {save:draft=>init(()=>write(draft)),open,region,error}
})()
