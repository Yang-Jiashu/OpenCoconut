'use strict'
;(() => {
  // Compute an exact line diff for ordinary edits. Bound the matrix and DOM
  // for two completely different multi-megabyte files.
  function diff(before, after) {
    if (before === after) return []
    if (before.length + after.length > 1024 * 1024) {
      // Avoid allocating millions of line entries for generated sources.
      let first = 0
      while (before[first] === after[first]) first++
      const sample = s => s.slice(Math.max(first - 80, 0), first + 700)
      return [{kind:'…', number:'', text:'文件较大，仅显示首处修改附近的内容'},
        {kind:'-', number:'', text:sample(before)}, {kind:'+', number:'', text:sample(after)}]
    }
    const a = before.split(/\r?\n/), b = after.split(/\r?\n/)
    let start = 0, end = 0
    while (start < a.length && start < b.length && a[start] === b[start]) start++
    while (a.length-end > start && b.length-end > start && a[a.length-end-1] === b[b.length-end-1]) end++
    const n = a.length - end - start, m = b.length - end - start
    const lcs = n * m <= 450000 && n + m <= 5000 ? new Uint16Array((n+1)*(m+1)) : null
    const at = (i,j) => i * (m+1) + j
    if (lcs) for (let i = n-1; i >= 0; i--) {
      for (let j = m-1; j >= 0; j--) lcs[at(i,j)] = a[start+i] === b[start+j]
        ? 1 + lcs[at(i+1,j+1)] : Math.max(lcs[at(i+1,j)], lcs[at(i,j+1)])
    }
    const rows = []
    const push = (kind, number, text) => rows.push({kind, number,
      text:text.length <= 1800 ? text : text.slice(0, 1800) + '…'})
    for (let i = Math.max(start-2,0); i < start; i++) push(' ', i+1, a[i])
    let i = 0, j = 0
    while (i < n || j < m) {
      if (rows.length >= 700) {
        push('…', '', '差异较长，仅显示前 700 行')
        return rows
      }
      if (i < n && j < m && a[start+i] === b[start+j]) {
        push(' ', start+j+1, a[start+i]); i++; j++
      } else if (j === m || (i < n && (!lcs || lcs[at(i+1,j)] >= lcs[at(i,j+1)]))) {
        push('-', start+i+1, a[start+i++])
      } else push('+', start+j+1, b[start+j++])
    }
    for (let k = 0; k < Math.min(end,2); k++) push(' ', start+m+k+1, b[start+m+k])
    return n + m ? rows : [{kind:'…', number:'', text:'仅换行符有变化'}]
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {diff}
    return
  }

  const tools = window.workspaceTools, guest = tools.guest
  const dialog = document.createElement('dialog')
  dialog.id = 'ocHistory'
  dialog.setAttribute('aria-labelledby', 'ocHistoryTitle')
  dialog.innerHTML = `<nav><strong id="ocHistoryTitle"></strong><small id="ocHistoryFile"></small><i></i>
    <label>署名 <input id="ocAuthor" maxlength="40" autocomplete="off"></label>
    <button id="ocClose">关闭</button></nav>
    <div id="ocMessage" role="status" hidden></div><div id="ocBody"></div>`
  document.body.append(dialog)
  const body = $('ocBody'), author = $('ocAuthor')
  if (guest) author.maxLength = 26
  const fallback = (guest ? '访客 ' : '作者 ') + client.slice(0,4)
  try { author.value = sessionStorage.getItem('ocAuthor') || fallback } catch { author.value = fallback }
  tools.author = () => author.value.trim() || fallback
  author.onchange = () => {
    author.value = tools.author()
    try { sessionStorage.setItem('ocAuthor', author.value) } catch {}
    poll()
  }
  const element = (tag, text, cls) => {
    const node = document.createElement(tag)
    node.textContent = text
    if (cls) node.className = cls
    return node
  }
  const warning = element('div', '', 'oc-conflict')
  warning.hidden = true
  $('editor').before(warning)
  const people = element('button', '', 'oc-people')
  people.hidden = true
  people.onclick = () => tools.review()
  $('position').after(people)

  let state, view, polling = false, remote, operation = false
  const when = ms => new Date(ms).toLocaleString('zh-CN', {hour12:false})
  const separator = () => old.includes('\r\n') ? '\r\n' : '\n'
  const text = () => cm.getValue(separator())
  const matches = t => t && project && project === t.project && file === t.file && loadId === t.loadId
  function message(value) {
    $('ocMessage').hidden = !value
    $('ocMessage').textContent = value
  }
  function frame(title, mode) {
    const current = view = {project, file, loadId, mode}
    $('ocHistoryTitle').textContent = title
    $('ocHistoryFile').textContent = file
    body.replaceChildren()
    message('')
    $('selection').hidden = true
    if (!dialog.open) dialog.showModal()
    return current
  }
  const visible = ticket => dialog.open && view === ticket && matches(ticket)
  $('ocClose').onclick = () => dialog.close()
  dialog.onclose = () => {
    view = null
    body.replaceChildren()
    poll()
  }

  function button(label, fn, cls) {
    const b = element('button', label, cls)
    b.type = 'button'
    b.onclick = async () => {
      if (operation || !matches(view)) return
      operation = true
      b.disabled = true
      message('')
      try { await fn() } catch (e) { message(e.message) }
      finally { b.disabled = false; operation = false }
    }
    return b
  }

  function replaceSource(value, label) {
    const cursor = cm.getCursor(), scroll = cm.getScrollInfo()
    old = value
    dirty = false
    remote = null
    warning.hidden = true
    noteChange()
    cm.setValue(value)
    cm.clearHistory()
    cm.setCursor(cursor)
    cm.scrollTo(scroll.left, scroll.top)
    $('saved').textContent = label
    if ($('auto').checked) build({automatic:true})
    else status(label)
  }

  function conflict(update) {
    remote = update
    const action = element('button', '对比并合并')
    action.onclick = merge
    warning.replaceChildren(element('span', (update.author || '其他作者') + ' 更新了此文件，本地草稿已保留。'), action)
    warning.hidden = false
  }

  function merge() {
    const incoming = remote
    if (!incoming) return
    const ticket = frame('合并冲突', 'merge')
    const draft = text()
    body.innerHTML = `<p>其他作者已保存新内容。请核对两份文本，在右栏完成合并。</p>
      <div class="oc-columns"><label>磁盘最新内容<textarea id="ocDisk" readonly></textarea></label>
      <label>合并结果（当前为本地草稿）<textarea id="ocMerged"></textarea></label></div>`
    $('ocDisk').value = incoming.text
    $('ocMerged').value = draft
    function latest() {
      if (!visible(ticket) || text() !== draft || saving) throw Error('草稿有变化，请重新打开对比。')
    }
    const row = element('div', '', 'oc-row')
    row.append(button('复制本地草稿', async () => {
      latest()
      try {
        await navigator.clipboard.writeText(draft)
        if (visible(ticket)) message('本地草稿已复制。请粘贴到安全位置，再继续处理。')
      } catch {
        if (!visible(ticket)) return
        const original = element('textarea')
        original.value = draft
        original.readOnly = true
        body.append(original)
        original.focus()
        original.select()
        message('无法自动复制，请手动复制下方选中的本地草稿。')
      }
    }), button('填入磁盘版本', () => {
      latest()
      $('ocMerged').value = incoming.text
      message('磁盘内容已填入合并结果。请确认已另存本地草稿，再点保存。')
    }), button('保存合并结果', async () => {
      latest()
      const value = $('ocMerged').value.replace(/\n/g, separator())
      try {
        await api('save', {old:incoming.text, text:value})
      } catch (error) {
        const fresh = await api('watch')
        latest()
        if (fresh.text === incoming.text) throw error
        incoming.text = fresh.text
        $('ocDisk').value = fresh.text
        throw Error('其他作者刚刚又保存了修改。已更新左栏，右栏合并稿仍保留，请重新核对。')
      }
      latest()
      replaceSource(value, '已合并')
      dialog.close()
    }, 'primary'))
    body.append(row)
  }

  async function poll() {
    if (!project || !file || saving || polling || document.hidden || cm.getOption('readOnly')) return
    if (!matches(state)) state = {project, file, loadId}
    const s = state, base = old, version = revision
    polling = true
    try {
      const result = await api('watch', {peer:client, stamp:s.stamp, signal:s.signal})
      if (!matches(s) || saving || old !== base || version !== revision || cm.getOption('readOnly')) return
      const changed = s.signal !== result.signal
      s.signal = result.signal
      s.open = result.open ?? s.open ?? 0
      const names = result.peers || []
      people.hidden = !names.length && !s.open
      people.title = names.join('、')
      people.textContent = [names.length ? names[0] + (names.length > 1 ? ' 等' + names.length + ' 人' : '') + ' 在线' : '',
        s.open ? s.open + ' 条待处理' : ''].filter(Boolean).join(' · ')
      if (view?.mode === 'review' && changed && !operation && visible(view)) await reviewList(view)
      if (!matches(s) || saving || old !== base || version !== revision || dialog.open || cm.getOption('readOnly')) return
      s.stamp = result.stamp
      if (typeof result.text !== 'string') return
      if (result.text === old) {
        warning.hidden = true
        remote = null
      } else if (dirty && text() !== result.text) conflict(result)
      else replaceSource(result.text, '已同步 · ' + (result.author || '外部修改'))
    } catch { /* Retry on focus or next tick. File writes always verify the disk version. */ }
    finally { polling = false }
  }

  cm.on('change', (_, change) => {
    if (change.origin !== 'setValue') return
    if (!matches(state)) {
      warning.hidden = people.hidden = true
      remote = null
      state = null
    }
    if (view && !matches(view)) dialog.close()
    setTimeout(poll, 0)
  })
  setInterval(poll, 2000)
  window.addEventListener('focus', poll)
  document.addEventListener('visibilitychange', poll)

  async function open(mode) {
    if (!project || !file || cm.getOption('readOnly')) return
    if (remote && dirty) return merge()
    const ticket = frame(mode === 'review' ? '批注与修订' : '历史版本', mode)
    try {
      await save()
      if (!visible(ticket) || dirty) return
      if (mode === 'review') await review(ticket)
      else await versions(ticket)
    } catch (error) {
      if (!visible(ticket)) return
      if (dirty) {
        try {
          const disk = await api('watch')
          if (visible(ticket) && disk.text !== old) { conflict(disk); return merge() }
        } catch {}
      }
      message(error.message)
    }
  }

  async function versions(ticket) {
    const rows = await api('history')
    if (!visible(ticket)) return
    body.innerHTML = `<div class="oc-row"><input id="ocName" placeholder="为当前文件保存命名版本" maxlength="80" aria-label="版本名称"></div>
      <div class="oc-revisions"><div id="ocVersions"></div><div class="oc-detail">
      <div class="oc-row"><label>对比 <select id="ocCompare"></select></label></div>
      <div id="ocDiff"></div></div></div><small>仅记录当前文件。绿色为新增，红色为删除。空间有限，较早的自动版本会轮换。</small>`
    const name = $('ocName')
    name.parentElement.append(button('保存版本', async () => {
      if (!name.value.trim()) throw Error('请填写一个版本名称。')
      await api('checkpoint', {old, title:name.value.trim()})
      if (visible(ticket)) await versions(ticket)
    }, 'primary'))
    const list = $('ocVersions'), output = $('ocDiff'), compare = $('ocCompare')
    if (!rows.length) {
      list.textContent = '暂无历史版本'
      output.textContent = '首次保存修改后会自动保留原版。'
      compare.parentElement.hidden = true
      return
    }
    let chosen, turn = 0, previous
    const restore = button('回滚到此版本', async () => {
      const result = await api('restore', {old, key:chosen.key})
      if (!visible(ticket)) return
      replaceSource(result, '已回滚')
      dialog.close()
    }, 'primary')
    compare.parentElement.parentElement.append(restore)
    compare.add(new Option('当前文件',''))
    rows.forEach(v => compare.add(new Option(v.title + ' · ' + when(v.at), v.key)))
    async function render(item, entry) {
      chosen = item
      const id = ++turn
      previous?.removeAttribute('aria-current')
      previous = entry
      entry.setAttribute('aria-current', 'true')
      restore.disabled = true
      output.textContent = '读取版本…'
      const get = key => key ? api('version', {key}) : Promise.resolve(old)
      const [a,b] = await Promise.all([get(item.key), get(compare.value)])
      if (id !== turn || !visible(ticket)) return
      const lines = diff(a,b)
      output.replaceChildren(...lines.map(r => element('div', r.kind + ' ' + r.number + '   ' + r.text,
        r.kind === '+' ? 'oc-insert' : r.kind === '-' ? 'oc-delete' : '')))
      if (!lines.length) output.textContent = '内容一致'
      restore.disabled = a === old
    }
    compare.onchange = () => render(chosen, previous).catch(e => message(e.message))
    const buttons = rows.map(item => {
      const entry = button('', () => render(item, entry))
      entry.append(element('b', item.title), element('small', when(item.at) + ' · ' + item.author))
      list.append(entry)
      return entry
    })
    const i = rows.length > 1 ? 1 : 0
    await render(rows[i], buttons[i])
  }

  async function review(ticket) {
    const from = {...cm.getCursor('from')}, to = {...cm.getCursor('to')}
    if (!cm.somethingSelected()) { from.ch = 0; to.ch = cm.getLine(from.line).length }
    const quote = cm.getRange(from, to, separator())
    const start = cm.getRange({line:0,ch:0}, from, separator()).length
    body.innerHTML = `<div class="oc-notes">
      <div><div class="oc-row"><b id="ocRange"></b><select id="ocKind" aria-label="类型"><option value="comment">添加批注</option><option value="suggest">提出修订</option></select></div>
      <blockquote id="ocQuote"></blockquote><textarea id="ocNote" maxlength="8000" aria-label="批注或替换内容" placeholder="留下批注"></textarea>
      <div class="oc-row" id="ocSend"><small>修订经接受后写入正文。</small></div></div>
      <div><div class="oc-row"><b id="ocCount">待处理</b><label><input id="ocResolved" type="checkbox">显示已处理</label></div><div id="ocList"></div></div></div>`
    $('ocRange').textContent = '第 ' + (from.line+1) + ' 行' + (cm.somethingSelected() ? ' · 选区' : ' · 当前行')
    $('ocQuote').textContent = quote.slice(0, 8000) || '空行'
    const kind = $('ocKind'), input = $('ocNote')
    let comment = '', suggestion = quote
    kind.onchange = () => {
      if (kind.value === 'suggest') { comment = input.value; input.value = suggestion }
      else { suggestion = input.value; input.value = comment }
      input.placeholder = kind.value === 'suggest' ? '输入替换内容，清空表示建议删除' : '留下批注'
    }
    $('ocResolved').onchange = () => reviewList(ticket).catch(e => message(e.message))
    $('ocSend').append(button('提交', async () => {
      if (quote.length > 8000) throw Error('选段过长，请选择不超过 8,000 个字符的正文。')
      const body = input.value.replace(/\n/g, separator())
      if (kind.value === 'suggest' && (!quote || quote === body)) throw Error('请选择正文并修改替换内容。')
      await api(kind.value, {old, start, quote, body})
      if (!visible(ticket)) return
      kind.value = 'comment'
      comment = input.value = ''
      suggestion = quote
      input.placeholder = '留下批注'
      $('ocResolved').checked = false
      await reviewList(ticket)
    }, 'primary'))
    await reviewList(ticket)
  }

  async function reviewList(ticket) {
    const list = $('ocList')
    if (!list) return
    const id = ticket.turn = (ticket.turn || 0) + 1
    const rows = await api('reviews')
    if (!visible(ticket) || ticket.turn !== id) return
    const pending = rows.filter(r => r.status === 'open')
    $('ocCount').textContent = '待处理 ' + pending.length
    const items = $('ocResolved').checked ? rows : pending
    list.replaceChildren()
    if (!items.length) list.textContent = '暂无记录'
    for (const item of items) {
      const box = element('article', '', 'oc-entry')
      const suggestion = item.kind === 'suggest'
      box.append(element('b', item.author + (suggestion ? ' · 修订' : ' · 批注')),
        element('small', '第 ' + item.line + ' 行 · ' + when(item.at)),
        element('blockquote', item.quote || '空行', suggestion ? 'oc-delete' : ''),
        element('div', item.body || '建议删除', suggestion ? 'oc-insert' : ''))
      const actions = element('div', '', 'oc-row')
      if (item.quote) actions.append(button('定位原文', () => {
        const source = old.replace(/\r\n?/g, '\n'), quote = item.quote.replace(/\r\n?/g, '\n')
        const start = source.indexOf(quote)
        if (start < 0 || start !== source.lastIndexOf(quote)) throw Error('选段已修改或位置不唯一，请按行号核对。')
        dialog.close()
        window.showPane?.('sourcePane')
        cm.setSelection(cm.posFromIndex(start), cm.posFromIndex(start + quote.length))
        cm.scrollIntoView(cm.getCursor('from'), 70)
        cm.focus()
      }))
      if (item.status !== 'open') {
        actions.append(element('small', item.by + ' 已' +
          ({resolved:'解决', accepted:'接受', rejected:'拒绝'}[item.status] || '处理') + ' · ' + when(item.closed)))
      } else if (!guest) {
        for (const [op, label] of suggestion ? [['accept','接受'], ['reject','拒绝']] : [['resolve','标为已解决']]) {
          actions.append(button(label, async () => {
            const result = await api(op, {old, key:item.key})
            if (!visible(ticket)) return
            if (op === 'accept') {
              replaceSource(result, '已接受修订')
              dialog.close()
            } else await reviewList(ticket)
          }, op === 'accept' ? 'primary' : ''))
        }
      }
      box.append(actions)
      list.append(box)
    }
  }

  tools.review = () => open('review')
  if (!guest) tools.history = () => open('history')
})()
