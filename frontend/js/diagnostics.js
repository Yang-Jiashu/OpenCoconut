'use strict'
;(() => {
  const log = $('errors')
  const panel = document.createElement('aside')
  panel.id = 'diagnostics'
  panel.hidden = true
  panel.setAttribute('aria-label', '编译错误定位')
  log.before(panel)
  let generation = 0, marks = [], failure

  // Tectonic reports the path as written in \input, often without ".tex".
  // A line number alone can belong to a nested input, never guess its file.
  function locations(message, files) {
    const known = new Set(files), hits = []
    const clean = message.replace(/\x1b\[[0-9;]*m/g, '')
    for (const row of clean.split(/\r\n?|\n/)) {
      const match = /^\s*error:\s*([^:\x00-\x1f]{1,2048}):\s*(\d{1,8}):\s*(.+)$/i.exec(row)
      if (!match || !+match[2]) continue
      // Project file names always use '/', including on Windows. Never strip
      // an absolute prefix or resolve '..' into a plausible local match.
      const parts = match[1].replace(/\\/g, '/').split('/')
      if (parts.some(part => !part || (part !== '.' && part.startsWith('.'))) || parts.at(-1) === '.') continue
      let name = parts.filter(part => part !== '.').join('/')
      if (!known.has(name)) name += '.tex'
      if (!known.has(name)) continue
      const line = +match[2]
      if (!hits.some(hit => hit.name === name && hit.line === line)) {
        hits.push({name, line, message:match[3].trim().slice(0, 500)})
      }
      if (hits.length === 4) break
    }
    return hits
  }

  function hint(message) {
    if (/Undefined control sequence/i.test(message)) return '检查命令拼写，以及定义它的宏包是否已加载。'
    if (/Missing \$ inserted/i.test(message)) return '检查附近的公式分隔符，以及正文中未转义的下划线。'
    if (/File .+ not found/i.test(message)) return '检查文件是否已上传，路径和大小写是否一致。'
    if (/Missing [}{] inserted|extra \}|runaway argument/i.test(message)) return '检查这一行和上文的花括号是否成对。'
    if (/Environment .+ undefined/i.test(message)) return '检查环境名称和对应宏包。'
    if (/ended by \\end/i.test(message)) return '检查环境的开始和结束标记是否匹配。'
    return ''
  }

  function button(label, action) {
    const node = document.createElement('button')
    node.type = 'button'
    node.textContent = label
    node.onclick = action
    return node
  }

  function clearMark() {
    for (const mark of marks) cm.removeLineClass(mark, 'background', 'diagnostic-line')
    marks = []
  }
  function markLines(hits) {
    clearMark()
    for (const issue of hits) {
      if (issue.name === file && issue.line <= cm.lineCount()) {
        marks.push(cm.addLineClass(issue.line - 1, 'background', 'diagnostic-line'))
      }
    }
  }
  cm.on('change', (_, change) => {
    clearMark()
    // Loading another input of the same paper does not change its revision.
    if (change?.origin !== 'setValue') failure = null
  })

  // Only return bounded, structured locations. A save or preview error may
  // share the same UI and even contain compiler-like text.
  window.currentCompileIssues = () => {
    if (!failure || busy || log.hidden || project !== failure.owner || revision !== failure.version) return []
    return failure.hits.filter(issue => project.files.includes(issue.name))
      .map(issue => ({...issue, hint:hint(issue.message)}))
  }

  window.renderDiagnostics = (message, compileFailure = false) => {
    failure = null
    if (!message && panel.hidden) return
    const id = ++generation
    clearMark()
    panel.hidden = true
    panel.replaceChildren()
    if (!message || !project) return
    const hits = locations(message, project.files)
    if (!hits.length) return
    markLines(hits)
    const owner = project, version = revision
    if (compileFailure) failure = {owner, version, hits}
    const feedback = document.createElement('div')
    feedback.setAttribute('role', 'status')
    async function jump(issue, repair) {
      let ticket = loadId
      const current = () => id === generation && project === owner && revision === version &&
        loadId === ticket && !log.hidden && !cm.getOption('readOnly')
      if (!current() || !owner.files.includes(issue.name)) return
      feedback.textContent = ''
      try {
        if (file !== issue.name) {
          const opening = load(owner, issue.name)
          ticket = loadId
          await opening
        }
        if (!current() || file !== issue.name) return
        if (issue.line > cm.lineCount()) {
          feedback.textContent = '报错行已超出文件范围，请重新编译。'
          return
        }
        window.showPane?.('sourcePane')
        const line = issue.line - 1
        const pos = {line, ch:Math.max(0, cm.getLine(line).search(/\S/))}
        cm.setCursor(pos)
        cm.scrollIntoView(pos, 70)
        markLines(hits)
        cm.focus()
        if (repair && !window.reviewCompileFix(issue)) {
          feedback.textContent = '请手动选择需要修改的源码，再打开 AI 助手。'
        }
      } catch (error) {
        if (id === generation && project === owner) feedback.textContent = error.message
      }
    }

    panel.classList.remove('show-log')
    const toggle = button('展开日志', () => {
      const visible = panel.classList.toggle('show-log')
      toggle.textContent = visible ? '收起日志' : '展开日志'
      toggle.setAttribute('aria-expanded', String(visible))
      if (visible) log.scrollTop = 0
    })
    toggle.setAttribute('aria-controls', 'errors')
    toggle.setAttribute('aria-expanded', 'false')
    for (const issue of hits) {
      const item = document.createElement('div')
      item.className = 'diagnostic-item'
      const actions = document.createElement('div')
      const goto = button(issue.name + ' · 第 ' + issue.line + ' 行', () => jump(issue, false))
      goto.title = '跳转到 ' + goto.textContent
      actions.append(goto)
      if (window.reviewCompileFix) {
        const repair = button('✦ AI 修复建议', () => jump(issue, true))
        repair.title = '预览报错及附近源码，确认后发送给所选模型'
        actions.append(repair)
      }
      if (issue === hits[0]) actions.append(toggle)
      const error = document.createElement('div')
      error.textContent = issue.message
      item.append(actions, error)
      const help = hint(issue.message)
      if (help) {
        const tip = document.createElement('small')
        tip.textContent = help
        item.append(tip)
      }
      panel.append(item)
    }
    panel.append(feedback)
    panel.hidden = false
    panel.scrollTop = 0
  }
})()
