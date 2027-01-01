// Local feedback only. An incomplete formula never replaces the TeX compiler.
;(() => {
  const LINES = 20, WINDOW = 4096, MAX_TEX = 2048
  const environments = {
    math:'', displaymath:'', equation:'', align:'aligned', aligned:'aligned',
    alignat:'alignedat', alignedat:'alignedat', flalign:'aligned', split:'aligned',
    eqnarray:'aligned', gather:'gathered', gathered:'gathered', multline:'gathered'
  }
  const closers = {'$':'$', '$$':'$$', '\\(':'\\)', '\\[':'\\]'}

  // CodeMirror 5 reports the start in the old document. The last inserted
  // character (or the deletion point) is in the new, already visible text.
  function local(cm, change) {
    const {from, text = [''], origin} = change || {}
    if (!from || origin === 'setValue' || text.length > LINES) return
    const size = text.reduce((n, line) => n + line.length + 1, -1)
    if (size > MAX_TEX) return
    const line = cm.getLine(from.line)
    // A paragraph may occupy one long source line. The surrounding lines
    // retain their own smaller budgets for comments and environment guards.
    if (!line || line.length > 4*WINDOW || from.ch > line.length) return
    const first = cm.firstLine?.() ?? 0
    const last = cm.lastLine?.() ?? (cm.lineCount ? cm.lineCount() - 1 : Infinity)
    let src = line, at = from.ch + Math.max(0, size - 1)
    for (const step of [-1, 1]) {
      let budget = WINDOW
      for (let n = 1; n <= LINES; n++) {
        const index = from.line + n * step
        if (index < first || index > last) break
        const row = cm.getLine(index)
        if (!row || row.length + 1 > budget || !row.trim()) break
        budget -= row.length + 1
        if (step < 0) {
          src = row + '\n' + src
          at += row.length + 1
        } else src += '\n' + row
      }
    }
    if (at < src.length) return {src, at}
  }

  function formula(raw, open) {
    if (raw.length > MAX_TEX) return null
    // Labels are cross-references for the full document, not visual content.
    let tex = raw.replace(/\\label\s*\{[^{}]*\}|\\./g, s => s.length === 2 ? s : '')
      .replace(/[ \t]+\n/g, '\n').trim()
    if (!tex) return null
    const wrapper = environments[open.env]
    if (wrapper) tex = '\\begin{' + wrapper + '}' + tex + '\\end{' + wrapper + '}'
    if (tex.length > MAX_TEX) return null
    return {tex, display:open.key !== '$' && open.key !== '\\(' && open.env !== 'math'}
  }

  function find(cm, change) {
    const region = local(cm, change)
    if (!region) return null
    const {at} = region
    let ignored = false
    // Mask comments without moving the change offset. Consuming backslash
    // pairs before % and $ handles odd and even runs of escape characters.
    const src = region.src.replace(/\\verb\*?([^\sA-Za-z])[^\n]*?\1|\\[^\n]|%[^\n]*/g, (s, _, i) => {
      if (s[0] === '\\' && s.length === 2) return s
      if (i <= at && at < i + s.length) ignored = true
      return ' '.repeat(s.length)
    })
    if (ignored) return null
    let open, skip
    for (const match of src.matchAll(/\\(begin|end)\s*\{([a-zA-Z]+\*?)\}|\\[^\n]|\$\$?/g)) {
      const [token, action, name] = match
      const i = match.index, end = i + token.length
      const key = action ? action + ':' + name : token
      if (skip) {
        if (key === skip) skip = null
        continue
      }
      if (open) {
        // Adjacent inline formulas share a run of two dollars.
        const adjacent = open.close === '$' && key === '$$'
        if (key !== open.close && !adjacent) continue
        if (at < (adjacent ? i + 1 : end)) return formula(src.slice(open.end, i), open)
        open = adjacent ? {key:'$', close:'$', end} : null
        continue
      }
      if (i > at) return null
      if (action === 'begin') {
        const env = name.replace(/\*$/, '')
        if (/^(verbatim|Verbatim|lstlisting|minted|comment)$/.test(env)) skip = 'end:' + name
        else if (Object.hasOwn(environments, env)) open = {key, end, env, close:'end:' + name}
      } else if (closers[key]) open = {key, end, close:closers[key]}
    }
    return null
  }

  // KaTeX can display an untrusted command as literal text even in throw mode.
  // Reject links, HTML extensions and macro definitions before invoking it.
  const forbidden = /\\(?:href|url|includegraphics|html[A-Za-z@]*|class|style|cssId|def|edef|gdef|xdef|let|futurelet|csname|expandafter|newcommand|renewcommand|providecommand)(?![A-Za-z@])/i

  function render(target, math) {
    if (!target) return false
    target.textContent = ''
    const tex = math?.tex
    if (!window.katex?.render || typeof tex !== 'string' || tex.length > MAX_TEX || !tex.trim() || forbidden.test(tex)) return false
    try {
      window.katex.render(tex, target, {
        displayMode:!!math.display, output:'html', trust:false,
        strict:code => code === 'unicodeTextInMathMode' ? 'ignore' : 'error',
        throwOnError:true, maxExpand:200, maxSize:10, macros:{}
      })
      return true
    } catch {
      target.textContent = ''
      return false
    }
  }

  window.InstantMath = {find, render}
})()
