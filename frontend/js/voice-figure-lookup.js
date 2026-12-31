'use strict'
// TeX has two orders: a float's source position and the number assigned by
// LaTeX. Never turn a source array index or printed page into a PDF address.
;(() => {
  const normalized = value => (value || '').replace(/\\(?:protect|relax)\b/g,'')
    .replace(/\\(?:textbf|textit|emph|textnormal)\s*(?=\{)/g,'')
    .replace(/[{}\s~]/g,'')
  const stale = {error:'论文已变化，请重新编译后再定位插图。'}
  const ambiguous = {ambiguous:true,error:'该图号对应多处，请指定 PDF 页码或使用源码标签定位。'}

  function bind({figures,partial},rows,row) {
    let matches
    if (row.label) {
      if (rows.some(r=>r !== row && r.label === row.label)) return ambiguous
      matches = figures.filter(f=>f.label === row.label)
    } else {
      const text = normalized(row.caption)
      if (!text || rows.some(r=>r !== row && normalized(r.caption) === text)) return null
      matches = figures.filter(f=>normalized(f.shortCaption || f.caption) === text)
    }
    if (matches.length !== 1) return null
    // A dynamic include elsewhere invalidates a source ordinal. An exact
    // compiled label AND matching caption still identify a local definition.
    if (partial && (!row.label || !row.caption ||
        normalized(matches[0].shortCaption || matches[0].caption) !== normalized(row.caption))) return null
    const number = /^[1-9]\d{0,3}$/.test(row.number) ? Number(row.number) : undefined
    return {source:matches[0],number,printed:row.number}
  }

  function match(index,rows,target,locate) {
    const {figures,partial} = index
    const {figure,ordinal,page} = target
    if (index.error) return {error:index.error}
    if (!figures.length || !figure && !ordinal) return null
    // A global ordinal refers to the compiled list when available. A page
    // ordinal always has to be resolved on that page first.
    if (ordinal && page) return null
    if (!rows.length) return !partial && ordinal && figures[ordinal-1] ? {source:figures[ordinal-1]} : null
    if (ordinal) {
      // caption[] or list=false may suppress a numbered float in the list.
      // If the list is shorter, only report its number after matching the
      // actual source definition. A partial traversal cannot supply order.
      let row = rows[ordinal-1]
      if (rows.length < figures.length) {
        const source = figures[ordinal-1]
        if (partial || !source) return null
        const candidates = rows.filter(r => r.label ? r.label === source.label :
          normalized(r.caption) === normalized(source.shortCaption || source.caption))
        if (candidates.length !== 1) return {source}
        row = candidates[0]
      }
      if (!row) return null
      const found = bind(index,rows,row)
      // Retain this exact list position on follow-up. The printed number
      // may restart in the appendix or in a new chapter.
      if (found?.source && rows.some(r => r !== row && r.number === row.number))
        return {...found,ordinal}
      return found
    }
    const records = rows.filter(r => r.number === String(figure))
    if (records.length < 2) return records.length ? bind(index,rows,records[0]) : null
    if (!page || !locate) return ambiguous
    let selected
    for (const row of records) {
      const candidate = bind(index,rows,row)
      const hit = candidate?.source && locate(candidate.source)
      if (!hit) return ambiguous
      if (hit.page !== page) continue
      if (selected) return ambiguous
      selected = candidate
    }
    return selected || null
  }

  // Only anchors within the environment count. A neighbouring prose line
  // can be many pages away after TeX floats a figure.
  function physical(source,map,numPages) {
    let page
    const points = []
    for (const [line,n,x,y] of map?.[source.path] || []) {
      if (line < source.line || line > source.endLine || n < 1 || n > numPages) continue
      if (page && page !== n) return null
      page = n
      if (line === source.captionLine) points.push([x,y])
    }
    return page ? {page,points} : null
  }

  async function read({documents,doc,path,signal,target,token}) {
    const get = documents.open(doc,path,signal)
    const [index,compiled] = await Promise.all([
      window.VoiceFigures.collect({main:doc.main,files:doc.files,get,signal}),
      token ? api('voiceFigureLabels',{id:doc.id,token},null,signal) : null
    ])
    if (signal.aborted || compiled?.stale) return stale
    const rows = compiled?.figures || []
    let found = match(index,rows,target)
    if (found?.ambiguous && target.page && token) {
      const map = await window.sourceMapForBuild(token).catch(()=>null)
      if (signal.aborted) return stale
      if (map) found = match(index,rows,target,f => physical(f,map,preview.doc?.numPages || 0))
    }
    if (!found || found.error) return found
    return {...found,verify:() => get.verify(true)}
  }

  // Never substitute a number in a paragraph citing more than one object.
  const referenceText = (ref,printed) => printed && ref.single ?
    ref.text.replace(/\\(?:[Aa]uto|[cCvV]|[Ff]ig)?ref\b/g,printed) : ref.text
  const lib = {match,physical,read,referenceText}
  if (typeof module !== 'undefined') module.exports = lib
  else window.VoiceFigureLookup = lib
})()
