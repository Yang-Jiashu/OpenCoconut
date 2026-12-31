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
  function keywords(question) {
    const words = question.toLowerCase().match(/[a-z0-9][\w.-]+|[\u3400-\u9fff]{2,}/g) || []
    const keys = new Set()
    for (const word of words) {
      if (/^[a-z0-9]/.test(word)) keys.add(word)
      else for (let i=0; i<word.length-1; i++) keys.add(word.slice(i,i+2))
      if (keys.size >= 24) break
    }
    return [...keys].slice(0,24)
  }

  async function collect({scope,question = '',main,files,path,start = 0,end = start,read,signal}) {
    const paper = scope === 'paper', root = paper ? main : path
    const project = new Set(files.filter(safe)), seen = new Set(), keys = keywords(question)
    const folder = main?.slice(0,main.lastIndexOf('/')+1) || ''
    let size = 0, partial = false, stop = false, boundary, heading = ''
    const candidates = []
    async function include(path) {
      const ref = path?.replace(/^\.\//,'') || ''
      const child = /\.(tex|ltx)$/i.test(ref) ? ref : ref+'.tex'
      if (safe(child)) await visit(folder+child)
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
      if (to <= from) return
      // Prefer complete sentences. Never concatenate distant paragraphs into
      // a single claim or let a large appendix displace the conclusion.
      const {text,path} = doc
      const limit = paper ? 740 : 1020
      while (from < to) {
        if (candidates.length >= 6000) { partial = true; return }
        let until = Math.min(to,from+limit)
        if (until < to) {
          const chunk = text.slice(from,until)
          const cut = Math.max(chunk.lastIndexOf('. '),chunk.lastIndexOf('。'),chunk.lastIndexOf('\n'))
          if (cut > limit/2) until = from+cut+1
        }
        const raw = text.slice(from,until), value = clean(raw)
        if (value && (role === '标题' || /[\p{L}\d]/u.test(value.replace(/\\[A-Za-z@]+/g,'')))) {
          const focus = path === root && !paper && from <= start && start < until
          const lower = value.toLowerCase()
          const score = keys.reduce((n,w) => n + Number(lower.includes(w)),0)
          candidates.push({path,at:from+raw.search(/[^\s\0]/),doc,role,heading,text:value,score,focus})
        }
        from = until
      }
    }

    async function visit(name) {
      if (signal?.aborted || stop) return
      if (!project.has(name) || seen.has(name) || seen.size >= 64 || size >= 2400000) {
        partial = true
        return
      }
      seen.add(name)
      let raw
      try { raw = await read(name) } catch { partial = true; return }
      if (signal?.aborted) return
      if (typeof raw !== 'string' || raw.length > 1250000 || (size += raw.length) > 2400000) {
        partial = true
        return
      }
      const doc = {...parse(raw),path:name}
      const {text,events,body} = doc
      let cursor = body
      if (!paper && name === root) {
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
        if (['end','bibliography','printbibliography','appendix'].includes(e.kind)) return
        if (e.kind === 'section') {
          if (!paper && levels.indexOf(e.cmd) <= boundary) { stop = true; return }
          heading = clean(text.slice(e.from,e.to)).slice(0,90)
        } else if (e.kind === 'input') {
          await include(e.path)
          if (scope === 'passage' && name === root) return
        }
      }
      if (!stop && !signal?.aborted) add(doc,cursor,text.length)
    }
    await visit(root)
    if (signal?.aborted) return {error:'讲解已取消。'}
    if (!candidates.some(c => c.role !== '标题')) return {error:missing}
    const ranked = candidates.slice().sort((a,b) => Number(b.focus)-Number(a.focus) || b.score-a.score)
    const picked = new Set()
    function pick(item) {
      if (item && picked.size < (paper ? 7 : 5)) picked.add(item)
    }
    if (paper) {
      for (const role of ['标题','摘要','结论','引言','方法','实验','局限']) pick(ranked.find(c => c.role === role))
    } else pick(candidates[0])
    for (const c of ranked) pick(c)
    const sources = candidates.filter(c => picked.has(c)).map(({doc,path,at,role,heading,text},i) =>
      ({path,line:1+(doc.text.slice(0,at).match(/\n/g) || []).length,
        excerpt:{id:'S'+(i+1),role, ...(heading ? {heading} : {}), text}}))
    return {scope, sources, partial:partial || picked.size < candidates.length}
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
