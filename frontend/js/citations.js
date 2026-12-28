'use strict'

;(() => {
  const maxFiles = 24, maxEntries = 5000, maxChars = 4 * 1024 * 1024, shown = 60
  const fold = value => value.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()

  // Read just the fields used for search. Only top-level commas separate
  // fields: quoted titles, nested braces and "Last, First" are common.
  function parse(src, file, limit = maxEntries) {
    const entries = [], start = /%[^\n]*|@([a-z]+)\s*([({])/gi
    let match
    while (entries.length < limit && (match = start.exec(src))) {
      if (!match[1]) continue
      const end = match[2] === '{' ? '}' : ')'
      const item = {file, title:'', author:'', year:''}
      let field = start.lastIndex, depth = 0, quote = false
      for (let i = field; i < src.length; i++) {
        const c = src[i]
        if (c === '\\') { i++; continue }
        if (c === '{') { depth++; continue }
        if (depth) { if (c === '}') depth--; continue }
        if (c === '"') { quote = !quote; continue }
        if (quote) continue
        if (c === '%') {
          const newline = src.indexOf('\n', i)
          if (newline < 0) return entries
          if (i - field <= 4096 && !src.slice(field,i).trim()) field = newline + 1
          i = newline
          continue
        }
        if (c !== ',' && c !== end) continue
        const part = src.slice(field, Math.min(i, field + 4096)).trim()
        if (item.key == null) item.key = part
        else {
          const value = /^(title|author|year)\s*=\s*([\s\S]*)$/i.exec(part)
          if (value) item[value[1].toLowerCase()] = value[2]
            .replace(/["}]\s*#\s*["{]/g, '').replace(/^"|"$/g, '')
            .replace(/\\(?:emph|textit|textbf|textsc)\s*\{/g, '{')
            .replace(/\\([%&_#])/g, '$1').replace(/[{}]/g, '').replace(/[\s~]+/g, ' ').trim().slice(0, 512)
        }
        field = i + 1
        if (c !== end) continue
        if (!/^(comment|preamble|string)$/i.test(match[1]) && /^[\p{L}\p{N}:./+_@-]{1,256}$/u.test(item.key)) {
          item.search = fold([item.key, item.title, item.author, item.year].join(' '))
          entries.push(item)
        }
        start.lastIndex = field
        break
      }
      if (start.lastIndex === match.index + match[0].length) break
    }
    return entries
  }

  function search(entries, query) {
    const terms = fold(query).trim().split(/\s+/)
    return entries.filter(entry => terms.every(term => entry.search.includes(term)))
  }

  function insertion(line, ch, key) {
    const before = line.slice(Math.max(0, ch - 512), ch)
    const cite = /\\(?:cite[a-z]*|[a-z]*cite)\*?(?:\[[^\]]*\]){0,2}\{([^{}]*)$/i.exec(before)
    if (!cite) return '\\cite{' + key + '}'
    const left = cite[1].trim(), right = line.slice(ch, ch + 512).trim()
    return (left && !left.endsWith(',') ? ',' : '') + key +
      (right && !/^[,}]/.test(right) ? ',' : '')
  }

  // One short-lived project index per source type. Coalesce successive
  // keystrokes while a read is in flight, without retaining raw file text.
  function cache(loader) {
    let active
    function clear() {
      active?.controller.abort()
      active = null
    }
    function load(owner) {
      if (active && active.owner === owner && active.files === owner.files &&
          Date.now() - active.started < 30000) return active.promise
      clear()
      const controller = new AbortController()
      const promise = loader(owner, controller.signal)
      active = {owner, files:owner.files, started:Date.now(), controller, promise}
      return promise
    }
    return {load, clear}
  }

  function completion(line, ch) {
    // Match only the nearby command, even in a long wrapped paragraph.
    const start = Math.max(0, ch - 2048)
    if (start && line.lastIndexOf('%', start - 1) >= 0) return
    const before = line.slice(start, ch).replace(/\\verb\*?([^\sA-Za-z]).*?\1|\\\\|\\%/g, s => ' '.repeat(s.length))
    if (before.includes('%')) return
    const match = /\\((?:[a-z]*cite[a-z]*)|(?:auto|page|eq|name|v|c|cp|V)?ref)\*?\s*(?:\[[^\]]*\]\s*){0,2}\{([^{}\\]*)$/i.exec(before)
    if (!match) return
    const query = match[2].split(',').at(-1).trimStart()
    if (query.length > 128 || /[^\p{L}\p{N}:./+_@ -]/u.test(query)) return
    const suffix = /^[\p{L}\p{N}:./+_@-]*(?=\s*[,}])/u.exec(line.slice(ch, ch + 512))?.[0] || ''
    const end = ch + suffix.length
    return {kind:/cite/i.test(match[1]) ? 'cite' : 'ref', query,
      from:ch - query.length, to:end, close:end === line.length}
  }

  async function collect(files, current, local, read, signal) {
    const paths = (files || []).filter(path => path !== current && /\.bib$/i.test(path))
    if (/\.bib$/i.test(current)) paths.unshift(current)
    const entries = []
    let remaining = maxChars, skipped = 0, limited = paths.length > maxFiles
    for (const path of paths.slice(0, maxFiles)) {
      if (signal.aborted) return
      if (!remaining || entries.length >= maxEntries) { limited = true; break }
      let src
      try { src = path === current ? local() : await read(path) }
      catch {
        if (signal.aborted) return
        skipped++
        continue
      }
      if (signal.aborted) return
      if (src.length > remaining) limited = true
      const text = src.slice(0, remaining)
      remaining -= text.length
      entries.push(...parse(text, path, maxEntries - entries.length))
    }
    return {entries, files:paths.length, skipped, limited:limited || entries.length >= maxEntries}
  }

  if (typeof module !== 'undefined') {
    module.exports = {parse, search, insertion, collect, cache, completion}
    return
  }

  const index = cache((owner, signal) => collect(owner.files, '', null,
    path => api('read', {id:owner.id, file:path}, null, signal), signal))
  window.citationIndex = {cache, completion, search, load:index.load}

  const dialog = document.createElement('dialog')
  dialog.id = 'citationDialog'
  dialog.setAttribute('aria-labelledby', 'citationHeading')
  dialog.innerHTML = '<nav><strong id="citationHeading">项目文献</strong><i></i><button id="citationClose">关闭</button></nav>' +
    '<input id="citationQuery" type="search" autocomplete="off" maxlength="128" autofocus role="combobox" ' +
    'aria-controls="citationList" aria-expanded="true" aria-label="搜索项目文献" placeholder="搜索作者、题名、年份或引用键">' +
    '<div id="citationInfo" role="status"></div><div id="citationList" role="listbox" aria-label="匹配文献"></div>' +
    '<div class="row"><small id="citationHint"></small><i></i><button class="primary" id="citationInsert">插入引用</button></div>'
  document.body.appendChild(dialog)
  const query = $('citationQuery'), list = $('citationList'), info = $('citationInfo'), insert = $('citationInsert')
  let session, results = [], active = -1

  function select(index) {
    list.children[active]?.setAttribute('aria-selected', 'false')
    active = index
    const row = list.children[index]
    insert.disabled = !row || !session?.editable
    if (!row) return query.removeAttribute('aria-activedescendant')
    row.setAttribute('aria-selected', 'true')
    query.setAttribute('aria-activedescendant', row.id)
    row.scrollIntoView({block:'nearest'})
  }

  function update() {
    if (!session?.data) return
    const {entries, files, skipped, limited} = session.data
    const matches = search(entries, query.value)
    results = matches.slice(0, shown)
    info.textContent = (!files ? '项目里还没有 .bib 文件，请在左栏上传。' :
      !entries.length ? '未找到可用的 BibTeX 条目' :
      !matches.length ? '未找到匹配文献' : matches.length + ' 条匹配' +
      (matches.length > shown ? '，仅显示前 ' + shown + ' 条，请缩小搜索范围' : '')) +
      (skipped ? ' · ' + skipped + ' 个文件未能读取' : '') + (limited ? ' · 已达到检索上限' : '')
    list.replaceChildren(...results.map((item, index) => {
      const row = document.createElement('div')
      row.id = 'citation-' + index
      row.dataset.index = index
      row.setAttribute('role', 'option')
      const title = document.createElement('b'), author = document.createElement('span'), meta = document.createElement('small')
      title.textContent = item.title || item.key
      author.textContent = [item.author, item.year].filter(Boolean).join(' · ')
      meta.textContent = item.key + ' · ' + item.file
      row.append(title, author, meta)
      return row
    }))
    select(results.length ? 0 : -1)
    list.scrollTop = 0
  }

  function choose() {
    const s = session, item = results[active]
    if (!s?.editable || !item || !dialog.open) return
    if (s.owner !== project || s.path !== file || s.version !== revision || cm.getOption('readOnly')) return dialog.close()
    const {line, ch} = s.pos
    const value = insertion(cm.getLine(line), ch, item.key)
    dialog.close()
    cm.replaceRange(value, s.pos, s.pos, 'citation')
    cm.setCursor({line, ch:ch + value.length})
    cm.focus()
  }

  $('citations').onclick = async () => {
    if (!project || !file || dialog.open || cm.getOption('readOnly')) return
    session?.controller.abort()
    const s = session = {owner:project, path:file, pos:cm.getCursor('to'), version:revision,
      editable:/\.tex$/i.test(file), controller:new AbortController()}
    const {signal} = s.controller
    info.textContent = '正在读取项目文献…'
    $('citationHint').textContent = s.editable ? '↑ ↓ 选择，按 Enter 插入' : '当前仅供查阅，请在 .tex 文件中插入引用。'
    query.value = ''
    results = []
    list.replaceChildren()
    select(-1)
    dialog.showModal()
    query.focus()
    const data = /\.bib$/i.test(s.path)
      ? await collect(s.owner.files, s.path, () => cm.getValue(),
        path => api('read', {id:s.owner.id, file:path}, null, signal), signal)
      : await index.load(s.owner)
    if (!data || session !== s || signal.aborted || !dialog.open) return
    if (s.owner !== project || s.path !== file || s.version !== revision) return dialog.close()
    s.data = data
    update()
  }
  query.oninput = update
  query.onkeydown = event => {
    if (event.isComposing || !results.length) return
    if (event.key === 'Enter') choose()
    else if (event.key === 'ArrowDown') select((active + 1) % results.length)
    else if (event.key === 'ArrowUp') select((active + results.length - 1) % results.length)
    else return
    event.preventDefault()
  }
  list.onclick = event => {
    const row = event.target.closest('[role=option]')
    if (row) { select(Number(row.dataset.index)); choose() }
  }
  insert.onclick = choose
  $('citationClose').onclick = () => dialog.close()
  dialog.onclose = () => {
    if (dialog.open) return
    session?.controller.abort()
    session = null
    results = []
    list.replaceChildren()
  }
  cm.on('change', (_, change) => {
    if (dialog.open) dialog.close()
    if (change.origin === 'setValue' || /\.bib$/i.test(file)) index.clear()
  })
})()
