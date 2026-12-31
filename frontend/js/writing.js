'use strict'

;(() => {
  const maxChars = 4 * 1024 * 1024, maxLabels = 4096, maxFiles = 48
  const literal = /^(verbatim|Verbatim|lstlisting|minted|comment|filecontents)\*?$/
  const noText = /^(equation|align|alignat|flalign|gather|multline|eqnarray|math|displaymath|thebibliography|tikzpicture|picture)\*?$/
  const metadata = /^(?:[a-z]*cite[a-z]*|(?:page|name|auto|eq|c|v)?ref|label|url|href|includegraphics|bibliography(?:style)?|addbibresource|documentclass|usepackage|input|include|subfile|bibitem|index|vspace|hspace|begin|end)$/i
  const definition = /^(?:[egx]?def|(?:re)?new(?:command|environment)|providecommand|DeclareMathOperator)$/
  const cjk = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/gu

  // Keep only structural state. TeX macros are never executed or expanded.
  function scanner(state = {}) {
    // Entries are immutable. Copy the arrays because reading the suffix will
    // pop open environments and finish() adds diagnostics for unclosed ones.
    const braces = state.braces?.slice() || [], envs = state.envs?.slice() || []
    const issues = state.issues?.slice() || [], labels = state.labels?.slice() || []
    const inputs = state.inputs?.slice() || [], blocks = state.blocks?.slice() || []
    let {chars = 0, words = 0, glyphs = 0, math, verb, mute = 0, define} = state
    let done, limited = false
    function checkpoint() {
      return {chars,words,glyphs,math,verb,mute,define,braces:braces.slice(),envs:envs.slice(),
        issues:issues.slice(),labels:labels.slice(),inputs:inputs.slice(),blocks:blocks.slice()}
    }
    function issue(at, message) {
      if (issues.length < 50) issues.push({...at, message})
    }
    function read(src, line) {
      if (done || limited) return false
      chars += src.length + 1
      if (chars > maxChars || src.length > 65536) { limited = true; return false }
      const tokens = /\\(begin|end)\s*\{([\w@*-]+)\}|\\(?:verb\*?|lstinline(?:\[[^\]]*\])?)([^\sa-zA-Z])|\\([A-Za-z@]+)\*?|\\.|[{}%]|\$\$?|[^\\{}%$]+/g
      let m
      while (tokens.lastIndex < src.length) {
        if (verb) {
          const close = '\\end{' + verb.name + '}'
          const pos = src.indexOf(close, tokens.lastIndex)
          if (pos < 0) return true
          tokens.lastIndex = pos + close.length
          if (blocks.length < maxLabels) blocks.push([verb.line, line])
          verb = null
          continue
        }
        m = tokens.exec(src)
        if (!m || m[0] === '%') break
        const [part, action, name, delimiter, cmd] = m
        const at = {line, ch:m.index}
        if (delimiter) {
          const end = src.indexOf(delimiter, tokens.lastIndex)
          if (end < 0) break
          tokens.lastIndex = end + 1
        } else if (part === '{') {
          if (braces.length > 1024) { limited = true; return false }
          braces.push(at)
        } else if (part === '}') {
          if (!braces.pop()) issue(at, '多余的右花括号 }')
        } else if (define != null) {
          continue
        } else if (action) {
          if (action === 'begin') {
            if (literal.test(name)) { verb = {...at,name}; continue }
            if (envs.length > 512) { limited = true; return false }
            envs.push({...at,name})
            if (noText.test(name)) mute++
            if (name === 'document') {
              words = glyphs = 0
              inputs.length = 0
            }
          } else {
            const open = envs.pop()
            if (open && noText.test(open.name)) mute--
            if (!open) issue(at, '找不到对应的 \\begin{' + name + '}')
            else if (open.name !== name) {
              issue(at, '第 ' + (open.line + 1) + ' 行开始了 ' + open.name + ' 环境，结束标记为 ' + name)
              if (envs.at(-1)?.name === name) {
                envs.pop()
                if (noText.test(name)) mute--
              }
            }
            if (name === 'document') { done = true; break }
          }
        } else if (cmd) {
          if (definition.test(cmd)) { define = braces.length; continue }
          if (!metadata.test(cmd)) continue
          // Simple literal keys/paths only. Computed inputs stay unresolved.
          const following = src.slice(tokens.lastIndex, tokens.lastIndex + 1024)
          const arg = /^\s*(?:\[[^\]]*\]\s*){0,2}(?:\{([^{}]*)\}|([^\s{}%]+))/.exec(following)
          if (!arg || (arg[2] && cmd !== 'input')) continue
          tokens.lastIndex += arg[0].length
          const text = (arg[1] ?? arg[2]).trim()
          if (cmd === 'label' && labels.length < maxLabels && /^[\p{L}\p{N}:./+_@-]{1,256}$/u.test(text)) {
            labels.push({key:text, line})
          }
          if (/^(input|include|subfile)$/.test(cmd) && inputs.length < 512) inputs.push(text)
        } else if (part[0] === '$' || /^\\[()[\]]$/.test(part)) {
          if (mute) continue
          if (math && math.close === part) math = null
          else if (math && math.close === '$' && part === '$$') math = {...at, close:'$'}
          else if (!math && (part === '\\)' || part === '\\]')) issue(at, '缺少与 ' + part + ' 配对的公式开始标记')
          else if (!math) math = {...at, close:part === '\\[' ? '\\]' : part === '\\(' ? '\\)' : part}
        } else if (!mute && !math && part[0] !== '\\') {
          const rest = part.replace(cjk, () => { glyphs++; return ' ' })
          words += rest.match(/[\p{L}\p{N}]+(?:[-’'.][\p{L}\p{N}]+)*/gu)?.length || 0
        }
      }
      if (define != null && braces.length <= define) define = null
      return !done
    }
    function finish() {
      if (!limited) {
        if (verb) { issue(verb, '逐字环境 ' + verb.name + ' 未结束'); blocks.push([verb.line, Infinity]) }
        if (math) issue(math, '公式缺少结束标记 ' + math.close)
        for (const open of braces) issue(open, '左花括号 { 未闭合')
        for (const open of envs) issue(open, '缺少 \\end{' + open.name + '}')
      }
      issues.sort((a,b) => a.line - b.line || a.ch - b.ch)
      return {words, glyphs, total:words + glyphs, labels, inputs, issues, blocks, limited}
    }
    return {read, finish, checkpoint}
  }

  // Checkpoints describe the prefix *before* a line. After an insertion or
  // deletion only earlier checkpoints are safe. Never retain source lines.
  function scanCache() {
    const saved = new Map()
    return {
      invalidate(line = 0) {
        for (const n of saved.keys()) if (n > line) saved.delete(n)
      },
      keep(line,state) {
        saved.set(line,state)
        if (saved.size > 32) saved.delete(saved.keys().next().value)
      },
      resume() {
        const line = Math.max(0,...saved.keys())
        return {line,state:saved.get(line)}
      }
    }
  }

  // Slice long scans to keep cursor movement and rendering responsive.
  async function analyze(getLine, count, signal, cache) {
    const prefix = cache?.resume(), scan = scanner(prefix?.state)
    const step = Math.max(128,Math.ceil(count/24))
    let started = performance.now()
    for (let n = prefix?.line || 0; n < count; n++) {
      if (signal.aborted) return
      const line = getLine(n)
      if (line == null || !scan.read(line, n)) break
      if (cache && (n+1)%step === 0 && !signal.aborted) cache.keep(n+1,scan.checkpoint())
      if ((n % 128 === 127 || line.length > 4096) && performance.now() - started > 5) {
        await new Promise(resolve => setTimeout(resolve, 0))
        started = performance.now()
      }
    }
    if (!signal.aborted) return scan.finish()
  }

  function resolve(files, source, value) {
    const name = value.replace(/^(?:\.\/)+/, '')
    if (!name || name.includes('\\') || name.startsWith('/')) return
    const base = source.slice(0, source.lastIndexOf('/') + 1)
    for (const raw of [name, base + name]) {
      const parts = []
      let outside = false
      for (const segment of raw.split('/')) {
        if (segment === '..' && !parts.length) { outside = true; break }
        else if (segment === '..') parts.pop()
        else if (segment && segment !== '.') parts.push(segment)
      }
      if (outside) continue
      const candidate = parts.join('/')
      if (files.has(candidate)) return candidate
      if (files.has(candidate + '.tex')) return candidate + '.tex'
    }
  }

  function summary(main, files, analyses) {
    const queue = new Set([main]), rows = []
    let words = 0, glyphs = 0, incomplete = false
    for (const path of queue) {
      const data = analyses.get(path)
      if (!data) { incomplete = true; continue }
      rows.push({path, total:data.total})
      words += data.words
      glyphs += data.glyphs
      incomplete ||= data.limited
      for (const value of data.inputs) {
        const child = resolve(files, path, value)
        if (child) queue.add(child)
        else incomplete = true
      }
    }
    return {rows, words, glyphs, total:words + glyphs, incomplete}
  }

  // Read the main document and reachable inputs first. Never send a path
  // found in the TeX to the server unless it is in the project listing.
  async function otherFiles(owner, current, local, read, signal, {batch,reachableOnly = false} = {}) {
    const files = new Set(owner.files.filter(path => /\.tex$/i.test(path)))
    const queue = new Set([owner.main]), analyses = new Map()
    if (!reachableOnly) queue.add(current)
    let count = 0, remaining = maxChars, labels = 0
    async function visit(path, entry) {
      if (!files.has(path) || signal.aborted) return
      let data = local
      if (path !== current) {
        if (++count > maxFiles || remaining <= 0) return
        let text
        try { text = typeof entry?.text === 'string' ? entry.text : await read(path) } catch { return }
        if (signal.aborted) return
        remaining -= text.length
        if (remaining < 0) return
        // Avoid allocating an array of millions of strings for blank lines.
        let offset = 0
        data = await analyze(() => {
          if (offset > text.length) return undefined
          const end = text.indexOf('\n', offset)
          const line = text.slice(offset, end < 0 ? text.length : end)
          offset = end < 0 ? text.length + 1 : end + 1
          return line
        }, Infinity, signal)
      }
      if (!data) return
      for (const input of data.inputs) {
        const next = resolve(files, path, input)
        if (next) queue.add(next)
      }
      if (path !== current) {
        data.labels = data.labels.slice(0, maxLabels - labels)
        labels += data.labels.length
        analyses.set(path, {words:data.words, glyphs:data.glyphs, total:data.total,
          labels:data.labels, inputs:data.inputs, limited:data.limited})
      }
    }
    // Process a breadth-first group at a time, preserving source order.
    // Missing or oversized batch entries still use the normal read path.
    async function group(paths) {
      const cold = paths.filter(p=>p !== current && files.has(p)).slice(0,maxFiles-count)
      let entries
      if (batch && cold.length > 1) {
        try { ({entries} = await batch(cold)) } catch { /* older local server */ }
      }
      // A batch may contain many short files. Their individual scans can
      // all finish under 5 ms without yielding to keyboard or close events.
      let started = performance.now()
      for (const path of paths) {
        if (performance.now() - started > 5) {
          await new Promise(resolve => setTimeout(resolve, 0))
          started = performance.now()
        }
        if (signal.aborted || count >= maxFiles || remaining <= 0) return
        await visit(path,entries?.[path])
      }
    }
    let start = 0
    const order = []
    for (const path of queue) {
      if (signal.aborted) return
      if (count >= maxFiles || remaining <= 0) break
      order.push(path)
      if (order.length === queue.size || order.length-start === 32) {
        await group(order.slice(start))
        start = order.length
      }
    }
    // Completion can also suggest labels in independent TeX files. The
    // word-count dialog does not need to open those files.
    if (!reachableOnly) {
      const extras = [...files].filter(path => !queue.has(path)).slice(0,maxFiles-count)
      for (let i=0;i<extras.length && !signal.aborted && remaining>0;i+=32)
        await group(extras.slice(i,i+32))
    }
    if (!signal.aborted) return {files, analyses}
  }

  if (typeof module !== 'undefined') {
    module.exports = {scanner, analyze, scanCache, resolve, summary, otherFiles}
    return
  }

  const bib = window.citationIndex
  const texFile = () => project && /\.tex$/i.test(file)
  const footer = document.querySelector('#sourcePane footer')
  const count = document.createElement('button'), warning = document.createElement('button')
  count.id = 'writingCount'
  count.title = '当前文件字词数估算，点击查看论文统计'
  warning.id = 'writingIssues'
  count.hidden = warning.hidden = true
  footer.querySelector('i').after(warning, count)
  const dialog = document.createElement('dialog')
  dialog.id = 'writingStats'
  dialog.setAttribute('aria-labelledby', 'writingHeading')
  dialog.innerHTML = '<nav><strong id="writingHeading">篇幅统计</strong><small class="writing-pages" hidden></small><i></i><button>关闭</button></nav>' +
    '<p role="status"></p><div class="writing-files"></div>' +
    '<small>按主文件及静态引用的 input、include、subfile 文件估算，每个文件只计一次。中日韩文字按字，其他文字和数字按词计。计入章节标题和图注，略去导言区、公式、注释、逐字环境、标签和引用键。自定义宏不展开，结果仅作参考。</small>'
  dialog.querySelector('button').onclick = () => dialog.close()
  document.body.appendChild(dialog)
  let local, timer, marks = [], current, next = 0
  const prefix = scanCache()
  function loadIndex(owner,signal,reachableOnly = false) {
    return otherFiles(owner, file, current,
      path => api('read', {id:owner.id, file:path}, null, signal), signal,
      {reachableOnly,batch:files=>api('voiceSourceBatch',{id:owner.id,files},null,signal)})
  }
  const remote = bib.cache(loadIndex)
  let statsRequest
  dialog.addEventListener('close',()=>{ if (!dialog.open) statsRequest?.abort() })

  function clearMarks() {
    if (marks.length) cm.operation(() => {
      for (const {handle, mark} of marks) {
        cm.removeLineClass(handle, 'background', 'writing-error-line')
        mark.clear()
      }
    })
    marks = []
    warning.hidden = true
    next = 0
  }

  function paint(data) {
    current = data
    count.textContent = data.limited ? '部分统计' : '约 ' + data.total.toLocaleString() + ' 字词'
    if (!data.issues.length) return
    const seen = new Set()
    cm.operation(() => {
      for (const {line, ch, message} of data.issues) {
        if (seen.has(line)) continue
        seen.add(line)
        const handle = cm.addLineClass(line, 'background', 'writing-error-line')
        const mark = cm.markText({line, ch}, {line, ch:ch + 1}, {className:'writing-error-token', title:message})
        marks.push({handle, mark, line, ch, message})
      }
    })
    warning.hidden = false
    warning.textContent = '语法提示 ' + marks.length
    warning.title = '点击逐行定位\n' + marks.slice(0, 5).map(m => '第 ' + (m.line + 1) + ' 行 · ' + m.message).join('\n')
  }
  warning.onclick = () => {
    if (!marks.length) return
    const {line, ch} = marks[next++ % marks.length]
    cm.setCursor({line,ch})
    cm.scrollIntoView({line,ch}, 60)
    cm.focus()
  }

  function getCurrent() {
    if (!texFile()) return
    if (!local) {
      const controller = new AbortController()
      const promise = analyze(i => cm.getLine(i), cm.lineCount(), controller.signal,prefix).then(data => {
        if (!data || controller.signal.aborted) return
        paint(data)
        return data
      })
      local = {controller, promise}
    }
    return local.promise
  }

  async function projectIndex(useRecent = false) {
    const owner = project, path = file, version = revision
    const data = useRecent && current ? current : await getCurrent()
    const valid = () => owner === project && path === file && version === revision
    if (!owner || !valid()) return
    let source
    if (useRecent) source = await remote.load(owner)
    else {
      if (!dialog.open) return
      statsRequest?.abort()
      statsRequest = new AbortController()
      source = await loadIndex(owner,statsRequest.signal,true)
    }
    if (!source || !valid()) return
    const analyses = new Map(source.analyses)
    if (data) analyses.set(path, data)
    return {files:source.files, analyses}
  }

  let statsRun = 0
  window.workspaceTools.stats = count.onclick = async () => {
    if (!project || dialog.open || cm.getOption('readOnly')) return
    const id = ++statsRun
    const info = dialog.querySelector('p'), list = dialog.querySelector('.writing-files')
    const pages = dialog.querySelector('.writing-pages')
    pages.hidden = !preview.numPages || compiled < 0
    pages.textContent = pages.hidden ? '' : '上次成功编译的 PDF · ' + preview.numPages + ' 页'
    list.replaceChildren()
    info.textContent = '正在统计论文篇幅…'
    dialog.showModal()
    const source = await projectIndex()
    if (!dialog.open || id !== statsRun) return
    if (!source) return dialog.close()
    const stats = summary(project.main, source.files, source.analyses)
    info.textContent = '全文约 ' + stats.total.toLocaleString() + ' 字词 · ' + stats.glyphs.toLocaleString() +
      ' 个中日韩文字 · ' + stats.words.toLocaleString() + ' 个其他词' +
      (stats.incomplete ? '。部分输入文件无法解析、读取或超过限制，仅计入已分析内容。' : '')
    for (const row of stats.rows) {
      const item = document.createElement('div'), label = document.createElement('span'), value = document.createElement('b')
      label.textContent = row.path + (row.path === file ? '（当前）' : '')
      value.textContent = row.total.toLocaleString()
      item.append(label, value)
      list.append(item)
    }
  }

  const popup = document.createElement('div')
  popup.id = 'writingHints'
  popup.hidden = true
  popup.setAttribute('role','listbox')
  popup.setAttribute('aria-description','上下键选择，Enter 或 Tab 插入，Esc 关闭')
  document.body.appendChild(popup)
  const input = cm.getInputField()
  let ticket = 0, pending, choice, delayed
  function dismiss() {
    ticket++
    clearTimeout(delayed)
    pending = null
    if (popup.hidden) return
    popup.hidden = true
    popup.replaceChildren()
    input.removeAttribute('aria-controls')
    input.removeAttribute('aria-activedescendant')
  }

  function select(index) {
    popup.children[choice]?.removeAttribute('aria-selected')
    choice = index
    const row = popup.children[index]
    row.setAttribute('aria-selected','true')
    input.setAttribute('aria-activedescendant', row.id)
    row.scrollIntoView({block:'nearest'})
  }

  function accept(index) {
    if (!pending) return
    const {context, rows, pos, owner, path, version} = pending
    dismiss()
    const cursor = cm.getCursor()
    if (project !== owner || file !== path || version !== revision || cm.getOption('readOnly') ||
        cursor.line !== pos.line || cursor.ch !== pos.ch || cm.somethingSelected()) return
    const line = pos.line, value = rows[index].key + (context.close ? '}' : '')
    cm.replaceRange(value, {line, ch:context.from}, {line, ch:context.to}, 'completion')
    cm.setCursor({line, ch:context.from + value.length})
    cm.focus()
  }

  async function suggest(id) {
    if (id !== ticket || !texFile() || !cm.hasFocus() || cm.somethingSelected() || cm.getOption('readOnly')) return
    const owner = project, path = file, version = revision, pos = cm.getCursor()
    const context = bib.completion(cm.getLine(pos.line), pos.ch)
    if (!context || current?.blocks.some(([a,b]) => a <= pos.line && pos.line <= b)) return
    const same = () => id === ticket && owner === project && path === file && version === revision &&
      cm.hasFocus() && cm.getCursor().line === pos.line && cm.getCursor().ch === pos.ch
    const rows = [], seen = new Set(), q = context.query.toLowerCase()
    const add = (key, detail) => {
      if (seen.has(key)) return
      seen.add(key)
      const rank = key.toLowerCase().startsWith(q) ? 0 : 1
      if (rows.length === 30 && rows.at(-1).rank <= rank) return
      const index = rank ? -1 : rows.findIndex(r => r.rank > rank)
      rows.splice(index < 0 ? rows.length : index, 0, {key,detail,rank})
      if (rows.length > 30) rows.pop()
    }
    if (context.kind === 'cite') {
      const data = await bib.load(owner)
      if (!data || !same()) return
      for (const item of bib.search(data.entries, q)) {
        add(item.key, [item.title || item.author, item.year].filter(Boolean).join(' · ') || item.file)
      }
    } else {
      const source = await projectIndex(true)
      if (!source || !same()) return
      for (const [name, data] of source.analyses) {
        for (const {key,line} of data.labels) {
          if (key.toLowerCase().includes(q)) add(key, name + ' · 第 ' + (line + 1) + ' 行')
        }
      }
    }
    if (!rows.length) return
    pending = {context, rows, pos, owner, path, version}
    popup.replaceChildren(...rows.map(({key, detail}, index) => {
      const row = document.createElement('div')
      row.setAttribute('role','option')
      row.id = 'writingHint-' + index
      row.title = detail
      const title = document.createElement('b'), note = document.createElement('small')
      title.textContent = key
      note.textContent = detail
      row.append(title, note)
      row.onmousedown = e => e.preventDefault()
      row.onclick = () => accept(index)
      return row
    }))
    popup.setAttribute('aria-label', context.kind === 'cite' ? '引用键补全' : '交叉引用补全')
    input.setAttribute('aria-controls', popup.id)
    const point = cm.cursorCoords(pos, 'window')
    popup.hidden = false
    popup.style.left = Math.max(6, Math.min(point.left, innerWidth - popup.offsetWidth - 8)) + 'px'
    const y = point.bottom + 5
    popup.style.top = Math.max(6, y + popup.offsetHeight < innerHeight ? y : point.top - popup.offsetHeight - 5) + 'px'
    popup.scrollTop = 0
    select(0)
  }

  cm.on('keydown', (_, e) => {
    if (e.isComposing || e.keyCode === 229) return
    if (e.ctrlKey && e.code === 'Space') {
      dismiss()
      suggest(ticket)
    } else if (!pending || e.metaKey || e.ctrlKey || e.altKey || e.shiftKey) return
    else if (e.key === 'Escape') dismiss()
    else if (e.key === 'Enter' || e.key === 'Tab') accept(choice)
    else if (e.key === 'ArrowDown') select((choice + 1) % pending.rows.length)
    else if (e.key === 'ArrowUp') select((choice + pending.rows.length - 1) % pending.rows.length)
    else return
    e.preventDefault()
    e.stopPropagation()
  })
  cm.on('cursorActivity', () => {
    if (pending) dismiss()
  })
  cm.on('blur', dismiss)
  cm.on('scroll', () => { if (pending) dismiss() })
  window.addEventListener('resize', () => { if (pending) dismiss() })
  cm.on('change', (_, change) => {
    dismiss()
    if (dialog.open) dialog.close()
    clearTimeout(timer)
    local?.controller.abort()
    prefix.invalidate(change.origin === 'setValue' ? 0 : change.from?.line)
    local = null
    clearMarks()
    if (change.origin === 'setValue') {
      current = null
      remote.clear()
    }
    count.hidden = !texFile()
    if (count.hidden) return
    if (change.origin === 'setValue') count.textContent = '篇幅统计'
    timer = setTimeout(getCurrent, change.origin === 'setValue' ? 0 : 260)
    if (['+input','+delete','paste'].includes(change.origin)) {
      const id = ticket
      delayed = setTimeout(() => suggest(id), 65)
    }
  })
})()
