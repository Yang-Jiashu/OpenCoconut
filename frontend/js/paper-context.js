'use strict'
// Read-only source tools. Offsets always refer to the exact editor snapshot,
// never to the normalized strings used to rank the passages.
;(() => {
  const local = typeof module !== 'undefined'
  const locate = local ? require('./voice-locate') : window.VoiceLocate
  const rank = local ? require('./voice-rank') : window.VoiceRank
  const safe = path => typeof path === 'string' && /\.(tex|ltx)$/i.test(path) &&
    !/[:\\\x00-\x1f%{}]/.test(path) && path.split('/').every(s => s && !s.startsWith('.'))
  const clean = str => str.replace(/[\s~\0]+/g,' ').trim()
  const fold = str => clean(str).normalize('NFKC').toLowerCase()
  const levels = ['chapter','section','subsection','subsubsection','paragraph','subparagraph']
  const maxLength = 1200

  // Mask the entire declaration, including nested braces. Its replacement
  // text may itself contain fictitious document boundaries and file inputs.
  function visible(raw) {
    const text = locate.mask(raw), out = []
    const token = /\\([a-zA-Z@]+|.)/g
    let cursor = 0, condition = 0, hidden = 0, m
    function omit(start,end) {
      out.push(text.slice(cursor,start),'\0'.repeat(end-start))
      cursor = token.lastIndex = end
    }
    function argument(at) {
      const braces = /\\.|[{}]/g
      braces.lastIndex = at
      let depth = 0, b
      while ((b = braces.exec(text))) {
        if (b[0] === '{') depth++
        if (b[0] === '}' && --depth === 0) return braces.lastIndex
      }
      return text.length
    }
    while ((m = token.exec(text))) {
      const name = m[1]
      if (name === 'newif') {
        const decl = /^[\s\0]*\\if[A-Za-z@]+/.exec(text.slice(token.lastIndex,token.lastIndex+200))
        if (!condition && decl) omit(m.index,token.lastIndex+decl[0].length)
        continue
      }
      // An unexpanded conditional is not evidence for either branch.
      if (/^if/.test(name) && !/^(ifthenelse|ifdef|ifbool|ifstrequal)/.test(name)) {
        if (!condition++) hidden = m.index
        continue
      }
      if (condition) {
        if (name === 'fi' && !--condition) omit(hidden,token.lastIndex)
        continue
      }
      const macro = /^(?:[egx]?def|(?:new|renew|provide)command|DeclareRobustCommand|(?:New|Renew|Declare|Provide)(?:Expandable)?DocumentCommand|DeclareMathOperator|(?:new|renew)environment|(?:New|Renew|Declare|Provide)DocumentEnvironment)$/.test(name)
      const privateArg = /^(?:author|date|subtitle|affiliation|thanks|address|email|institute|metadata|includegraphics|lstinputlisting|includepdf|todo|marginpar|comment|ignore|excludecomment|AtBeginDocument|AtEndDocument|usepackage|RequirePackage|bibliographystyle|typeout|message|write)$/.test(name)
      if (!macro && !privateArg && !/^(ifthenelse|ifdef|ifbool|ifstrequal)/.test(name)) continue
      let at = token.lastIndex
      const skip = () => { while (/[\s\0*]/.test(text[at] || '')) at++ }
      skip()
      if (macro && !name.endsWith('def')) {
        if (text[at] === '{') at = argument(at)
        else if (text[at] === '\\') at += /^\\(?:[A-Za-z@]+|.)/.exec(text.slice(at,at+200))?.[0].length || 1
      }
      let count = privateArg ? 1 : !macro ? (name === 'ifstrequal' ? 4 : 3) :
        1 + Number(name.includes('Document')) + Number(/environment$/i.test(name))
      while (count--) {
        skip()
        while (text[at] === '[') {
          const end = text.indexOf(']',at)
          at = end < 0 ? text.length : end+1
          skip()
        }
        const open = text.indexOf('{',at)
        at = open < 0 ? text.length : argument(open)
      }
      omit(m.index,at)
    }
    if (condition) omit(hidden,text.length)
    return out.join('') + text.slice(cursor)
  }

  function parse(raw) {
    const {text,entries} = locate.index(visible(raw))
    const events = entries.filter(e => ['section','title','abstract','keywords','label'].includes(e.kind))
    for (const e of entries) {
      if (e.kind === 'environment' && e.cmd === 'keywords') events.push({...e,kind:'keywords'})
      if (e.kind === 'environment' && e.cmd === 'thebibliography') events.push({...e,kind:'skip'})
    }
    const structure = /\\(?:(input|include|includeonly)\s*\{([^{}\n]*)\}|(begin|end)\s*\{document\}|(endinput|appendix|maketitle|tableofcontents|printbibliography)\b|bibliography\s*\{[^{}]*\}|[a-zA-Z@]+|.)|[{}]/g
    let depth = 0, valid = true
    for (const match of text.matchAll(structure)) {
      if (match[0] === '{') { depth++; continue }
      if (match[0] === '}') { if (--depth < 0) valid = false; continue }
      if (!match[1] && !match[3] && !match[4] && !match[0].startsWith('\\bibliography')) continue
      const kind = depth ? 'skip' : match[1] || match[3] || match[4] || 'skip'
      events.push({start:match.index,end:match.index+match[0].length,kind,name:match[2]?.trim()})
    }
    events.sort((a,b)=>a.start-b.start || b.end-a.end)
    const body = events.find(e=>e.kind === 'begin')?.end ?? (/\\documentclass\b/.test(text) ? text.length : 0)
    return {text,events,body,valid:valid && !depth}
  }

  // A blank line, inline comment or \label can split a protected argument
  // or environment into innocent-looking fragments. Scan in source order
  // so that a fragment cannot acquire edit rights on its own.
  function editableAt(text) {
    const syntax = /\\(begin|end)\s*\{([^{}]+)\}|\\abstract\s*\{|\\.|[{}]/g
    let next = syntax.exec(text), depth = 0, environments = 0, abstract = 0
    return at => {
      while (next && next.index < at) {
        if (next[1]) {
          if (!['document','abstract'].includes(next[2])) environments += next[1] === 'begin' ? 1 : -1
        } else if (next[0].endsWith('{') && next[0] !== '\\{') {
          depth++
          if (next[0].startsWith('\\abstract') && depth === 1) abstract = 1
        } else if (next[0] === '}' && --depth === 0) abstract = 0
        next = syntax.exec(text)
      }
      return depth === abstract && environments === 0
    }
  }

  // Only complete, self-contained prose can be proposed for editing. Keep
  // structural commands, references, broken groups and partial chunks read-only.
  function prose(text) {
    let depth = 0, math = false
    for (const [token] of text.matchAll(/\\(?:[A-Za-z@]+|.)|[{}$#&]/g)) {
      if (token === '{') depth++
      else if (token === '}') { if (--depth < 0) return false }
      else if (token === '$') math = !math
      else if (!/^\\(?:[%#$&_{} ,!;:]|emph|text(?:bf|it|sf|rm|tt|sc)?|underline|math(?:bf|rm|cal|bb)|frac|sqrt|sum|times|cdot|alpha|beta|gamma|delta|epsilon|theta|lambda|mu|sigma|pi|infty|leq|geq|pm)$/.test(token)) return false
    }
    return depth === 0 && !math
  }

  function create({project,file,get,active}) {
    const {main,files} = project
    const paths = new Set(files.filter(safe))
    const folder = main?.slice(0,main.lastIndexOf('/')+1) || ''
    const stale = () => Error('论文或编辑位置已变化，请重新检索。')
    function check() {
      if (!active() || project.files !== files || project.main !== main) throw stale()
    }
    async function verify() {
      check()
      if (!await get.verify(true)) throw stale()
      check()
      return true
    }

    async function collect() {
      const blocks = [], seen = new Set(), headings = []
      const numbers = [0,0,0,0]
      let chars = 0, outline = [], special = '', appendix = false, only, partial = false, ended = false
      function heading(e,text) {
        const level = levels.indexOf(e.cmd)
        const name = clean(text.slice(e.from,e.to).replace(/\\(?:input|include|label)\s*\{[^{}]*\}/g,'')).slice(0,120)
        let number = ''
        if (level >= 0 && level < numbers.length && !partial && !appendix && !/^\\[a-z]+\s*\*/.test(text.slice(e.start,e.from))) {
          numbers[level]++
          numbers.fill(0,level+1)
          number = numbers.slice(numbers[0] ? 0 : 1,level+1).join('.')
        }
        const item = {kind:'section',cmd:e.cmd,name:fold(name),label:name,number,level,start:headings.length}
        headings.push(item)
        outline = [...outline.filter(h=>h.level < level),item]
      }
      function child(name) {
        const ref = name?.replace(/^\.\//,'')
        if (!ref) return
        const path = folder + (/\.(tex|ltx)$/i.test(ref) ? ref : ref+'.tex')
        if (paths.has(path)) return path
      }
      function allowed(e) {
        return e.kind === 'input' || e.kind === 'include' && (!only || only.has(e.name))
      }
      async function visit(path,locked = false) {
        check()
        if (ended) return
        if (!paths.has(path) || seen.has(path) || seen.size >= 96 || chars >= 2400000) {
          partial = true
          return
        }
        seen.add(path)
        const {text:raw} = await get(path)
        check()
        if (raw.length > 1250000 || (chars += raw.length) > 2400000) { partial = true; return }
        const {text,events,body,valid} = parse(raw)
        const unprotected = editableAt(text)
        if (path === main) {
          const limit = events.find(e=>e.kind === 'includeonly' && e.start < body)
          if (limit) only = new Set(limit.name.split(',').map(s=>s.trim()))
        }
        if (get.prime) {
          const names = []
          let last = 0
          for (const e of events) {
            if (e.start < last) continue
            last = e.end
            if (e.kind === 'end' || e.kind === 'endinput') break
            if (e.start >= body && allowed(e) && child(e.name)) names.push(child(e.name))
          }
          if (names.length > 1) await get.prime(names.slice(0,96-seen.size))
          check()
        }
        let previous = 0, line = 1
        function add(start,end,readonly = false) {
          const gaps = /\0+|\n[ \t\r]*\n|\\par\b/g
          const span = text.slice(start,end)
          let pos = start
          while (pos < end && blocks.length < 6000) {
            const gap = gaps.exec(span)
            const to = gap ? start+gap.index : end
            const value = text.slice(pos,to).trim()
            let from = pos+text.slice(pos,to).indexOf(value)
            const complete = valid && !locked && !readonly && value.length <= maxLength &&
              unprotected(from) && prose(value)
            const last = from+value.length
            while (from < last && blocks.length < 6000) {
              let until = Math.min(last,from+maxLength)
              if (until < last) {
                const fragment = text.slice(from,until)
                const cut = Math.max(fragment.lastIndexOf('. '),fragment.lastIndexOf('。'),fragment.lastIndexOf('\n'))
                if (cut > maxLength/2) until = from+cut+1
                if (/[\ud800-\udbff]/.test(text[until-1])) until--
              }
              const piece = text.slice(from,until).trim()
              if (/[\p{L}\d]/u.test(piece.replace(/\\[A-Za-z@]+/g,''))) {
                const at = from+text.slice(from,until).indexOf(piece)
                line += raw.slice(previous,at).split('\n').length-1
                previous = at
                const source = {path,start:at,end:at+piece.length,line,text:piece,
                  heading:special || outline.at(-1)?.label || '',editable:complete}
                blocks.push({source,outline:special ? [] : outline})
              }
              from = until
            }
            if (!gap) break
            pos = start+gaps.lastIndex
          }
        }
        let cursor = body, consumed = 0
        for (const e of events) {
          if (ended || blocks.length >= 6000) return
          if (e.start < consumed) continue
          consumed = e.end
          if (e.start >= cursor) add(cursor,e.start)
          if (e.kind === 'end') { ended = true; return }
          if (e.kind === 'endinput') return
          const meta = e.kind === 'abstract' || e.kind === 'keywords'
          if (e.start < cursor && !meta) continue
          cursor = Math.max(cursor,e.end)
          if (meta) {
            const before = special, saved = outline
            special = e.kind === 'abstract' ? '摘要' : '关键词'
            const value = clean(text.slice(e.from,e.to))
            const input = /^\\(input|include)\s*\{([^{}]+)\}$/.exec(value)
            if (input && allowed({kind:input[1],name:input[2]}))
              await visit(child(input[2]),locked || e.kind === 'keywords')
            else if (!/\\(?:input|include)\b/.test(value)) add(e.from,e.to,e.kind === 'keywords')
            special = before
            outline = saved
          } else if (e.kind === 'section') heading(e,text)
          else if (e.kind === 'appendix') { appendix = true; outline = [] }
          else if (e.kind === 'label') add(e.start,e.end,true)
          else if (allowed(e)) await visit(child(e.name),locked || !unprotected(e.start))
        }
        if (!ended) add(cursor,text.length)
      }
      await visit(main)
      return {blocks,headings}
    }

    let data
    async function lookup({kind,query = ''} = {}) {
      check()
      if (typeof query !== 'string' || query.length > 120 || query.includes('\0') ||
          !['overview','section','search','references'].includes(kind)) return []
      const q = fold(query)
      if (!q && kind !== 'overview' && kind !== 'references') return []
      const doc = await (data ||= collect())
      await verify()
      const {blocks,headings} = doc
      const rows = blocks.map(b=>b.source)
      const body = rows.filter(r=>!/^\\label\b/.test(r.text))
      if (kind === 'overview') {
        const chosen = new Set()
        for (const test of [/摘要|abstract/i,/引言|介绍|introduction/i,/方法|method|approach|training/i,
          /结果|实验|评估|results?|experiment|evaluation/i,/结论|局限|conclu|limitation/i]) {
          const first = body.find(r=>test.test(r.heading))
          if (first) chosen.add(first)
        }
        for (const row of body) {
          if (chosen.size >= 5) break
          chosen.add(row)
        }
        return [...chosen]
      }
      if (kind === 'references') {
        const ref = /\\(?:label|(?:auto|c|eq|page|name|v)?ref|(?:paren|text|auto|foot|super)?cite[a-z]*)\*?\s*(?:\[[^\]]*\]\s*){0,2}\{([^{}]+)\}/gi
        const key = q.replace(/^\\\w+\*?\s*\{([^{}]+)\}$/,'$1')
        return rows.filter(r=>Array.from(r.text.matchAll(ref)).some(m=>!q || fold(m[1]).includes(key)))
          .slice(0,5).map(r=>({...r,editable:false}))
      }
      if (kind === 'section') {
        if (/^(?:摘要|abstract|关键词|关键字|keywords?)$/i.test(q)) {
          const re = /^(摘要|abstract)$/.test(q) ? /^(摘要|abstract)$/i : /^(关键词|关键字|keywords?)$/i
          return body.filter(r=>re.test(r.heading)).slice(0,5)
        }
        const intent = local ? require('./voice-intent') : window.VoiceIntent
        const number = /^(?:section\s*|第\s*)?(\d+(?:\.\d+){0,3})\s*[章节]?$/.exec(q)?.[1] ||
          (/^第[零一二两三四五六七八九十百.]+[章节]$/.test(q) && intent?.coordinate(q.replace(/章$/,'节'))?.parts.join('.'))
        const hits = number ? headings.filter(h=>h.number === number) :
          locate.search({entries:headings,text:''},q).map(hit=>headings[hit.start])
        const exact = hits.filter(h=>h.name === q)
        const selected = new Set(exact.length ? exact : hits)
        return blocks.filter(b=>b.outline.some(h=>selected.has(h)) && !/^\\label\b/.test(b.source.text))
          .slice(0,5).map(b=>b.source)
      }
      doc.rank ||= rank.create(body)
      const scores = new Map(doc.rank.search(q).map(hit=>[hit.index,hit.score]))
      body.forEach((r,i)=>{
        if (fold(r.text).includes(q)) scores.set(i,1000+(scores.get(i) || 0))
        else if (fold(r.heading).includes(q)) scores.set(i,100+(scores.get(i) || 0))
      })
      return [...scores].sort(([a,x],[b,y])=>y-x || Number(body[b].path === file)-Number(body[a].path === file) || a-b)
        .slice(0,5).map(([i])=>body[i])
    }
    return {lookup,verify}
  }
  if (local) module.exports = {create}
  else window.PaperContext = {create}
})()
