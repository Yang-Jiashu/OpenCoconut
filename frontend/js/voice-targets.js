'use strict'
;(() => {
  const local = typeof module !== 'undefined' && module.exports
  const locate = local ? require('./voice-locate') : window.VoiceLocate
  const clean = value => typeof value === 'string' && !/[\x00-\x1f]/.test(value)
    ? value.trim().replace(/[。！？!?]$/, '').trim() : ''
  function unquote(text) {
    const value = text.trim()
    const pairs = {'“':'”','‘':'’','「':'」','"':'"',"'":"'"}
    return value.length > 1 && pairs[value[0]] === value.at(-1) ? value.slice(1,-1).trim() : value
  }
  const ordinal = /^(?:在?当前文件(?:中|里)?的?)?第\s*([0-9零一二两三四五六七八九十百千]+)\s*(?:个|条|处)\s*(?:行间|独立|显示)?(?:公式|方程(?:式)?)$/
  const isOrdinal = query => ordinal.test(clean(query))
  function numeric(token) {
    if (/^\d{1,7}$/.test(token)) return Number(token)
    let value = 0, digit = 0, previous = 10000
    for (const ch of token.replace(/两/g,'二')) {
      const n = '零一二三四五六七八九'.indexOf(ch)
      if (n >= 0) {
        if (digit) return 0
        digit = n
      } else {
        const unit = {十:10,百:100,千:1000}[ch]
        if (!unit || unit >= previous || (!digit && (value || unit !== 10))) return 0
        value += (digit || 1) * unit
        digit = 0
        previous = unit
      }
    }
    return value + digit
  }

  // A path is an identifier in the editor's own file list, never a disk path.
  // Without a requested line callers should navigate only, not share the file.
  function paths(files, query) {
    const q = clean(query).replace(/^(?:文件|file\s+)\s*[:：]?\s*/i,'')
    const match = /^(.+\.(?:tex|ltx)["'”’」]?)(?:\s*(?:的?第\s*([0-9零一二两三四五六七八九十百千]+)\s*行|[:：]\s*(\d+)))?$/i.exec(q)
    if (!match) return null
    const relative = unquote(match[1]).replace(/\\/g,'/')
    const name = relative.replace(/^\.\//,'')
    const line = match[2] || match[3] ? numeric(match[2] || match[3]) : null
    const safe = path => !/[:\x00-\x1f]/.test(path) && path.split('/').every(s => s && !s.startsWith('.'))
    if (line === 0 || !safe(name)) return []
    const matches = [], qualified = relative.includes('/')
    for (const path of new Set(files)) {
      if (typeof path !== 'string' || !safe(path) || !/\.(tex|ltx)$/i.test(path)) continue
      const part = qualified ? path : path.split('/').at(-1)
      if (part.toLowerCase() === name.toLowerCase()) matches.push({path,line})
    }
    return matches
  }

  // An explicit file qualifier narrows the scan even when the name is
  // missing or ambiguous. Never drop it and silently search another file.
  function scoped(files, query) {
    const q = clean(query)
    const match = /^(.+?\.(?:tex|ltx)["'”’」]?)(?:\s*(?:里面的?|里的?|中的?|的|[:：,，])\s*|\s+)(.+)$/i.exec(q)
    if (!match) return null
    return {files:(paths(files,match[1]) || []).map(h => h.path),query:match[2].trim()}
  }

  const cache = new WeakMap()
  const displays = /^(equation|align|alignat|flalign|gather|multline|displaymath|eqnarray)$/
  const compact = s => s.replace(/\s+/g,'')
  function formulas(data) {
    if (cache.has(data)) return cache.get(data)
    const {text,entries} = data
    const ranges = entries.filter(e => e.kind === 'environment' && displays.test(e.cmd))
    // Use the already masked text, and skip macro declarations as the index does.
    const declarations = entries.filter(e => e.kind === 'definition' && e.cmd !== 'definition')
    const escapes = /\\.|\$\$/g
    let open = -1, delimiter, m, next = 0
    while ((m = escapes.exec(text))) {
      while (next < declarations.length && declarations[next].end <= m.index) next++
      if (next < declarations.length && declarations[next].start <= m.index) {
        escapes.lastIndex = declarations[next].end
        continue
      }
      if (m[0] === '\\[' || (open < 0 && m[0] === '$$')) {
        open = m.index
        delimiter = m[0] === '\\[' ? '\\]' : '$$'
      } else if (open >= 0 && m[0] === delimiter) {
        const body = text.slice(open+2,m.index)
        if (!/\\(?:section|chapter|title)\b|\\(?:begin|end)\s*\{document\}|\n[ \t]*\r?\n/.test(body))
          ranges.push({start:open, end:escapes.lastIndex, from:open+2, to:m.index})
        open = -1
      }
    }
    // One display block is one source target, including all rows of align.
    // Document equation numbers can differ due to tags, includes and counters.
    const result = []
    ranges.sort((a,b) => a.start-b.start || b.end-a.end)
    for (const {start,end,from,to} of ranges) {
      if (start < (result.at(-1)?.end || 0)) continue
      const body = text.slice(from,to)
      const labels = [...body.matchAll(/\\label\s*\{([^{}\0]+)\}/g)].map(m => m[1].trim())
      const excerpt = body.replace(/\\label\s*\{[^{}]*\}/g,'').replace(/[\0\s]+/g,' ').trim()
      const label = (labels.join(', ') + ' ' + excerpt).trim().slice(0,96)
      result.push({start,end,label,labels,math:compact(excerpt)})
    }
    cache.set(data,result)
    return result
  }

  function paragraphs(text, query) {
    const keyword = unquote(query).replace(/\s+/g,' ').toLowerCase()
    if (!keyword) return []
    const hits = []
    const first = text.search(/\S/), last = text.trimEnd().length
    let from = -1, to
    function finish() {
      if (from < 0) return
      const body = text.slice(from,to).replace(/[\s~]+/g,' ')
      if ((from !== first || to !== last) && body.toLowerCase().includes(keyword))
        hits.push({start:from,end:to,kind:'paragraph',label:body.slice(0,96),score:100})
      from = -1
    }
    for (let i=0; i<text.length && hits.length<100;) {
      const end = text.indexOf('\n',i)
      const row = text.slice(i,end<0 ? text.length : end).replace(/\r$/,'')
      const visible = row.split('\0',1)[0].trimEnd()
      if (!visible || /^\s*\\(?:begin|end|chapter|(?:sub){0,2}section|part|paragraph|title|author|date|documentclass|usepackage|label|item|par|(?:re)?newcommand|def)\b|\\[\[\]]/.test(visible))
        finish()
      else {
        if (from < 0) from = i + visible.search(/\S/)
        to = i + visible.length
        if (row.includes('\0')) finish()
      }
      if (end < 0) break
      i = end+1
    }
    finish()
    return hits.slice(0,100)
  }

  function search(data, query) {
    const q = clean(query)
    if (!q) return []
    const paragraph = /^(?:包含|含有)\s*(.+?)\s*的(?:那一?)?段(?:落)?$|^(.+?)所在的?段落$/.exec(q)
    if (paragraph) return paragraphs(data.text,paragraph[1] || paragraph[2])
    const order = ordinal.exec(q)
    const explicit = /^(?:公式|方程(?:式)?|equation\b)\s*[:：]?\s*(.*)$/i.exec(q)
    const needle = unquote(explicit ? explicit[1] : q)
    if (explicit && /^[（(]?\s*[\d.一二三四五六七八九十百]+\s*[)）]?$/.test(needle)) return []
    const key = /^(?:\\(?:label|eqref|ref)\s*\{([^{}]+)\}|标签\s*[:：]?\s*(.+))$/.exec(needle)
    const math = compact(needle.replace(/^\\\[|\\\]$/g,''))
    const potential = explicit || order || key || /[=^_+<>:*/\\-]/.test(q)
    const base = potential ? null : locate.search(data,q)
    if (base && !base.some(h => h.kind === 'label')) return base
    const blocks = formulas(data)
    const label = key ? key[1] || key[2] : needle
    const picks = []
    const n = order ? numeric(order[1]) : 0
    for (const [i,block] of blocks.entries()) {
      const {start,end} = block
      let score = 0
      if (order) score = i+1 === n ? 100 : 0
      else if (block.labels.includes(label)) score = 100
      else if (!key && (!needle || math && block.math === math)) score = 100
      else if (!key && math && (explicit || /[=^_+<>]/.test(math)) && block.math.includes(math)) score = 95
      if (score) picks.push({start,end,kind:'equation',label:block.label,score})
      if (picks.length === 100) break
    }
    if (!explicit && !order && !picks.length) return base || locate.search(data,q)
    return picks.sort((a,b) => b.score-a.score || a.start-b.start)
  }

  const api = {paths,scoped,search,isOrdinal}
  if (local) module.exports = api
  else window.VoiceTargets = api
})()
