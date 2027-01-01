'use strict'
// Read-only physical addresses in one compiled edition. Resolve the actual
// link rectangle or printed line. Never follow a URL or execute PDF actions.
;(() => {
  const pdf = typeof module !== 'undefined' ? require('./voice-pdf') : window.VoicePDF
  const documents = new WeakMap()
  const positive = n => Number.isSafeInteger(n) && n>0
  const valid = (doc,n) => positive(n) && n<=doc.numPages
  const MAX_SCAN = 256, MAX_LINKS = 1500, MAX_DESTS = 20000
  const clean = s => s.normalize('NFKC').replace(/[\u00ad\u200b]/g,'').replace(/\s+/g,' ').trim().toLowerCase()
  const clamp = n => Math.max(0,Math.min(1,n))
  const cancelled = {error:'PDF 或提问已变化，请重新指定。'}
  const truncated = {error:'本页文字或链接过多，无法完整核对位置。'}
  const cite = /^cite[.:][^\s]{1,400}$/i
  const heading = /^(?:(?:[0-9]+(?:\.\d+)*|[ivx]+)[.、:]?\s*)?(?:references|bibliography|references cited|literature cited|works cited|参考文献|參考文獻|引用文献)[:.]?$/i
  const rect = l => [l.left,clamp(l.base-l.size),l.right,clamp(l.base+l.size*.2)]
  const hit = (page,line,basis='text') => ({page,box:rect(line),text:line.text.slice(0,240),basis})
  const check = active => { if (!active()) throw cancelled }
  function state(doc) {
    if (!documents.has(doc)) documents.set(doc,{annotations:new Map()})
    return documents.get(doc)
  }
  async function lines(ctx,page,sheet,scan=false) {
    const data = await pdf.pageLayout({...ctx,page,scan,sheet})
    check(ctx.active)
    if (data.partial) throw truncated
    return data.lines.filter(l=>l.right>l.left && l.base>0)
  }
  function safeURL(s) {
    if (typeof s !== 'string' || s.length>2048 || !/^https?:\/\//i.test(s) ||
        /[\s\\\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069<>]/.test(s)) return
    try {
      const u = new URL(s)
      if (u.hostname && !u.username && !u.password) return u.href
    } catch { /* malformed address */ }
  }
  function rectangle(view,coords) {
    if (!Array.isArray(coords) || coords.length!==4 || !coords.every(Number.isFinite)) return
    const [x,y] = view.convertToViewportPoint(coords[0],coords[1])
    const [u,v] = view.convertToViewportPoint(coords[2],coords[3])
    const box = [Math.min(x,u)/view.width,Math.min(y,v)/view.height,
      Math.max(x,u)/view.width,Math.max(y,v)/view.height].map(clamp)
    if (box[0]<box[2] && box[1]<box[3]) return box
  }
  const overlap = (a,b) => a[0]<b[2] && a[2]>b[0] && a[1]<b[3] && a[3]>b[1]
  const order = (a,b) => Math.abs(a.box[1]-b.box[1])<.002 ? a.box[0]-b.box[0] : a.box[1]-b.box[1]
  async function linked(ctx,page,scan=false) {
    const {doc,cache,active} = ctx
    check(active)
    const cached = cache.annotations.get(page)
    if (cached) return cached
    const sheet = await doc.getPage(page)
    check(active)
    const view = sheet.getViewport({scale:1})
    const [rows,notes] = await Promise.all([lines(ctx,page,sheet,scan),sheet.getAnnotations?.({intent:'display'})])
    check(active)
    if (notes?.length>MAX_LINKS) throw truncated
    const links = []
    for (const note of notes || []) {
      if (note.subtype!=='Link') continue
      const url = safeURL(note.url)
      const dest = typeof note.dest==='string' && cite.test(note.dest) && note.dest
      const box = rectangle(view,note.rect)
      if (!box || (!url && !dest)) continue
      const row = rows.find(l=>overlap(rect(l),box) && l.base-l.size/2>=box[1] && l.base-l.size/2<=box[3])
      const text = row?.text || url || '正文引文'
      links.push({page,box,basis:'annotation',text:text.slice(0,240),...(url ? {url} : {dest})})
    }
    links.sort(order)
    // Only keep a few compact sets of links alongside VoicePDF's text cache.
    if (cache.annotations.size>=4) cache.annotations.delete(cache.annotations.keys().next().value)
    cache.annotations.set(page,{links,rows})
    return {links,rows}
  }
  const labels = {
    website:/\b(?:web\s*site|home\s*page)\b|网站|网址|官网|主页|主頁|網站|網址/i,
    date:/^(?:date|published|publication date|日期|发布日期|出版日期|发表日期|日期栏)\s*[:：]/i,
    author:/^(?:authors?|作者|作者名)\s*[:：]/i,
    title:/^(?:title|标题|题目)\s*[:：]/i
  }
  function fieldName(query) {
    if (/^(?:date|日期|发布日期|出版日期|发表日期|日期栏)$/.test(query)) return 'date'
    if (/^(?:authors?|作者|作者名)$/.test(query)) return 'author'
    if (/^(?:title|标题|题目)$/.test(query)) return 'title'
  }
  function choose(found,ordinal,what) {
    if (!found.length) return {error:'在指定页未找到匹配的'+what+'。'}
    if (!ordinal && found.length>1) return {error:'本页匹配到 '+found.length+' 处'+what+'，请指定第几处。'}
    return found[(ordinal || 1)-1] || {error:'本页匹配到 '+found.length+' 处'+what+'，请核对序号。'}
  }
  async function link(ctx,{page,ordinal},query) {
    const {links,rows} = await linked(ctx,page)
    const ext = links.filter(l=>l.url)
    // Some PDF generators leave URLs as literal text without annotations.
    for (const row of rows) {
      for (const m of row.text.matchAll(/https?:\/\/[^\s<>"，。；]+/ig)) {
        const url = safeURL(m[0].replace(/[.,;:!?]+$/,''))
        if (!url || ext.some(l=>l.basis==='annotation' && overlap(l.box,rect(row)))) continue
        if (ext.length>=MAX_LINKS) throw truncated
        ext.push({...hit(page,row),url})
      }
    }
    const matches = value => ['website','项目主页','项目地址','项目网站'].includes(query) ? labels.website.test(value) :
      ['源码','代码','代码仓库','项目源码'].includes(query) ? /\b(?:code|source|github|gitlab)\b|源码|代码/i.test(value) :
      clean(value).includes(query)
    const found = ext.sort(order).filter(item=>{
      if (!query || matches(item.url)) return true
      // A label can be a separate run immediately to the left of a link.
      // Never attach one row's label to a different row or a second URL.
      const box = item.box
      return rows.some(l=>matches(l.text) && l.base-.5*l.size>=box[1] && l.base-.5*l.size<=box[3] &&
        l.left<box[2] && l.right>=box[0]-.04)
    })
    return choose(found,ordinal,'链接')
  }
  async function text(ctx,target,query) {
    const {page,ordinal} = target
    const rows = await lines(ctx,page)
    const field = target.field && fieldName(query)
    let found = rows.filter(l=>field ? labels[field].test(clean(l.text)) : clean(l.text).includes(query))
    if (!found.length && page===1 && ['author','title'].includes(field) && ctx.doc.getMetadata) {
      const meta = await ctx.doc.getMetadata()
      check(ctx.active)
      const key = field==='author' ? 'Author' : 'Title'
      const value = meta?.info?.[key]
      if (typeof value==='string' && clean(value).length>=3)
        found = rows.filter(l=>clean(l.text)===clean(value))
    }
    return choose(found.map(l=>hit(page,l)),ordinal,'文字')
  }

  async function pageOf(ctx,ref) {
    check(ctx.active)
    const index = Number.isInteger(ref) ? ref :
      positive(ref?.num) && ctx.doc.getPageIndex ? await ctx.doc.getPageIndex(ref) : -1
    check(ctx.active)
    if (Number.isInteger(index) && valid(ctx.doc,index+1)) return index+1
  }
  async function destination(ctx,dest) {
    if (typeof dest==='string') dest = ctx.doc.getDestination ?
      await ctx.doc.getDestination(dest) : (await ctx.doc.getDestinations?.())?.[dest]
    check(ctx.active)
    if (!Array.isArray(dest)) return
    const page = await pageOf(ctx,dest[0])
    if (page) return {page,dest}
  }
  // PDF references are physical page objects. Deduplicate by reference,
  // never by alphabetical citation key, printed page label or object order.
  async function citedPages(ctx) {
    const {doc,cache,active} = ctx
    if (cache.cited) return cache.cited
    check(active)
    const dests = await doc.getDestinations?.()
    check(active)
    const refs = new Map()
    let count = 0
    for (const key in dests) {
      if (++count>MAX_DESTS || refs.size>MAX_SCAN) return new Set()
      if (!Object.hasOwn(dests,key) || !cite.test(key)) continue
      const ref = dests[key]?.[0]
      if (Number.isInteger(ref)) refs.set(ref,ref)
      else if (positive(ref?.num)) refs.set(ref.num+':'+(ref.gen||0),ref)
    }
    const pages = [], list = [...refs.values()]
    for (let i=0;i<list.length;i+=8) {
      check(active)
      const batch = await Promise.all(list.slice(i,i+8).map(r=>pageOf(ctx,r)))
      if (!batch.every(Boolean)) return new Set()
      pages.push(...batch)
    }
    return cache.cited = new Set(pages.sort((a,b)=>a-b))
  }
  async function bookmark(ctx) {
    const items = (await ctx.doc.getOutline?.() || []).slice(0,4001), matches = []
    check(ctx.active)
    for (let i=0;i<items.length && items.length<=4000;i++) {
      const item = items[i]
      if (item?.dest && !item.url && heading.test(clean(item.title || ''))) matches.push(item.dest)
      if (item?.items?.length) items.push(...item.items.slice(0,4001))
    }
    if (items.length<=4000 && matches.length===1) return (await destination(ctx,matches[0]))?.page
  }
  function title(rows) {
    if (rows.some(l=>/^(?:table of contents|contents|目录|目錄)$/i.test(clean(l.text)))) return
    return rows.find(l=>heading.test(clean(l.text).replace(/\s+(?=[文献獻考])/g,'')) &&
      !rows.some(r=>r.left>l.right && Math.abs(r.base-l.base)<.004 && /^[.·…\s]*\d+$/.test(r.text)))
  }
  async function bibliography(ctx,ordinal=1) {
    const {doc,active,cache} = ctx
    if (!cache.bib) {
      const outline = await bookmark(ctx)
      const from = outline || (await citedPages(ctx)).values().next().value
      const end = from || Math.min(MAX_SCAN,doc.numPages)
      for (let page=from || 1;page<=end;page++) {
        check(active)
        const rows = await lines(ctx,page,undefined,!from)
        const label = title(rows)
        if (label) {
          cache.bib = hit(page,label,'heading')
          break
        }
        // With no printed heading, a bookmark or explicit citation names
        // the page only. Do not present arbitrary body text as the title.
        if (from) {
          cache.bib = {page,box:[0,0,1,1],text:outline ? 'PDF 书签指向此页' : '首个文献目标位于此页',
            basis:outline ? 'outline' : 'destination'}
          break
        }
        if (page%6===0) await new Promise(ok=>setTimeout(ok,0))
      }
    }
    if (!cache.bib) return {error:'未找到参考文献标题或可靠的 PDF 引用目标。'}
    if (ordinal===1) return cache.bib
    const page = cache.bib.page+ordinal-1
    if (valid(doc,page) && (await citedPages(ctx)).has(page)) {
      const rows = await lines(ctx,page)
      const body = rows.find(l=>l.text.length>10 && l.base>.045 && l.base<.93)
      if (body) return hit(page,body,'destination')
      return {page,box:[0,0,1,1],text:'文献目标位于此页',basis:'destination'}
    }
    return {error:'无法确认参考文献第 '+ordinal+' 页的位置，请核对序号。'}
  }

  // A cite.* link is distinct from a table/link/footnote destination.
  // Only use plain author-year notation or numbered brackets as a fallback.
  const printed = /(?:\([A-Z][\p{L}’'-]+, |\b[A-Z][\p{L}’'-]+(?:(?: et al\.| and [A-Z][\p{L}’'-]+), | (?:et al\. )?\())(?:19|20)\d\d[a-z]?\b|(?:^|[\s(])\[[1-9]\d{0,3}(?:\s*[,–-]\s*\d{1,4})*\]/u
  async function citation(ctx,entry) {
    const {cache,doc,active} = ctx
    if (!cache.first) {
      for (let page=1;page<=Math.min(MAX_SCAN,doc.numPages);page++) {
        const {links,rows} = await linked(ctx,page,true)
        check(active)
        const stop = title(rows)
        const found = links.find(l=>l.dest && (!stop || l.box[1]<stop.base))
        if (found) {
          cache.first = found
          break
        }
        const row = rows.find(l=>(!stop || l.base<stop.base) && printed.test(l.text))
        if (row) {
          cache.first = hit(page,row)
          break
        }
        if (stop) break
        if (page%6===0) await new Promise(ok=>setTimeout(ok,0))
      }
    }
    if (!cache.first) return {error:'正文中未找到可靠的文献引用。'}
    if (!entry) return cache.first
    if (cache.entry) return cache.entry
    const target = cache.first.dest && await destination(ctx,cache.first.dest)
    if (target) {
      const {page,dest} = target
      const type = dest[1]?.name
      const y = type==='XYZ' ? dest[3] : type==='FitH' ? dest[2] : null
      if (Number.isFinite(y)) {
        const sheet = await doc.getPage(page)
        check(active)
        const view = sheet.getViewport({scale:1})
        const x = type==='XYZ' && Number.isFinite(dest[2]) ? dest[2] : null
        const [left,top] = view.convertToViewportPoint(x??0,y)
        const rows = await lines(ctx,page,sheet)
        const nearby = rows.filter(l=>l.base>=top/view.height-.002 && l.base<=top/view.height+.035 &&
          (x===null || Math.abs(l.left-left/view.width)<.08))
        if (nearby.length && !nearby.slice(1).some(l=>Math.abs(l.base-nearby[0].base)<.003))
          return cache.entry = hit(page,nearby[0],'destination')
      }
    }
    return {error:'已找到正文首次引用，但没有可核对的文献条目坐标。'}
  }

  async function resolve({doc,target={},active=()=>true}) {
    if (!active()) return cancelled
    if (!positive(doc?.numPages)) return {error:'请先编译出完整 PDF。'}
    const {kind,page,ordinal} = target || {}
    if (ordinal!=null && !positive(ordinal)) return {error:'请指定有效序号。'}
    const ctx = {doc,active,cache:state(doc)}
    try {
      let result
      if (kind==='link' || kind==='text') {
        if (!valid(doc,page)) return {error:'请指定 1 到 '+doc.numPages+' 之间的 PDF 页码。'}
        const query = clean(target.query??'')
        if (query.length>200 || kind==='text' && !query) return {error:'请指定不超过 200 字的关键词。'}
        result = kind==='link' ? await link(ctx,target,query) : await text(ctx,target,query)
      } else if (kind==='bibliography') result = await bibliography(ctx,ordinal)
      else if (['citation','citationEntry'].includes(kind) && (!ordinal || ordinal===1))
        result = await citation(ctx,kind==='citationEntry')
      else return {error:'请明确要定位的 PDF 内容。'}
      check(active)
      if (result.error) return result
      const copy = {...result,box:result.box.slice()}
      delete copy.dest
      return copy
    } catch (err) {
      if (err===truncated && active()) return truncated
      return !active() || err===cancelled ? cancelled : {error:'无法核对 PDF 文字或链接位置，请重新编译后再试。'}
    }
  }
  const api = {resolve}
  if (typeof module!=='undefined') module.exports = api
  else window.VoicePDFIndex = api
})()
