'use strict'
// Extract source evidence, never generated summaries. Offsets always refer to
// the original file. Only collect() may follow literal project-local includes.
;(() => {
  const locate = typeof module !== 'undefined' ? require('./voice-locate') : window.VoiceLocate
  const levels = ['part','chapter','section','subsection','subsubsection','paragraph','subparagraph']
  const clean = text => text.replace(/[\s\0]+/g,' ').trim()
  const safe = path => typeof path === 'string' && /\.(tex|ltx)$/i.test(path) &&
    !/[:\\\x00-\x1f%{}]/.test(path) && path.split('/').every(s => s && !s.startsWith('.'))
  const blank = s => s.replace(/[^\n]/g,'\0')
  const missing = '这里没有可核对的正文。请指定具体段落或章节，不要根据标题推断。'

  function parse(raw) {
    // Ignore disabled drafts as well as comments and verbatim blocks. We do
    // not expand macros or try to evaluate arbitrary TeX conditionals.
    let masked = locate.mask(raw)
    const parts = []
    let depth = 0, start = 0
    for (const m of masked.matchAll(/\\(?:([a-zA-Z@]+)|.)/g)) {
      if (m[1] === 'iffalse' || depth && m[1]?.startsWith('if')) {
        if (!depth++) { parts.push(masked.slice(start,m.index)); start = m.index }
      } else if (depth && m[1] === 'fi' && !--depth) {
        const end = m.index + m[0].length
        parts.push(blank(masked.slice(start,end)))
        start = end
      }
    }
    if (parts.length) masked = parts.join('') + (depth ? blank(masked.slice(start)) : masked.slice(start))
    // Omit asset paths and labels without cutting equations into fragments.
    masked = masked.replace(/\\(?:includegraphics\*?|lstinputlisting|includepdf|label)\s*(?:\[[^\]]*\]\s*)?\{[^{}]*\}/g,blank)
    const {text,entries} = locate.index(masked)
    const events = entries.filter(e => ['section','title','abstract','author','date','keywords','subtitle'].includes(e.kind) ||
      e.kind === 'definition' && e.cmd !== 'definition')
    for (const e of entries) {
      if (e.cmd === 'thebibliography' && e.kind === 'environment') events.push({...e,kind:'bibliography'})
    }
    const token = /\\(?:(input|include)(?![a-zA-Z@])\s*(?:\{([^{}\n]*)\})?|(begin|end)\s*\{document\}|(bibliography|printbibliography|appendix|maketitle|tableofcontents)\b(?:\{[^{}\n]*\})?|(?:affiliation|thanks|address|email|institute)\s*(?:\[[^\]\n]*\])?\s*\{[^{}\n]*\}|.)/g
    for (const m of text.matchAll(token)) {
      if (!m[1] && !m[3] && !m[4] && m[0].length === 2) continue
      events.push({start:m.index, end:m.index+m[0].length,
        kind:m[1] ? 'input' : m[3] || m[4] || 'skip', path:m[2]?.trim()})
    }
    let last = 0
    const ordered = events.sort((a,b) => a.start-b.start || b.end-a.end).filter(e => {
      if (e.start < last) return false
      last = e.end
      return true
    })
    const body = ordered.find(e => e.kind === 'begin')?.end ??
      (/\\documentclass\b/.test(text) ? text.length : 0)
    return {text, events:ordered, body}
  }

  function category(heading) {
    if (/abstract|摘要/i.test(heading)) return '摘要'
    if (/conclu|summary|总结|结论/i.test(heading)) return '结论'
    if (/limitation|caveat|局限|限制/i.test(heading)) return '局限'
    if (/introduc|overview|引言|绪论|概述/i.test(heading)) return '引言'
    if (/results?|evaluat|experiment|benchmark|实验|结果|评估/i.test(heading)) return '实验'
    if (/method|approach|architect|training|方法|训练|架构/i.test(heading)) return '方法'
    return '正文'
  }
  const rank = typeof module !== 'undefined' ? require('./voice-rank') : window.VoiceRank
  // Keep offsets in the original TeX. Paragraphs are split at blank lines or
  // \par, then at sentence boundaries for very long paragraphs.
  function chunks(text,from,to,limit,allowTitle) {
    const result = []
    const breaks = /\n[ \t\r]*\n|\\par\b/g
    const span = text.slice(from,to)
    let cursor = from
    while (cursor < to && result.length < 6000) {
      const gap = breaks.exec(span)
      const end = gap ? from+gap.index : to
      const paragraph = cursor
      while (cursor < end && result.length < 6000) {
        let until = Math.min(end,cursor+limit)
        if (until < end) {
          const line = text.slice(cursor,until)
          const cut = Math.max(line.lastIndexOf('. '),line.lastIndexOf('。'),line.lastIndexOf('\n'))
          if (cut > limit/2) until = cursor+cut+1
          if (/[\uD800-\uDBFF]/.test(text[until-1])) until--
        }
        const raw = text.slice(cursor,until), value = clean(raw)
        if (value && (allowTitle || /[\p{L}\d]/u.test(value.replace(/\\[A-Za-z@]+/g,''))))
          result.push({at:cursor+raw.search(/[^\s\0]/),until,paragraph,text:value})
        cursor = until
      }
      if (end >= to) break
      cursor = from+breaks.lastIndex
    }
    return result
  }

  function lineAt(doc,offset) {
    if (!doc.lines) {
      const lines = [0]
      for (let i=doc.raw.indexOf('\n');i>=0;i=doc.raw.indexOf('\n',i+1)) lines.push(i+1)
      doc.lines = Uint32Array.from(lines)
    }
    let lo = 0, hi = doc.lines.length
    while (lo < hi) {
      const mid = (lo+hi) >>> 1
      if (doc.lines[mid] <= offset) lo = mid+1
      else hi = mid
    }
    return lo
  }

  async function collect({scope,question = '',main,files,path,start = 0,end = start,read,get,signal,
                          coordinate,follow,search = false}) {
    const paper = scope === 'paper', root = paper || coordinate ? main : path
    const stops = new Set(search && !coordinate ? ['end'] : ['end','bibliography','printbibliography','appendix'])
    const project = new Set(files.filter(safe)), seen = new Set()
    const folder = main?.slice(0,main.lastIndexOf('/')+1) || ''
    let size = 0, partial = false, stop = false, boundary, heading = '', segment = 0
    let matched = !coordinate, paragraph = 0, lastPara
    const numbers = [0,0,0]
    const candidates = []
    function childPath(path) {
      const ref = path?.replace(/^\.\//,'') || ''
      const child = /\.(tex|ltx)$/i.test(ref) ? ref : ref+'.tex'
      return safe(child) ? folder+child : null
    }
    async function include(path) {
      const child = childPath(path)
      if (child) await visit(child)
      else partial = true
    }
    async function abstract(doc,e) {
      const raw = doc.text.slice(e.from,e.to)
      if (!/\\(?:input|include)\b/.test(raw)) return add(doc,e.from,e.to,'摘要')
      const input = /^\\(?:input|include)\s*\{([^{}\n]+)\}$/.exec(clean(raw))
      if (!input) { partial = true; return }
      const previous = heading
      heading = '摘要'
      await include(input[1].trim())
      heading = previous
    }
    function add(doc, from, to, role = category(heading)) {
      if (!matched || to <= from || stop) return
      if (candidates.length >= 6000) { partial = true; stop = true; return }
      // Never cache a clipped selection as a reusable paragraph. Only stable
      // spans between TeX structure events participate in the file index.
      const indexed = paper || scope === 'section'
      const key = from+':'+to
      let blocks = indexed && doc.ranges.get(key)
      if (!blocks) {
        blocks = chunks(doc.text,from,to,indexed ? 740 : 1020,role === '标题')
        if (indexed) {
          doc.ranges.set(key,blocks)
          for (const block of blocks) block.index = doc.blocks.push(block)-1
          doc.rank = null
        }
      }
      for (const block of blocks) {
        if (coordinate?.paragraph) {
          const id = doc.path+':'+block.paragraph
          if (id !== lastPara) { lastPara = id; paragraph++ }
          if (paragraph < coordinate.paragraph) continue
          if (paragraph > coordinate.paragraph) { stop = true; return }
        }
        if (candidates.length >= 6000) { partial = true; stop = true; return }
        candidates.push({doc,block,role,heading,segment,score:0,
          focus:!indexed && doc.path === root && block.at <= start && start < block.until})
      }
    }

    async function visit(name) {
      if (signal?.aborted || stop) return
      if (!project.has(name) || seen.has(name) || seen.size >= 96 || size >= 2400000) {
        partial = true
        return
      }
      seen.add(name)
      let entry
      try { entry = get ? await get(name) : {text:await read(name)} } catch { partial = true; return }
      if (signal?.aborted) return
      const raw = entry.text
      if (typeof raw !== 'string' || raw.length > 1250000 || (size += raw.length) > 2400000) {
        partial = true
        return
      }
      const doc = entry.evidence ||= {...parse(raw),raw,path:name,blocks:[],ranges:new Map()}
      const {text,events,body} = doc
      if (paper && get?.prime) {
        const inputs = []
        for (const e of events) {
          if (e.start < body) continue
          if (stops.has(e.kind)) break
          if (e.kind !== 'input') continue
          const child = childPath(e.path)
          if (project.has(child) && !seen.has(child)) inputs.push(child)
        }
        if (inputs.length > 1) await get.prime(inputs.slice(0,96-seen.size))
      }
      let cursor = body
      if (!paper && !coordinate && name === root) {
        if (start < 0 || end < start || end > text.length) return
        const containing = events.find(e => e.start <= start && start < e.end)
        const section = events.filter(e => e.kind === 'section' && e.start <= start).at(-1)
        if (scope === 'selection') {
          if (start === end || containing && end <= containing.end && containing.kind !== 'abstract') return
          add(doc,start,end,'选区')
          return
        }
        if (containing?.kind === 'abstract') return abstract(doc,containing)
        if (scope === 'section' || containing?.kind === 'section') {
          if (!section || section.start < body) return
          scope = 'section'
          boundary = levels.indexOf(section.cmd)
          cursor = section.end
          heading = clean(text.slice(section.from,section.to)).slice(0,90)
        } else {
          if (start < body || containing && containing.kind !== 'input') return
          heading = section ? clean(text.slice(section.from,section.to)).slice(0,90) : ''
          const before = text.slice(0,start)
          const after = text.slice(end).search(/\n[ \t\0]*\n/)
          const gap = before.lastIndexOf('\n\n')
          const left = Math.max(body,section?.end || 0,gap < 0 ? 0 : gap+2,start-600)
          const right = Math.min(after < 0 ? text.length : end+after, end+900,
            events.find(e => e.start >= end && ['section','end','bibliography','appendix'].includes(e.kind))?.start ?? text.length)
          if (containing?.kind !== 'input') {
            let pos = left
            for (const e of events) {
              if (e.end <= pos || e.start >= right) continue
              add(doc,pos,Math.min(right,e.start),'定位段落')
              pos = e.end
            }
            add(doc,pos,right,'定位段落')
            return
          }
          cursor = containing.start
          boundary = -1
        }
      }
      for (const e of events) {
        if (stop || signal?.aborted) return
        if (paper && e.kind === 'title') add(doc,e.from,e.to,'标题')
        if (paper && e.kind === 'abstract') await abstract(doc,e)
        if (e.start < cursor) continue
        add(doc,cursor,e.start)
        cursor = e.end
        if (stops.has(e.kind)) return
        if (e.kind === 'appendix') { segment++; heading = '附录' }
        if (e.kind === 'section') {
          const depth = levels.indexOf(e.cmd)
          if (!paper && matched && (depth <= boundary || coordinate?.paragraph)) { stop = true; return }
          if (coordinate && !matched && depth >= 2 && depth <= 4 &&
              !/^\\[a-z]+\s*\*/i.test(text.slice(e.start,e.from))) {
            numbers[depth-2]++
            numbers.fill(0,depth-1)
            if (coordinate.parts.length === depth-1 && coordinate.parts.every((n,i) => numbers[i] === n)) {
              matched = true
              boundary = depth
            }
          }
          segment++
          heading = clean(text.slice(e.from,e.to)).slice(0,90)
        } else if (e.kind === 'input') {
          await include(e.path)
          if (scope === 'passage' && !coordinate && name === root) return
        }
      }
      if (!stop && !signal?.aborted) add(doc,cursor,text.length)
    }
    await visit(root)
    if (signal?.aborted) return {error:'讲解已取消。'}
    if (get?.verify && !await get.verify()) return {error:'引用文件已变化，请重新提问。'}
    if (coordinate && (partial || !matched || !candidates.length ||
        coordinate.parts.some(n=>n<1) || coordinate.paragraph === 0))
      return {error:'没有确认该节或段落的源码位置。请指定章节标题或文件与行号。'}
    if (!search && !candidates.some(c => c.role !== '标题')) return {error:missing}
    let pool = candidates, anchor
    if (follow) {
      anchor = candidates.find(c => c.doc.path === follow.path && c.block.at === follow.at &&
        c.block.text === follow.text && c.heading === follow.heading)
      if (!anchor) return {error:'上次引用的位置已经变化，请重新指定。'}
      pool = candidates.filter(c => c.segment === anchor.segment && c.role === anchor.role)
    }
    const terms = rank.terms(question)
    if (terms.length) {
      const scores = new Map()
      for (const c of pool) {
        if (c.block.index == null) continue
        if (!scores.has(c.doc)) {
          const engine = c.doc.rank ||= rank.create(c.doc.blocks)
          scores.set(c.doc,new Map(engine.search(question).map(hit=>[hit.index,hit.score])))
        }
        c.score = scores.get(c.doc).get(c.block.index) || 0
      }
      const direct = pool.filter(c => c.block.index == null)
      if (direct.length) for (const hit of rank.create(direct.map(c=>c.block)).search(question))
        direct[hit.index].score = hit.score
      // Section names may live in a parent file. Resolve that association
      // at traversal time, never bake a stale parent heading into a child.
      const names = [...new Set(pool.map(c=>c.heading).filter(Boolean))]
      const headings = new Map(rank.create(names.map(text=>({text}))).search(question)
        .map(hit=>[names[hit.index],hit.score]))
      for (const c of pool) c.score += .5*(headings.get(c.heading) || 0)
    }
    // Only local navigation lists matches. Keep neighbours and the tighter
    // excerpt limits below for the reader. Literal searches can also find
    // a title, short identifier or stop word that has no ranking tokens.
    const source = ({doc,block,role,heading},i) =>
      ({path:doc.path,line:lineAt(doc,block.at),at:block.at,end:block.until,
        excerpt:{id:'S'+(i+1),role, ...(heading ? {heading} : {}),text:block.text}})
    if (search) {
      const key = question.toLowerCase()
      const hits = coordinate ? pool : pool.filter(c => {
        if (c.block.text.toLowerCase().includes(key)) c.score += 1000
        else if (c.heading.toLowerCase().includes(key) || c.role === key) c.score += 100
        return c.score > 0
      }).sort((a,b)=>b.score-a.score)
      return {sources:hits.slice(0,12).map(source),partial,more:hits.length > 12}
    }
    const best = pool.filter(c => c.role !== '标题' && c.score > 0).sort((a,b)=>b.score-a.score)
    const targeted = best.length > 0 || !!anchor
    // A named topic with no matching body must not turn into a paper summary.
    if (paper && terms.length && !targeted &&
        !/概括|总结|主要贡献|解决.{0,6}问题|研究目的|局限|结论|summari[sz]e|overview|limitations?/i.test(question))
      return {error:'没有找到与问题对应的正文，请提供原文关键词或具体位置。'}
    const picked = new Set()
    let budget = targeted ? 2700 : 6000
    function pick(c) {
      if (!c || picked.has(c) || picked.size >= (targeted ? 4 : paper ? 7 : 5)) return
      const cost = c.block.text.length+c.heading.length
      if (cost > budget) return
      budget -= cost
      picked.add(c)
    }
    const primary = anchor || best[0]
    if (targeted) {
      pick(primary)
      for (const c of best.slice(0,2)) pick(c)
      // Keep immediate qualifications, never jump into a peer section.
      const i = pool.indexOf(primary)
      for (const c of [pool[i+1],pool[i-1]])
        if (c && c.segment === primary.segment && c.role === primary.role && c.doc === primary.doc) pick(c)
      for (const c of best) pick(c)
    } else {
      if (paper) {
        for (const role of ['标题','摘要','结论','引言','方法','实验','局限']) pick(pool.find(c => c.role === role))
      } else pick(pool.find(c=>c.focus))
      for (const c of pool) pick(c)
    }
    const ordered = targeted ? [...picked] : pool.filter(c => picked.has(c))
    const sources = ordered.map(source)
    return {scope,sources,partial:partial || picked.size < candidates.length,files:seen.size,
      anchor:primary && {path:primary.doc.path,at:primary.block.at,heading:primary.heading,text:primary.block.text}}
  }

  // A literal mismatch warning, not a semantic verifier. Never treat the
  // assistant transcript as user input or trigger an action from it.
  function check(answer,evidence) {
    const refs = [...answer.matchAll(/\bS(\d+)\b/gi)].map(m => 'S'+m[1])
    const bad = refs.find(id => !evidence.some(item => item.id === id))
    if (bad) return '回答引用了不存在的 '+bad+'，请核对摘录。'
    const numbers = s => s.replace(/\\%/g,'%').replace(/(\d)\s+%/g,'$1%').match(/\d+(?:[.,]\d+)*%?/g) || []
    const present = new Set(numbers(evidence.map(e => (e.heading || '')+' '+e.text).join(' ')))
    const missing = numbers(answer.replace(/\bS\d+\b/gi,'')).find(n =>
      (n.includes('%') || n.includes('.') || n.length >= 2) && !present.has(n))
    return missing ? '摘录中未找到数字 '+missing+'，请核对原文。' : ''
  }
  const lib = {collect,check}
  if (typeof module !== 'undefined') module.exports = lib
  else window.VoiceEvidence = lib
})()
