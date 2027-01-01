'use strict'
// Local navigation only. Use the same evidence, figure and file resolvers as
// the reader, without creating a session or sharing the query or its results.
;(() => {
  const modal = $('paperSearch'), input = $('paperQuery'), list = $('paperResults')
  const feedback = $('paperFeedback'), back = $('paperBack')
  const stale = '内容已变化，请重新搜索。'
  const buildToken = () => preview.doc && !busy && !preview.proof && compiled === revision &&
    $('errors').hidden && preview.sync

  function option(row,query,index) {
    const button = document.createElement('button'), title = document.createElement('strong')
    button.setAttribute('role','option')
    button.tabIndex = -1
    button.id = 'paperResult'+index
    title.textContent = row.quick || row.box ? row.label : row.page ? 'PDF 第 '+row.page+' 页' :
      [row.label,row.path,'第 '+row.line+' 行'].filter(Boolean).join(' · ')
    button.append(title)
    const text = row.detail.replace(/\s+/g,' ').trim()
    const at = query ? text.toLowerCase().indexOf(query.toLowerCase()) : -1
    const start = Math.max(0,at-40), end = start+Math.max(155,query.length+70)
    if (start) button.append('…')
    if (at < 0) button.append(text.slice(start,end))
    else {
      const mark = document.createElement('mark')
      mark.textContent = text.slice(at,at+query.length)
      button.append(text.slice(start,at),mark,text.slice(at+query.length,end))
    }
    if (end < text.length) button.append('…')
    return button
  }

  function setup({documents,find,page,blocked,move}) {
    let job, timer, active = 0, origin, jumping = false, mark, expiry, quick = false
    const paperPrompt = input.placeholder
    // File mode uses only the existing inventory. Open the chosen path once,
    // through the guarded load() path, even for non-TeX sources.
    function fileRows(task) {
      const {doc,path,query} = task
      const q = query.toLowerCase(), terms = q.split(/\s+/)
      const recent = new Set(Array.from(doc.positions?.keys() || []).reverse())
      const available = new Set(doc.files), buckets = [[],[],[],[]]
      let count = 0
      for (const name of new Set([...recent,doc.main,...doc.files])) {
        if (!available.has(name) || (!query && name === path && doc.files.length > 1)) continue
        const key = name.toLowerCase()
        if (!terms.every(term=>key.includes(term))) continue
        const leaf = name.slice(name.lastIndexOf('/')+1)
        const rank = !q || key === q ? 0 : leaf.toLowerCase() === q ? 1 :
          leaf.toLowerCase().startsWith(q) ? 2 : 3
        count++
        if (buckets[rank].length >= 20) continue
        const tag = name === path ? '当前' : name === doc.main ? '主文件' : recent.has(name) ? '最近打开' : ''
        buckets[rank].push({path:name,quick:true,label:tag ? leaf+' · '+tag : leaf,detail:name})
      }
      task.more = count > 20
      return buckets.flat().slice(0,20)
    }
    function clearMark() {
      clearTimeout(expiry)
      mark?.clear()
      mark = null
    }
    cm.on('cursorActivity',clearMark)
    // A PDF jump uses the same region overlay as voice. Expire only our
    // own box, including when a new edition reuses the same sheet nodes.
    const pages = $('pages')
    let hit
    function clearPDF() {
      if (!hit) return
      const {sheet,inset,timer} = hit
      hit = null
      clearTimeout(timer)
      if (sheet.style.getPropertyValue('--voice-region') === inset) {
        sheet.classList.remove('voice-region')
        sheet.style.removeProperty('--voice-region')
      }
    }
    function revealPDF(row) {
      const sheet = window.VoiceVisual.focus(row)
      if (!sheet) return
      hit = {sheet,inset:sheet.style.getPropertyValue('--voice-region'),page:row.page,
        timer:setTimeout(clearPDF,5000)}
    }
    pages.addEventListener('scroll',()=>{
      if (hit && preview.proofPage() !== hit.page) clearPDF()
    },{passive:true})
    new MutationObserver(clearPDF).observe(pages,{attributes:true,attributeFilter:['data-document-id']})
    cm.on('change',clearPDF)
    function reveal(row,text,query) {
      // A search jump must never turn the next keystroke into a replacement
      // of a whole paragraph or figure. Highlight without selecting.
      const literal = text.slice(row.at,row.end).toLowerCase().indexOf(query.toLowerCase())
      const start = literal < 0 ? row.at : row.at+literal
      const end = literal < 0 ? row.end : start+query.length
      const from = cm.posFromIndex(start)
      clearMark()
      cm.setCursor(from)
      cm.scrollIntoView(from,64)
      cm.focus()
      if (end > start) {
        mark = cm.markText(from,cm.posFromIndex(end),{className:'paper-hit'})
        expiry = setTimeout(clearMark,5000)
      }
    }
    async function search(task) {
      if (quick) return fileRows(task)
      const {doc,path,signal,query} = task
      // Resolve page-relative objects before interpreting a bare page
      // number. This path only reads the compiled PDF, without SyncTeX.
      const address = window.VoiceIntent.documentQuery(query)?.target
      if (address) {
        if (address.error) throw Error(address.error)
        const pdf = preview.doc, edition = pages.dataset.documentId
        if (!pdf || busy || preview.proof || compiled !== revision || !$('errors').hidden)
          throw Error('请先编译当前稿件，再查找 PDF 内容。')
        const relative = address.currentPage || address.document.currentPage
        const anchor = relative && preview.proofPage()
        task.verify = () => live(task) && pdf === preview.doc && edition === pages.dataset.documentId &&
          !busy && !preview.proof && compiled === revision && $('errors').hidden &&
          (!relative || anchor === preview.proofPage())
        const row = await window.VoiceVisual.documentHit(address,task.verify)
        if (!task.verify()) throw Error(stale)
        if (row.error) throw Error(row.error)
        return [row]
      }
      const target = window.VoiceIntent.visual(query)?.target
      const get = documents.open(doc,path,signal)
      if (target?.error) throw Error(target.error)
      if (target?.currentPage) {
        target.page = preview.proofPage()
        if (!target.page) throw Error('请打开预览或指定 PDF 页码。')
      }
      if (target && (target.figure || target.ordinal)) {
        const token = buildToken()
        const lookup = window.VoiceFigureLookup
        if (target.page && target.ordinal) {
          // A page-relative ordinal needs just that page's caption text.
          if (!token) throw Error('请先编译，再按页查找插图。')
          const result = await window.VoicePDF.resolve({doc:preview.doc,target,
            active:()=>live(task) && token === buildToken()})
          if (!result.figure || result.partial) throw Error(result.error || '无法确认该页的图序。')
          target.figure = result.figure
          delete target.ordinal
        }
        const found = await lookup.read({documents,doc,path,signal,target,token})
        if (!found?.source) throw Error(found?.error || '无法确认图号。请先编译，或输入“第 1 张图”按源码顺序查找。')
        const f = found.source
        if (token !== buildToken()) throw Error(stale)
        task.verify = async () => await found.verify() && token === buildToken()
        const detail = [f.caption,f.label,...f.assets].filter(Boolean).join(' · ')
        const rows = [{...f,label:found.printed ? '图 '+found.printed : '插图源码',detail}]
        for (const ref of f.refs) rows.push({...ref,label:'正文引用',detail:lookup.referenceText(ref,found.printed)})
        // On a large paper the first SyncTeX map can cost more than the
        // entire lookup. Only a page-constrained query has to wait for it.
        const pdf = async () => {
          const map = token && await window.sourceMapForBuild(token).catch(()=>null)
          if (!live(task) || !await task.verify()) throw Error(stale)
          const pos = map && lookup.physical(f,map,preview.numPages)
          if (pos) return {page:pos.page,detail:'在 PDF 中查看插图'}
        }
        if (target.page || target.ask === 'page') {
          const row = await pdf()
          if (target.page && row?.page !== target.page) throw Error('无法确认这张图位于指定页。')
          if (row) rows.unshift(row)
          else task.note = '未核对到 PDF 页码'
        } else if (token) task.pdf = pdf
        return rows
      }
      const number = /^#\s*\d+$/.test(query) ? Number(query.slice(1)) : target?.page
      if (number != null) {
        if (number < 1 || !preview.doc || number > preview.numPages) throw Error('请先编译或核对 PDF 页码。')
        const pdf = preview.doc
        task.verify = () => pdf === preview.doc
        return [{page:number,detail:'跳到当前预览的第 '+number+' 页，共 '+preview.numPages+' 页'}]
      }
      if (window.VoiceTargets.paths(doc.files,query) || /^(?:\\(?:label|eqref|ref)\{|(?:eq|fig|tab|sec):|公式|标签)/i.test(query)) {
        const result = await find(query,signal)
        if (result.error) throw Error(result.error)
        task.verify = result.verify
        task.partial = result.incomplete
        return result.hits.map(({path,text,label,start:at,end})=>({path,at,end,text,
          label:label === '打开文件' || /^第 \d+ 行$/.test(label) ? '' : label,
          line:text.slice(0,at).split('\n').length,detail:text.slice(at,end || at+155)}))
      }
      const coordinate = window.VoiceIntent.coordinate(query)
      const result = await window.VoiceEvidence.collect({scope:coordinate ? 'section' : 'paper',
        question:coordinate ? '' : query,coordinate,main:doc.main,files:doc.files,path,get,signal,search:true})
      if (result.error) throw Error(result.error)
      task.verify = () => get.verify(true)
      task.partial = result.partial
      task.more = result.more
      return result.sources.map(s=>({...s,label:s.excerpt.heading || s.excerpt.role,detail:s.excerpt.text}))
    }

    function reset(keepHeight = false) {
      clearTimeout(timer)
      job?.controller.abort()
      job = null
      list.style.height = keepHeight && list.clientHeight ? list.clientHeight+'px' : ''
      list.replaceChildren()
      input.removeAttribute('aria-activedescendant')
      input.setAttribute('aria-expanded','false')
    }
    function highlight(n) {
      active = (n+list.children.length)%list.children.length
      Array.from(list.children).forEach((el,i)=>el.setAttribute('aria-selected',i === active))
      const row = list.children[active]
      input.setAttribute('aria-activedescendant',row.id)
      row.scrollIntoView({block:'nearest'})
    }
    function live(t) {
      return modal.open && job === t && t.doc === project && t.version === revision && project.files === t.files
    }
    function fail(t,error) {
      if (job !== t) return
      reset()
      feedback.textContent = error.message || '无法定位，请重新搜索。'
    }
    async function jump(t,index) {
      if (jumping || job !== t) return
      if (blocked()) { feedback.textContent = '请先处理语音建议或后台任务。'; return }
      const row = t.rows[index]
      jumping = true
      try {
        const current = () => live(t) && !blocked()
        if (!current() || file !== t.path || cm.getOption('readOnly')) throw Error(stale)
        const text = row.page || row.quick ? null : row.text ?? (await documents.open(t.doc,file,t.signal)(row.path)).text
        if ((t.verify && !await t.verify()) || !current()) throw Error(stale)
        if (row.page) {
          clearPDF()
          const result = page(row.page)
          if (result.error) throw Error(result.error)
          modal.close()
          if (row.box) revealPDF(row)
          return
        }
        if (row.quick && row.path === file) {
          window.showPane('sourcePane')
          modal.close()
          cm.focus()
          return
        }
        const saved = {doc:project,path:file,selections:cm.listSelections(),scroll:cm.getScrollInfo(),text:cm.getValue()}
        if (row.path !== file) await load(project,row.path,current)
        if (!current() || file !== row.path || cm.getOption('readOnly') || (!row.quick && cm.getValue() !== text))
          throw Error(stale)
        move()
        origin = saved
        back.hidden = false
        back.title = '返回 '+saved.path+' 第 '+(saved.selections[0].head.line+1)+' 行'
        window.showPane('sourcePane')
        modal.close()
        if (row.quick) cm.focus()
        else reveal(row,text,t.query)
      } catch (err) { fail(t,err) }
      finally { jumping = false }
    }
    back.onclick = async () => {
      const saved = origin
      if (!saved || jumping || cm.getOption('readOnly')) return
      const current = () => saved.doc === project && origin === saved && !blocked()
      if (!current()) return window.navigationHint('请先处理语音建议或后台任务。')
      jumping = true
      try {
        const switched = file !== saved.path
        if (switched) await load(project,saved.path,current)
        if (!current() || file !== saved.path) return
        move()
        if (saved.text === cm.getValue()) cm.setSelections(saved.selections)
        else cm.setCursor(saved.selections[0].head)
        cm.scrollTo(saved.scroll.left,saved.scroll.top)
        cm.focus()
        origin = null
        back.hidden = true
      } catch (err) { window.navigationHint('返回失败，'+err.message) }
      finally { jumping = false }
    }
    cm.on('change',()=>{
      if (origin && origin.doc !== project) { origin = null; back.hidden = true }
      if (modal.open && job?.doc !== project) modal.close()
    })

    async function run(t) {
      if (t.started || !live(t)) return
      t.started = true
      try {
        const rows = await search(t)
        if (!live(t)) throw Error(stale)
        t.rows = rows
        list.style.height = ''
        const report = note => {
          feedback.textContent = (t.partial ? '部分文件未检索。' : '') + (rows.length ?
            (t.more ? '显示前 ' : '') + rows.length+(quick ? ' 个可编辑文件' : ' 个结果') :
            quick ? '没有匹配的可编辑文件。' : '没有匹配，试试原文关键词或文件名。') +
            (note ? ' · '+note : '')
        }
        report(t.pdf ? '正在核对 PDF 页码…' : t.note)
        if (!rows.length) return
        function append(row,i) {
          const el = option(row,t.query,i)
          el.onclick = () => jump(t,i)
          list.append(el)
        }
        rows.forEach(append)
        input.setAttribute('aria-expanded','true')
        highlight(0)
        if (t.enter) return jump(t,0)
        if (t.pdf) {
          // Let a user finish typing a multi-digit figure number before
          // starting a full SyncTeX parse. A new query cancels this timer.
          timer = setTimeout(async () => {
            if (!live(t) || jumping) return
            try {
              const row = await t.pdf()
              if (!live(t) || jumping) return
              // Append without reordering the options under the pointer.
              if (row) {
                rows.push(row)
                append(row,rows.length-1)
              }
              report(row ? '' : '未核对到 PDF 页码')
            } catch (err) { if (live(t) && !jumping) fail(t,err) }
          },120)
        }
      } catch (err) { fail(t,err) }
    }
    function update(immediate = false) {
      const query = input.value.trim()
      reset(!!query)
      $('paperExamples').hidden = quick || !!query
      if (!quick && !query) { feedback.textContent = '输入正文关键词，或试试上面的示例。'; return }
      feedback.textContent = '正在检索…'
      const controller = new AbortController()
      const t = job = {doc:project,path:file,files:project.files,version:revision,query,controller,signal:controller.signal}
      if (immediate || quick) run(t)
      else timer = setTimeout(()=>run(t),query.length === 1 ? 100 : 45)
    }
    input.oninput = e => e.isComposing ? reset(true) : update()
    input.oncompositionend = () => update()
    input.onkeydown = e => {
      if (e.isComposing || e.keyCode === 229) return
      if (e.key === 'Escape') {
        e.preventDefault()
        modal.close()
        return
      }
      if (!job) return
      if (e.key === 'Enter') {
        e.preventDefault()
        if (job.rows?.length) jump(job,active)
        else { job.enter = true; run(job) }
      } else if (list.children.length && ['ArrowDown','ArrowUp'].includes(e.key)) {
        e.preventDefault()
        highlight(active+(e.key === 'ArrowDown' ? 1 : -1))
      }
    }
    $('paperExamples').onclick = e => {
      if (e.target.tagName !== 'BUTTON') return
      input.value = e.target.textContent
      input.focus()
      update(true)
    }
    function open(files = false) {
      if (!project || jumping || document.querySelector('dialog[open]:not(#paperSearch)')) return
      clearPDF()
      quick = files
      $('paperSearchTitle').textContent = quick ? '快速打开' : '搜论文'
      const switcher = $('paperSwitch'), hint = document.createElement('span')
      hint.textContent = '  '+modifier+(quick ? ' Shift F' : ' P')
      switcher.replaceChildren(quick ? '搜论文' : '找文件',hint)
      input.placeholder = quick ? '输入文件名或路径，按回车打开' : paperPrompt
      input.setAttribute('aria-label',quick ? '查找项目文件' : '搜索论文')
      const selected = modal.open ? input.value : quick ? '' : cm.getSelection().trim()
      input.value = selected.length <= 80 && !selected.includes('\n') ? selected : ''
      $('paperLine').textContent = file+':'+(cm.getCursor().line+1)
      if (!modal.open) modal.showModal()
      input.focus()
      input.select()
      update(true)
    }
    $('paperSwitch').onclick = () => open(!quick)
    $('paperSearchOpen').onclick = () => open()
    $('files').title = '快速打开文件（'+modifier+' P）'
    modal.onclose = () => { if (!modal.open) { reset(); input.value = ''; $('paperLine').textContent = '' } }
    document.addEventListener('keydown',e=>{
      if (!project || e.isComposing || !(e.ctrlKey || e.metaKey) || e.altKey ||
          document.querySelector('dialog[open]:not(#paperSearch)')) return
      const key = e.key.toLowerCase()
      if (e.shiftKey ? key !== 'f' : key !== 'p') return
      e.preventDefault()
      e.stopPropagation()
      if (!e.repeat) open(key === 'p')
    },true)
  }
  window.PaperSearch = {setup}
})()
