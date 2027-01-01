// One local typesetting pass over a visible text run. It can never publish a
// PDF, mark a build successful, or supply text to selection/AI tools.
'use strict'
;(() => {
  const plain = /^[^\\{}$%#&~_^]*$/u
  const maxDraft = 4096
  const fold = text => text.normalize('NFKC').replace(/[’‘]/g, "'").replace(/\s/g, '')
  const clean = text => text.normalize('NFKC').replace(/\s+/g, ' ')

  // Capture the *existing* PDF.js text stream. Never ask the worker to
  // decode the document or allocate its image resources a second time.
  function capture(source, slot) {
    if (!source?.pipeThrough || !window.TransformStream || slot.view.rotation) return source
    const rows = slot.rows = []
    let chars = 0
    return source.pipeThrough(new TransformStream({transform(chunk, output) {
      output.enqueue(chunk)
      if (!slot.rows) return
      for (const item of chunk.items) {
        if (!item.str || !item.str.trim() || item.dir !== 'ltr') continue
        if (rows.length >= 1200 || (chars += item.str.length) > 32000) {
          slot.rows = null
          return
        }
        const [a,b,c,d,x,y] = item.transform
        if (b || c || a <= 0 || d <= 0 || item.width <= 0) continue
        const [left,base] = slot.view.convertToViewportPoint(x,y)
        const w = item.width * slot.view.scale, h = item.height * slot.view.scale
        const font = item.fontName, last = rows.at(-1)
        const gap = last && left - last.left - last.w
        if (last && last.font === font && Math.abs(last.h - h) < 0.1 && Math.abs(last.base - base) < .15 &&
            gap > -.15*h && gap < 1.1*h && last.text.length + item.str.length < 500) {
          last.text = clean(last.text + (gap > .12*h ? ' ' : '') + item.str)
          last.w = left + w - last.left
        } else rows.push({left,base,w,h,font,text:clean(item.str)})
      }
    }, flush() {
      // Text layout already knows the positions. Index visible runs between
      // frames rather than doing the first scan in a key event.
      window.requestIdleCallback?.(() => {
        if (slot.rows && slot.canvas?.width && !slot.runs) slot.runs = index(slot.rows)
      })
    }}))
  }

  // Index each continuous run. Keep both character offsets, since an
  // inserted space at a word boundary may belong to either adjacent word.
  function index(rows) {
    return rows.filter(r => r.text.length <= 512 && r.h > 0).map(row => {
      const positions = []
      let text = ''
      for (let i = 0; i < row.text.length; i++) {
        const ch = fold(row.text[i])
        for (let j = 0; j < ch.length; j++) positions.push(i)
        text += ch
      }
      return {row,text,positions,page:rows}
    })
  }

  function edit(base, value) {
    let start = 0, tail = 0
    const n = Math.min(base.length, value.length)
    while (start < n && base[start] === value[start]) start++
    while (tail < n-start && base[base.length-1-tail] === value[value.length-1-tail]) tail++
    if (start === n && base.length === value.length) return
    const before = base.slice(0,start), after = base.slice(base.length-tail)
    const remove = base.slice(start,base.length-tail), add = value.slice(start,value.length-tail)
    if (remove.length > maxDraft || add.length > maxDraft || !plain.test(add+remove) ||
        /\n[ \t]*\n/.test(remove) || /\n[ \t]*\n/.test(add) ||
        /(^|[^\\])%/.test(before) || /\\[a-zA-Z]*$/.test(before) ||
        /\\(?:input|include|includegraphics|label|ref|cite\w*|url|begin|end|usepackage|bibliography)\*?(?:\[[^\]]*\])?\{[^}]*$/.test(before)) return
    const left = before.slice(-96).split(/[\\{}$%#&~_^]/).at(-1)
    const right = after.slice(0,96).split(/[\\{}$%#&~_^]/)[0]
    return {left:fold(left), right:fold(right), removed:fold(remove), add, start,
      leading:/^\s/.test(remove), trailing:/\s$/.test(remove), space:/\s$/.test(left),
      title:/\\(?:title|(?:sub)*section|chapter|part)\*?\{[^}]*$/.test(before)}
  }

  function continues(first, previous, row, allowShort = false) {
    const dy = (row.base - previous.base) / first.h
    return row.font === first.font && Math.abs(row.h-first.h) <= .1 &&
      dy >= 1 && dy <= 1.55 && Math.abs(row.left-first.left) <= .28*first.h &&
      row.w >= (allowShort ? .5 : .96)*first.w && row.w <= 1.04*first.w &&
      !/[-‐]$/.test(previous.text)
  }

  // A source selection can cross several physical lines in the PDF. Only
  // join a column when the removed text actually straddles its first break.
  // Score joined and single runs together so duplicate matches still fail.
  function* candidates(entries, {removed,title}) {
    yield* entries
    if (title || removed.length < 2) return
    for (let i = 0; i+1 < entries.length; i++) {
      const first = entries[i]
      let joined = first.text
      if (!joined.includes(removed[0])) continue
      for (let j = i+1; j < entries.length && j < i+5; j++) {
        const next = entries[j]
        if (next.page !== first.page ||
            !continues(first.row,entries[j-1].row,next.row,true)) break
        const boundary = joined.length
        joined += next.text
        const p = joined.indexOf(removed,Math.max(0,boundary-removed.length+1))
        if (p >= 0 && p < first.text.length) {
          const rows = entries.slice(i,j+1).map(e=>e.row)
          const [block] = index([{h:first.row.h,text:rows.map(r=>r.text).join(' ')}])
          if (block) yield {...block,rows,first:first.text.length,boundary}
        }
        if (joined.length-first.text.length >= removed.length || next.row.w < .96*first.row.w) break
      }
    }
  }

  function locate(entries, diff) {
    if (!diff) return
    const {left,right,removed,space,leading,trailing} = diff
    let best, score = diff.title ? 3 : 8, tied = false
    for (const {row,text,positions,rows,first,boundary} of candidates(entries,diff)) {
      if (text.length < score) continue
      // A change may occur right at the beginning or end of a PDF line.
      const begin = rows ? Math.max(0,boundary-removed.length+1) : 0
      const end = Math.min(first ?? Infinity,text.length-removed.length+1)
      for (let p = begin; p < end; p++) {
        if (!text.startsWith(removed,p)) continue
        const q = p + removed.length
        let l = 0, r = 0
        while (l < left.length && l < p && left[left.length-1-l] === text[p-1-l]) l++
        while (r < right.length && q+r < text.length && right[r] === text[q+r]) r++
        if (l < Math.min(p, left.length, 5) || r < Math.min(text.length-q, right.length, 5)) continue
        if (!l && !r && removed.length !== text.length) continue
        if ((p && !left && r < 12) || (q !== text.length && !right && l < 12)) continue
        const strength = l + r + removed.length
        if (strength < score) continue
        if (best && strength === score) { tied = true; continue }
        const prev = p ? positions[p-1]+1 : 0
        const next = positions[p] ?? row.text.length
        const from = leading || (!removed && !space && left) ? prev : next
        let to = removed ? positions[q-1]+1 : from
        if (trailing) to = positions[q] ?? row.text.length
        if (!removed && leading && prev === next) continue
        best = rows ? {row:rows[0],rows,raw:row.text,from,to} : {row,from,to}
        score = strength
        tied = false
      }
    }
    return !tied && best
  }

  // Convert Unicode to the subset font's browser glyph codes. A character
  // absent from the old subset uses the browser's matching fallback face.
  function glyphs(font) {
    const codes = font?.toFontChar, map = font?.toUnicode?._map
    if (!codes || !map || !/^[\w-]+$/.test(font.loadedName) || font.disableFontFace) return
    const table = new Map()
    if (map.length > 65536) return
    for (const k in map) {
      const u = map[k], code = codes[k]
      if (table.size >= 4096) break
      if (typeof u === 'string' && u.length === 1 && Number.isInteger(code) && code > 0 && code <= 0x10ffff) {
        table.set(u, String.fromCodePoint(code))
      }
    }
    if (!table.size) return
    const type = font.isSerifFont || /roman|times|serif/i.test(font.name) ? 'serif' : 'sans-serif'
    return {face:'"' + font.loadedName + '", ' + type,
      encode:s => Array.from(s, c => table.get(c) || c).join('')}
  }

  function face(slot, row) {
    const fonts = slot.page.commonObjs
    if (!fonts?.has(row.font)) return
    slot.faces ||= new Map()
    if (!slot.faces.has(row.font)) slot.faces.set(row.font, glyphs(fonts.get(row.font)))
    return slot.faces.get(row.font)
  }

  // Rebreak a small block of neighbouring lines, keeping its original height.
  // An overfull line, formula, different font or column ends the fast path.
  function wrap(words, widths, space, ragged = false) {
    let offset = 0
    const lines = []
    for (let i = 0; i < widths.length; i++) {
      let count = 0, used = 0
      const limit = words.length - (widths.length - i - 1)
      while (offset < limit) {
        const next = used + (count ? space : 0) + words[offset].width
        if (next > widths[i] * 1.018 && count && i+1 < widths.length) break
        count++
        used = next
        offset++
      }
      if (!count || used > widths[i]*1.14 ||
          (used < widths[i]*.72 && !(ragged && i === widths.length-1))) return
      lines.push(words.slice(offset-count,offset))
    }
    return lines
  }

  function typeset(slot, match, diff, canvas) {
    const {row,from,to} = match
    const raw = match.raw || row.text
    const text = clean(raw.slice(0,from) + diff.add + raw.slice(to))
    const f = face(slot,row)
    if (!f || !text.trim() || row.w < 4 || row.h < 3) return
    const ctx = canvas.getContext('2d')
    const font = '100px ' + f.face
    ctx.font = font
    const width = s => ctx.measureText(f.encode(s)).width * row.h / 100
    const original = width(row.text), changed = width(text)
    if (!original || !changed) return
    const ratio = row.w / original
    const centered = diff.title && Math.abs(row.left*2 + row.w-slot.view.width) < row.h
    const shift = (changed-original) * ratio
    const left = row.left - (centered ? shift/2 : 0)
    let start = row.left, right = start + row.w
    const rows = match.rows ? [...match.rows] : [row]
    const ragged = rows.at(-1).w < .96*row.w
    let lines
    if (diff.title) {
      start = Math.min(start,left)
      right = Math.max(right,left+changed*ratio)
      if (start < 1 || right >= slot.view.width-1) return
    } else if (match.rows || Math.abs(shift) > .04*row.w && !/[\u3000-\u9fff]/.test(text)) {
      const at = slot.rows.indexOf(row)
      const edited = rows.length
      for (const next of slot.rows.slice(at+edited,at+5)) {
        if (rows.at(-1).w < .96*row.w || !continues(row,rows.at(-1),next)) break
        rows.push(next)
      }
      if (rows.length > 1) {
        const words = [text,...rows.slice(edited).map(r=>r.text)].join(' ').trim().split(/\s+/)
        lines = wrap(words.map(s=>({s,width:width(s)})),rows.map(r=>r.w),width(' '),ragged)
      }
      if (!lines && match.rows) return
      if (!lines) rows.length = 1
    }
    if (!diff.title && !lines && (changed/original < .76 || changed/original > 1.18)) return
    const h = row.h
    const bottom = rows.at(-1).base + .23*h, top = row.base - .81*h
    start = Math.min(start,...rows.map(r=>r.left)) - .1*h
    right = Math.max(right,...rows.map(r=>r.left+r.w)) + .1*h
    if (slot.rows.some(r=>!rows.includes(r) && r.base > top && r.base < bottom &&
        r.left < right && r.left + r.w > start)) return
    const density = Math.min(3, Math.max(2, slot.canvas.width/slot.view.width))
    const w = right-start
    if (w <= 0 || w*(bottom-top)*density*density > 1_000_000) return
    canvas.width = Math.ceil(w*density)
    canvas.height = Math.ceil((bottom-top)*density)
    Object.assign(canvas.style,{left:start+'px',top:top+'px',width:w+'px',height:(bottom-top)+'px'})
    ctx.scale(canvas.width/w,canvas.height/(bottom-top))
    ctx.fillStyle = '#e1f6ed'
    ctx.fillRect(0,0,w,bottom-top)
    ctx.fillStyle = '#102d29'
    ctx.font = font
    for (const [i,r] of rows.entries()) {
      const str = lines ? lines[i].map(word=>word.s).join(' ') : text
      const target = diff.title ? changed*ratio :
        ragged && i === rows.length-1 ? Math.min(width(str)*ratio,r.w) : r.w
      ctx.save()
      ctx.translate((diff.title ? left : r.left)-start,r.base-top)
      ctx.scale(target/ctx.measureText(f.encode(str)).width,h/100)
      ctx.fillText(f.encode(str),0,0)
      ctx.restore()
    }
    return {top,bottom}
  }

  // Detached feedback uses only the changed prose, never an inferred PDF
  // location. Limit the excerpt around the edit so a long line can't cover
  // the viewer. Commands, comments and partial formulas wait for TeX.
  function excerpt(current, diff, width) {
    if (!plain.test(current) || !/\p{L}/u.test(current)) return
    const limit = Math.max(48, Math.min(256, Math.floor((width-60)/3)))
    const {start,add} = diff
    let from = Math.max(0,start-Math.max(0, Math.floor((limit-add.length)/2)))
    const end = Math.min(current.length,from+limit)
    from = Math.max(0,end-limit)
    const stop = Math.min(start+add.length,end)
    return [(from ? '…' : '') + current.slice(from,start),current.slice(start,stop),
      current.slice(stop,end) + (end < current.length ? '…' : '')]
  }

  class InstantPreview {
    constructor(viewer) {
      this.viewer = viewer
      this.pane = document.getElementById('instant')
      this.detail = this.pane.querySelector('.instant-math')
      this.label = this.pane.querySelector('b')
      viewer.root.addEventListener('scroll', () => this.clear(), {passive:true})
    }

    clear() {
      if (this.node) {
        delete this.node.dataset.instant
        this.node = null
      }
      if (this.canvas) {
        this.canvas.remove()
        this.canvas.width = this.canvas.height = 0
        this.canvas = null
      }
      this.pane.hidden = true
      delete this.pane.dataset.kind
      if (this.detail.firstChild) this.detail.replaceChildren()
      this.session = this.waiting = null
    }

    textReady() {
      const w = this.waiting
      if (!w) return
      this.waiting = null
      if (w.current !== w.cm.getLine(w.line)) return
      try { this.change(w.cm,w.change,w) } catch { this.clear() }
    }

    change(cm, change, retry) {
      const last = retry || this.session || this.waiting
      this.waiting = null
      // Share a single small surface across a burst of keystrokes. Keep the
      // previous frame until we know whether the next edit can replace it.
      try {
        this.session = null
        const pending = this.update(cm,change,last,retry)
        if (!this.session && this.pane.dataset.kind !== 'math') this.clear()
        this.waiting = pending
      } catch (error) {
        this.clear()
        throw error
      }
    }

    update(cm, change, last, retry) {
      if (this.pane.dataset.kind === 'math' || this.pane.dataset.kind === 'draft') this.clear()
      const {root,active} = this.viewer
      if (!root.clientWidth || !root.clientHeight || !change.from) return
      const math = window.InstantMath?.find(cm,change)
      if (math) {
        this.clear()
        if (window.InstantMath.render(this.detail,math)) this.show('公式试排', 'math')
        return
      }
      if (change.text.length > 12 || change.removed.length > 12 ||
          change.text.some(s=>s.length>maxDraft) || change.removed.some(s=>s.length>maxDraft)) return
      const line = change.from.line
      const pos = change.from.ch
      const first = cm.getLine(line)
      const single = change.text.length === 1
      const final = single ? first : cm.getLine(line+change.text.length-1)
      if (first == null || final == null || first.length > 16384 || final.length > 16384) return
      const before = first.slice(0,pos)
      const after = final.slice((single ? pos : 0)+change.text.at(-1).length)
      const current = single ? first : before + change.text.join('\n') + after
      const prior = before + change.removed.join('\n') + after
      const base = retry ? retry.base : last?.line === line && last.current === prior ? last.base : prior
      const diff = edit(base,current)
      if (!diff) return
      const next = {line,current,base,diff}
      const loading = diff.add.length <= 512 && diff.removed.length <= 512 && this.overlay(root,active,next,last)
      if (this.session) return
      const draft = excerpt(current,diff,root.clientWidth)
      if (draft) {
        this.clear()
        const highlight = document.createElement('mark')
        highlight.textContent = draft[1]
        this.detail.replaceChildren(draft[0],highlight,draft[2])
        this.session = next
        this.show('局部草稿','draft')
      }
      if (loading && single) return {cm,change,...next}
    }

    overlay(root,active,{line,current,base,diff},last) {
      const entries = []
      const sameAnchor = last?.match && last.line === line && last.base === base &&
        ['left','right','removed','leading','trailing','space'].every(key => diff[key] === last.diff[key])
      let match, loading = false
      for (const [node,slot] of active) {
        if (node.offsetTop >= root.scrollTop+root.clientHeight || node.offsetTop+node.offsetHeight <= root.scrollTop) continue
        if (!slot.ready || slot.text || !slot.layer) { loading = true; continue }
        if (!slot.rows || node.dataset.state !== 'ready') continue
        if (sameAnchor && last.slot === slot) {
          match = last.match
          break
        }
        slot.runs ||= index(slot.rows)
        const y = root.scrollTop-node.offsetTop, end = y+root.clientHeight
        for (const run of slot.runs) {
          if (run.row.base >= y && run.row.base <= end) entries.push(run)
        }
      }
      match ||= locate(entries,diff)
      if (!match) return loading
      for (const [node,slot] of active) {
        if (!slot.rows?.includes(match.row)) continue
        if (this.node && this.node !== node) this.clear()
        const canvas = this.canvas || document.createElement('canvas')
        const result = typeset(slot,match,diff,canvas)
        if (!result || node.offsetTop+result.top >= root.scrollTop+root.clientHeight ||
            node.offsetTop+result.bottom <= root.scrollTop) return
        canvas.setAttribute('aria-hidden','true')
        canvas.dataset.state = 'instant'
        canvas.className = 'instant-run'
        node.dataset.instant = 'true'
        if (canvas.parentNode !== node) node.appendChild(canvas)
        this.node = node
        this.canvas = canvas
        this.session = {line,base,current,slot,match,diff}
        this.show('局部试排','text')
        return
      }
    }

    show(label, kind) {
      if (this.label.textContent !== label) this.label.textContent = label
      this.pane.dataset.kind = kind
      this.pane.hidden = false
    }
  }

  if (typeof module !== 'undefined') module.exports = {index, edit, locate, wrap, glyphs, excerpt}
  else window.InstantPreview = Object.assign(InstantPreview, {capture})
})()
