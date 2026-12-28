// A small, non-expanding TeX scanner. Feed it lines in order so a long
// document can yield to the editor between batches.
;(() => {
  const levels = ['part', 'chapter', 'section', 'subsection', 'subsubsection', 'paragraph', 'subparagraph']
  const token = /\\(part|chapter|section|subsection|subsubsection|paragraph|subparagraph)(?![A-Za-z@])|\\begin\s*\{((?:verbatim|Verbatim|lstlisting|minted|comment|filecontents)\*?)\}|\\(?:verb\*?|lstinline(?:\[[^\]]*\])?)([^\sA-Za-z])|\\.|%/g

  function title(text) {
    return text.replace(/\\(?:textbf|textit|textsc|textsf|textrm|emph|underline|mbox)(?=\s*\{)/g, '')
      .replace(/\\label\s*\{[^{}]*\}/g, '').replace(/\\([%&#$_{}])|[{}]/g, '$1')
      .replace(/[\s~]+/g, ' ').trim()
  }

  function scanner() {
    const entries = [], stack = []
    let block, heading
    function add() {
      const name = title(heading.text)
      if (!name) return
      const {level, line, ch} = heading
      while (stack.length && stack.at(-1) >= level) stack.pop()
      entries.push({line, ch, title:name, depth:stack.length})
      stack.push(level)
    }
    function read(src, line) {
      if (!heading && !block && !src.includes('\\')) return
      let i = 0
      while (i < src.length) {
        if (block) {
          const end = src.indexOf(block, i)
          if (end < 0) return
          i = end + block.length
          block = null
        } else if (heading) {
          if (src[i] === '%') break
          let c = src[i++]
          if (c === '\\' && i < src.length) c += src[i++]
          if (heading.short) {
            if (c === '[') heading.short++
            if (c === ']') heading.short--
          } else if (!heading.depth) {
            if (c === '[') heading.short = 1
            else if (c === '{') heading.depth = 1
            else if (!/^[*\s]$/.test(c)) { heading = null; i -= c.length }
          } else if (c === '}' && --heading.depth === 0) {
            add()
            heading = null
          } else {
            if (c === '{') heading.depth++
            heading.text += c
            if (heading.text.length > 2048) heading = null
          }
        } else {
          token.lastIndex = i
          const match = token.exec(src)
          if (!match || match[0] === '%') break
          i = token.lastIndex
          const [, command, env, delimiter] = match
          if (env) block = '\\end{' + env + '}'
          else if (delimiter) {
            const end = src.indexOf(delimiter, i)
            if (end < 0) break
            i = end + 1
          } else if (command) {
            heading = {level:levels.indexOf(command), line, ch:match.index, text:'', depth:0}
          }
        }
      }
      if (heading && line - heading.line >= 12) heading = null
      if (heading?.depth) heading.text += ' '
    }
    return {entries, read}
  }

  function current(entries, pos) {
    let low = 0, high = entries.length
    while (low < high) {
      const mid = (low + high) >>> 1, entry = entries[mid]
      if (entry.line < pos.line || (entry.line === pos.line && entry.ch <= pos.ch)) low = mid + 1
      else high = mid
    }
    return low - 1
  }

  function attach(cm, panel, isTeX) {
    const count = panel.querySelector('.tree-count')
    const rows = panel.querySelector('.outline-rows'), list = rows.firstElementChild
    const height = 28
    let entries = [], active = -1, first = -1, timer, paused = false
    function draw() {
      if (!entries.length) return
      const start = Math.max(0, Math.min(entries.length - 1, Math.floor(rows.scrollTop / height)) - 6)
      if (start !== first) {
        first = start
        const end = Math.min(entries.length, start + 24)
        const nodes = entries.slice(start, end).map(({title, line, depth}, i) => {
          const button = document.createElement('button')
          button.type = 'button'
          button.dataset.index = start + i
          button.title = title + ' · 第 ' + (line + 1) + ' 行'
          button.style.setProperty('--depth', depth)
          const label = document.createElement('span'), number = document.createElement('small')
          label.textContent = title
          number.textContent = line + 1
          button.append(label, number)
          return button
        })
        list.replaceChildren(...nodes)
        list.style.paddingBlock = first * height + 'px ' + (entries.length - end) * height + 'px'
      }
      list.querySelector('[aria-current]')?.removeAttribute('aria-current')
      list.children[active - first]?.setAttribute('aria-current', 'location')
    }

    function track(force = false) {
      if (!panel.open || !entries.length) return
      const index = current(entries, cm.getCursor())
      if (!force && active === index) return
      active = index
      const y = Math.max(0, index * height)
      if (y < rows.scrollTop) rows.scrollTop = y
      else if (y + height > rows.scrollTop + rows.clientHeight) rows.scrollTop = y + height - rows.clientHeight
      draw()
    }

    function refresh(delay) {
      clearTimeout(timer)
      paused = false
      if (!panel.open || panel.hidden) return
      // Never scan on the change event. A new edit cancels unfinished work.
      timer = setTimeout(() => {
        if (!panel.clientWidth) { paused = true; return }
        const scan = scanner(), last = cm.lastLine()
        let line = cm.firstLine()
        function batch() {
          const start = performance.now()
          while (line <= last) {
            const n = scan.entries.length
            scan.read(cm.getLine(line), line)
            // Live line handles keep clicks accurate during the debounce.
            for (let i = n; i < scan.entries.length; i++) {
              const entry = scan.entries[i]
              entry.handle = cm.getLineHandle(entry.line)
            }
            line++
            if (line % 128 === 0 && performance.now() - start > 5) {
              timer = setTimeout(batch, 0)
              return
            }
          }
          entries = scan.entries
          count.textContent = entries.length
          count.hidden = false
          first = -1
          if (!entries.length) {
            list.style.paddingBlock = ''
            list.textContent = '当前文件没有章节标题'
          } else {
            draw()
            track(true)
          }
        }
        batch()
      }, delay)
    }

    function reset() {
      panel.hidden = !isTeX()
      entries = []
      first = active = -1
      count.hidden = true
      list.style.paddingBlock = ''
      list.textContent = '正在读取章节…'
      refresh(0)
    }
    panel.ontoggle = reset
    new ResizeObserver(() => {
      if (paused && panel.clientWidth) refresh(0)
    }).observe(panel)
    rows.onscroll = draw
    list.onclick = event => {
      const entry = entries[event.target.closest('button')?.dataset.index]
      if (!entry || cm.getOption('readOnly')) return
      const line = cm.getLineNumber(entry.handle), ch = entry.ch
      if (line == null) return
      window.showPane('sourcePane')
      cm.setCursor({line, ch})
      cm.scrollIntoView({line, ch}, 70)
      cm.focus()
    }
    cm.on('change', (_, change) => change.origin === 'setValue' ? reset() : refresh(350))
    cm.on('cursorActivity', () => track())
    reset()
  }

  window.FileOutline = {scanner, current, attach}
})()
