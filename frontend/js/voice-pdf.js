'use strict'
// Search the compiled PDF, where TeX has already numbered and floated figures.
// Keep only a small window of page text and a compact per-document index.
;(() => {
  const documents = new WeakMap()
  const MAX_SCAN = 256, MAX_ITEMS = 6000, MAX_CHARS = 64000, MAX_PAGES = 6
  const cancelled = {error:'PDF 或提问已变化，请重新指定。'}
  const regions = {
    'top-left':[0,0,.55,.55], 'top-right':[.45,0,1,.55],
    'bottom-left':[0,.45,.55,1], 'bottom-right':[.45,.45,1,1],
    top:[0,0,1,.55], bottom:[0,.45,1,1], left:[0,0,.55,1], right:[.45,0,1,1],
    center:[.2,.2,.8,.8]
  }
  const clamp = x => Math.max(0,Math.min(1,x))
  const middle = line => (line.left+line.right)/2
  const positive = x => Number.isSafeInteger(x) && x > 0

  // Captions need a label and separator at the start of a line. Do not index
  // prose citations, subfigures (2a) or appendix/chapter numbers as Figure 2.
  function printed(text) {
    const match = /^(figure|fig\.?|图)\s*([1-9]\d{0,3})(.*)$/i.exec(text.normalize('NFKC'))
    if (!match) return
    const rest = match[3]
    if (/^\s*(?:[:：、|—–]|[.．](?!\d)|-\s)/.test(rest) ||
        match[1] === '图' && /^\s+[\u3400-\u9fff]/.test(rest) &&
        !/^\s*(?:所示|中的?|是|为|显示|展示|给出|指出|表明|描述|说明|可见|列出)/.test(rest))
      return Number(match[2])
  }

  function layout(items,view) {
    const runs = [], lines = []
    let chars = 0, partial = items.length > MAX_ITEMS
    for (let i=0;i<Math.min(items.length,MAX_ITEMS);i++) {
      const item = items[i]
      if (!item.str || !item.transform) continue
      chars += item.str.length
      if (chars > MAX_CHARS) { partial = true; break }
      const text = item.str.replace(/[\s\u0000-\u001f\u202a-\u202e\u2066-\u2069]+/g,' ').trim()
      if (!text) continue
      const [a,b,,,x,y] = item.transform
      const scale = Math.hypot(a,b) || 1
      const [left,baseline] = view.convertToViewportPoint(x,y)
      const [right,end] = view.convertToViewportPoint(x+item.width*a/scale,y+item.width*b/scale)
      const h = Math.max(1,item.height || scale)
      if (![left,baseline,right,end,h].every(Number.isFinite) || baseline < 0 || baseline > view.height ||
          Math.max(left,right) < 0 || Math.min(left,right) > view.width) continue
      runs.push({text,x:Math.min(left,right),end:Math.max(left,right),y:baseline,h})
    }
    // A different font, link or math span can split even "Figure 1:" into
    // several runs. Reassemble only neighbours sharing a physical baseline.
    runs.sort((a,b) => a.y-b.y)
    for (let i=0;i<runs.length;) {
      let j = i+1
      while (j<runs.length && runs[j].y-runs[i].y <= Math.min(2,runs[i].h*.22)) j++
      const row = runs.slice(i,j).sort((a,b) => a.x-b.x)
      let current
      for (const run of row) {
        const em = current && Math.min(current.h,run.h)
        const gap = current && run.x-current.end
        if (!current || gap > .9*em || gap < -.5*em) {
          current = {...run}
          lines.push(current)
        } else {
          current.text += (gap > .13*em ? ' ' : '')+run.text
          current.end = Math.max(current.end,run.end)
          current.h = Math.max(current.h,run.h)
        }
      }
      i = j
    }
    for (const line of lines) {
      line.left = clamp(line.x/view.width)
      line.right = clamp(line.end/view.width)
      line.base = line.y/view.height
      line.size = line.h/view.height
      line.number = printed(line.text)
    }
    return {lines,figures:lines.filter(line => line.number),partial}
  }

  async function pageText(doc,page,cache,active) {
    const data = cache.text.get(page)
    if (data) return data
    const sheet = await doc.getPage(page)
    if (!active()) return
    const content = await sheet.getTextContent()
    if (!active()) return
    const parsed = layout(content.items,sheet.getViewport({scale:1}))
    if (!sheet.getOperatorList) parsed.graphics = []
    if (cache.text.size >= MAX_PAGES) cache.text.delete(cache.text.keys().next().value)
    cache.text.set(page,parsed)
    if (page <= MAX_SCAN) cache.index.set(page,{numbers:parsed.figures.map(f => f.number),partial:parsed.partial})
    return parsed
  }

  // Only inspect operators on the selected page, never during the caption
  // scan. Retain rectangles only. PDF.js and the viewer own the image buffers
  // and page cleanup, which may be running concurrently with this request.
  async function graphics(doc,page,data,active) {
    const {OPS,Util} = globalThis.pdfjsLib || {}
    if (data.graphics || !OPS || !Util) return
    try {
      const sheet = await doc.getPage(page)
      if (!active()) return
      const {width,height,transform} = sheet.getViewport({scale:1})
      const {fnArray,argsArray} = await sheet.getOperatorList()
      if (!active() || fnArray.length > 100000) return
      const stack = [], bounds = []
      let matrix = transform
      for (let i=0;i<fnArray.length;i++) {
        const op = fnArray[i], args = argsArray[i]
        let rect
        if (op === OPS.save) stack.push(matrix)
        else if (op === OPS.restore || op === OPS.paintFormXObjectEnd) {
          if (!stack.length) return
          matrix = stack.pop()
        } else if (op === OPS.transform) matrix = Util.transform(matrix,args)
        else if (op === OPS.paintFormXObjectBegin) {
          stack.push(matrix)
          if (args[0]) matrix = Util.transform(matrix,args[0])
          rect = args[1]
        } else if (op === OPS.paintImageXObject || op === OPS.paintInlineImageXObject)
          rect = [0,0,1,1]
        if (!rect) continue
        const box = Util.getAxialAlignedBoundingBox(rect,matrix).map((v,i) => clamp(v/(i%2 ? height : width)))
        if (box.every(Number.isFinite) && box[2]-box[0]>.08 && box[3]-box[1]>.035)
          bounds.push(box)
        if (bounds.length>256) return
      }
      data.graphics = bounds
    } catch { /* An unreadable or evicted operator list leaves the text estimate intact. */ }
  }

  function column(lines,caption) {
    const left = caption.right <= .5, right = caption.left >= .5
    // Short left-aligned captions can also belong to full-width figures.
    // Require evidence for a second column before clipping at the gutter.
    if ((left || right) && lines.some(l => Math.abs(l.base-caption.base)<.32 &&
        (left ? l.left >= .5 : l.right <= .5) && (l.number || l.text.length>14)))
      return left ? [0,.5] : [.5,1]
    return [0,1]
  }

  function figureArea({lines,graphics = []},caption) {
    const [left,right] = column(lines,caption)
    const same = lines.filter(l => middle(l) >= left && middle(l) < right)
    const after = same.filter(l => l.base > caption.base)
    let label = caption.text, bottom = caption.base
    for (const line of after) {
      if (line.number || line.base-bottom > caption.size*1.6 || line.base-bottom < caption.size*.45 ||
          Math.abs(line.left-caption.left) > .025 || Math.abs(line.h-caption.h) > caption.h*.22 ||
          label.length+line.text.length >= 600) break
      label += ' '+line.text
      bottom = line.base
    }
    const before = same.filter(l => l.base < caption.base-caption.size*.45)
    // Stop at another caption or a block of body text. Allow the graphic to
    // be completely vector-based, with no extractable glyphs of its own.
    const stop = before.findLastIndex((l,i) => {
      if (l.number) return true
      const prev = before[i-1]
      return prev && l.base-prev.base > l.size*.5 && l.base-prev.base < l.size*1.65 &&
        Math.abs(l.left-prev.left)<.05 && prev.text.length>28
    })
    const candidates = before.slice(stop+1)
    let top = stop >= 0 ? before[stop].base+.002 : 0
    // Report an isolated heading only. Aligned legends, page numbers and
    // prose references at the top of a column are not titles of the chart.
    const head = candidates.find((l,i) => l.text.length>1 && l.text.length<=150 &&
      !/^\d+$|[.!?。！？-]$|\bfig(?:ure)?\.?\s*\d/i.test(l.text) &&
      (l.h >= caption.h*1.1 || Math.abs(middle(l)-(left+right)/2) < (right-left)*.16) &&
      (!i || l.base-candidates[i-1].base > Math.max(.075,l.size*4)) &&
      (i+1===candidates.length || candidates[i+1].base-l.base > l.size*1.55))
    let above = head?.text.slice(0,200) || ''
    if (head && (head.base+head.size*4 < caption.base || candidates.some(l => l.base > head.base+head.size)))
      top = Math.max(top,head.base-head.size*2.5)
    const end = clamp(bottom+caption.size*.7)
    const bodyEnd = caption.base-caption.size
    // Association is deliberately strict. A row of subfigures, overlapping
    // logos or a distant unrelated image must not displace the whole chart.
    const near = graphics.filter(([x,y,r,b]) => x>=left-.01 && r<=right+.01 &&
      b>=bodyEnd-.07 && b<=bodyEnd+.01 && y >= (stop>=0 ? before[stop].base : 0))
    if (near.length===1 && near[0][2]>caption.left && near[0][0]<caption.right) {
      const [x,y,r,b] = near[0]
      if (!head || head.base > y+.005 || y-head.base>.08) above = ''
      const box = [Math.min(x,caption.left,above ? head.left : 1)-.016,
        Math.min(y,above ? head.base-head.size : 1)-.016,
        Math.max(r,caption.right,above ? head.right : 0)+.016,end].map(clamp)
      return {caption:label.slice(0,600),above,box,body:[x,y,r,b]}
    }
    return {caption:label.slice(0,600),above,body:[left,top,right,bodyEnd],
      box:[left,clamp(top),right,end]}
  }

  function detail(page,data,idx,region) {
    const figure = data.figures[idx]
    const area = figure && figureArea(data,figure)
    let box = area?.box || [0,0,1,1]
    if (region) {
      const [x,y,right,bottom] = area?.body || box
      const width = right-x, height = Math.max(.001,bottom-y)
      box = regions[region].map((v,i) => clamp(i%2 ? y+height*v : x+width*v))
    }
    const [x0,y0,x1,y1] = box
    let length = 0, partial = data.partial
    const labels = []
    for (const line of data.lines) {
      const x = middle(line), y = line.base-line.size*.4
      if (x<x0 || x>x1 || y<y0 || y>y1 || figure && line.base>=figure.base) continue
      if (labels.length>=48 || length+line.text.length>2400) { partial = true; break }
      labels.push(line.text)
      length += line.text.length
    }
    return {page,box,caption:area?.caption || '',above:area?.above || '',labels,partial,
      textMissing:!data.lines.length,
      ...(figure ? {figure:figure.number,figureBox:area.box,estimated:true} : {})}
  }

  async function resolve({doc,target = {},active = () => true}) {
    if (!active()) return cancelled
    if (!positive(doc?.numPages)) return {error:'请先编译出完整 PDF。'}
    const {figure,page,ordinal,region} = target
    if (page != null && (!positive(page) || page>doc.numPages))
      return {error:'页码超出范围，当前 PDF 共 '+doc.numPages+' 页。'}
    if (region != null && !Object.hasOwn(regions,region) ||
        figure != null && !positive(figure) || ordinal != null && !positive(ordinal) ||
        figure && ordinal || !page && !figure && !ordinal) return {error:'请指定图号或 PDF 页码。'}
    if (!documents.has(doc)) documents.set(doc,{index:new Map(),text:new Map()})
    const cache = documents.get(doc)
    const limit = page || Math.min(MAX_SCAN,doc.numPages)
    let remaining = ordinal, partial = false, found
    try {
      if (!figure && !ordinal) {
        const data = await pageText(doc,page,cache,active)
        return active() && data ? detail(page,data,-1,region) : cancelled
      }
      const matches = []
      for (let n=page || 1;n<=limit;n++) {
        if (!active()) return cancelled
        if (!cache.index.has(n)) {
          const data = await pageText(doc,n,cache,active)
          if (!data || !active()) return cancelled
          if (n%5 === 0 && n<limit) await new Promise(resolve => setTimeout(resolve,0))
        }
        if (!active()) return cancelled
        const entry = cache.index.get(n) || cache.text.get(n)
        const numbers = entry.numbers || entry.figures.map(f => f.number)
        for (let i=0;i<numbers.length;i++) {
          if (ordinal ? --remaining !== 0 : numbers[i] !== figure) continue
          matches.push(n)
          if (!found) found = {page:n,idx:i}
          if (ordinal) break
        }
        if (ordinal && found) break
        partial ||= entry.partial
        if (ordinal && partial) return {error:'部分页面文字不完整，无法确认图序。请指定图号或页码。'}
      }
      if (matches.length>1) return {error:'找到多个图 '+figure+'，请指定页码和该页第几张图。',pages:[...new Set(matches)]}
      partial ||= !page && doc.numPages>limit && !ordinal
      if (!found) return {error:partial || !page && doc.numPages>limit
        ? '未能检查全部页面，请指定图所在的 PDF 页码。'
        : '未找到匹配的编号图注，请核对图号或直接指定 PDF 页码。'}
      const data = await pageText(doc,found.page,cache,active)
      if (!data || !active()) return cancelled
      if (!['caption','page','locate'].includes(target.ask)) await graphics(doc,found.page,data,active)
      if (!active()) return cancelled
      const result = detail(found.page,data,found.idx,region)
      result.partial ||= partial
      return result
    } catch {
      return active() ? {error:'无法读取 PDF 文字位置，请重新编译后再试。'} : cancelled
    }
  }

  const api = {resolve}
  if (typeof module !== 'undefined') module.exports = api
  else window.VoicePDF = api
})()
