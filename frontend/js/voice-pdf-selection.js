'use strict'
// A PDF selection outlives native focus, but never a change of paper or build.
// Keep only the text and page-relative coordinates, not a DOM Range or canvas.
;(() => {
  const limit = 6000
  const stale = {error:'PDF 选区已失效，请在最新编译结果上重新选择。'}
  const unsafe = {error:'无法把这段 PDF 文字唯一对应到可编辑的正文，请在源码中选择。'}
  const repeated = {error:'这段文字在论文中出现多次，请多选几个字或在源码中选择。'}
  const clamp = x => Math.max(0,Math.min(1,x))
  const space = /\s+/g
  const readable = text => typeof text === 'string' && text.length > 0 && text.length <= limit &&
    !/[\x00-\x08\x0b\x0c\x0e-\x1f\u202a-\u202e\u2066-\u2069]/.test(text)

  // Geometry can split wrapped lines, columns and page breaks. Never turn a
  // paragraph-sized PDF excerpt into a partial paragraph edit by accident.
  function entireParagraph({text,start,end}) {
    const before = text.slice(0,start).trimEnd(), after = text.slice(end).trimStart()
    const separated = s => /\n[ \t]*\n/.test(s)
    return (!before || separated(text.slice(before.length,start)) ||
      /\\(?:begin\{(?:document|abstract)\}|(?:sub)*section\*?\{[^{}]*\}|newpage|par)$/.test(before)) &&
      (!after || separated(text.slice(end,text.length-after.length)) ||
        /^\\(?:end\{(?:document|abstract)\}|(?:sub)*section\b|newpage\b|par\b)/.test(after))
  }

  function anchored(hit,rows,page) {
    if (!rows?.length) return false
    let first = 1, last = 1
    for (let pos=hit.text.indexOf('\n');pos >= 0 && pos < hit.end;pos=hit.text.indexOf('\n',pos+1)) {
      if (pos < hit.start) first++
      last++
    }
    return rows.some(([line,n]) => n === page && line >= first && line <= last)
  }

  // Search a single file at a time. Recover the two UTF-16 offsets only on
  // a hit, without a character map or building a regexp from PDF content.
  function literal(source,needle) {
    const masked = window.VoiceLocate.mask(source)
    const flat = masked.replace(space,' ')
    const at = flat.indexOf(needle)
    if (at < 0) return null
    if (flat.indexOf(needle,at+1) >= 0) return repeated
    let start = at, end = at + needle.length
    for (const m of masked.matchAll(space)) {
      if (m.index >= end) break
      const extra = m[0].length-1
      if (m.index < start) start += extra
      end += extra
    }
    // A TeX comment may disappear between two visible words. It is not
    // part of the PDF selection and must not be disclosed or deleted.
    const original = source.slice(start,end)
    if (end-start > limit || original.replace(space,' ') !== needle || /\n[ \t]*\n/.test(original) ||
        !prose(masked,start)) return unsafe
    return {start,end}
  }

  // A literal substring can still be a macro name, a command argument,
  // a disabled branch, or part of an equation. Never expand TeX to guess.
  function prose(text,start) {
    const token = /\\(?:(begin|end)\s*\{([^{}]*)\}|([a-zA-Z@]+)|.)|[{}[\]$]/g
    let body = !/\\(?:documentclass\b|begin\s*\{document\})/.test(text)
    let braces = 0, brackets = 0, conditional = 0, math = false, blocked = 0, m
    while ((m = token.exec(text)) && m.index < start) {
      if (token.lastIndex > start) return false
      const [value,command,env,name] = m
      if (name?.startsWith('if') && name !== 'ifthenelse') conditional++
      else if (name === 'fi' && conditional) conditional--
      else if (conditional) continue
      else if (value === '{') braces++
      else if (value === '}') braces--
      else if (braces) continue
      else if (name === 'endinput') return false
      else if (env === 'document') body = command === 'begin'
      else if (command && !/^(abstract|itemize|enumerate|description|quotation|quote|center|flushleft|flushright|proof|theorem|definition)$/.test(env))
        blocked += command === 'begin' ? 1 : -1
      else if (value === '[') brackets++
      else if (value === ']' && brackets) brackets--
      else if (value === '$') {
        if (text[token.lastIndex] === '$') token.lastIndex++
        math = !math
      } else if (value === '\\(' || value === '\\[') math = true
      else if (value === '\\)' || value === '\\]') math = false
    }
    return body && !braces && !brackets && !conditional && !math && !blocked
  }

  function create({documents,changed}) {
    const pages = $('pages')
    let saved, dragging = false
    function clear() {
      if (!saved) return
      saved = null
      changed?.(null)
    }
    const ready = () => project && preview.doc && !preview.proof && !busy && !dirty && !pending &&
      compiled === revision && $('errors').hidden && !cm.getOption('readOnly')
    const snapshot = value => ({value,owner:project,main:project.main,files:project.files,path:file,
      version:revision,pdf:preview.doc,sync:preview.sync})
    const current = item => ready() && item.owner === project && item.files === project.files &&
      item.main === project.main && item.path === file && item.version === revision &&
      item.pdf === preview.doc && item.sync === preview.sync
    function visible(sheet,box) {
      if (!sheet) return false
      const a = sheet.getBoundingClientRect(), b = pages.getBoundingClientRect()
      // A sliver of the previous sheet often remains in view on a page
      // jump. Only keep the selection while the text itself is visible.
      return Math.max(a.top+box[1]*a.height,b.top) < Math.min(a.top+box[3]*a.height,b.bottom) &&
        Math.max(a.left+box[0]*a.width,b.left) < Math.min(a.left+box[2]*a.width,b.right)
    }
    function get() {
      if (saved && (!current(saved) || !visible(pages.children[saved.value.page-1],saved.value.box))) clear()
      return saved?.value || null
    }
    function capture() {
      const selection = window.getSelection()
      // Clicking the microphone or a panel button collapses the native range.
      if (!selection || selection.isCollapsed) return
      const {anchorNode,focusNode} = selection
      if (!pages.contains(anchorNode) && !pages.contains(focusNode)) return
      if (!ready() || selection.rangeCount !== 1) return clear()
      const node = anchorNode?.nodeType === 1 ? anchorNode : anchorNode?.parentElement
      const sheet = node?.closest('.pdf-sheet'), slot = preview.active.get(sheet)
      const page = Number(sheet?.dataset.pageNumber)
      if (!slot?.ready || sheet.dataset.state !== 'ready' || sheet.dataset.instant != null ||
          slot.canvas.dataset.state !== 'ready' || slot.canvas.dataset.documentId !== pages.dataset.documentId ||
          !slot.layer?.contains(anchorNode) || !slot.layer.contains(focusNode) ||
          pages.children[page-1] !== sheet) return clear()
      const text = selection.toString().trim()
      if (!readable(text)) return clear()
      const rect = selection.getRangeAt(0).getBoundingClientRect(), area = sheet.getBoundingClientRect()
      const box = [(rect.left-area.left)/area.width,(rect.top-area.top)/area.height,
        (rect.right-area.left)/area.width,(rect.bottom-area.top)/area.height].map(clamp)
      if (!(box[0] < box[2] && box[1] < box[3]) || !visible(sheet,box)) return clear()
      const prior = get()
      if (prior?.page === page && prior.text === text && box.every((v,i) => v === prior.box[i])) return
      const value = Object.freeze({page,text,box:Object.freeze(box)})
      saved = snapshot(value)
      changed?.(value)
    }

    async function resolve(signal,passage) {
      // A paragraph explicitly located by page can be off-screen. It never
      // changes which range the user highlighted or reuses an earlier one.
      const direct = passage === undefined
      const selection = direct ? get() : passage
      if (!selection || !ready()) return stale
      const {page,text} = selection
      if (!Number.isSafeInteger(page) || page < 1 || page > preview.doc.numPages || !readable(text)) return unsafe
      const item = direct ? saved : snapshot(selection)
      const live = () => !signal?.aborted && (direct ? get() === selection : current(item))
      if (!live()) return stale
      const needle = text.trim().replace(space,' ')
      if (!documents || /[\\{}#$%&_~^]/.test(needle) || !/[\p{L}\p{N}]/u.test(needle)) return unsafe
      const {owner,main,files,path,sync} = item
      const read = documents.open(owner,path,signal)
      // Inspect each reachable file at its original read. Reopening a staged
      // file here could replace its snapshot between traversal and matching.
      let hit
      const visit = async name => {
        const entry = await read(name)
        if (!hit?.error && !signal?.aborted && (!direct || saved === item)) {
          const span = literal(entry.text,needle)
          if (span) hit = hit ? repeated : span.error ? span : {path:name,text:entry.text,...span}
        }
        return entry
      }
      visit.prime = read.prime
      // Defer the cross-file version check until after the async SyncTeX read.
      try {
        const index = await window.VoiceFigures.collect({main,files,get:visit,signal})
        if (!live() || index.error) return stale
        if (hit?.error) return hit
        if (!hit || index.partial || !/\.tex$/i.test(hit.path)) return unsafe
        if (passage?.whole && !entireParagraph(hit))
          return {error:'PDF 段落边界与源码不一致，请直接划选要改的文字。'}
        if (sync && window.sourceMapForBuild) {
          const map = await window.sourceMapForBuild(sync)
          if (!live()) return stale
          if (!anchored(hit,map?.[hit.path],page)) return unsafe
        }
        async function verify() {
          try { return live() && await read.verify(true) && live() }
          catch { return false }
        }
        return await verify() ? {...hit,verify} : stale
      } catch { return stale }
    }
    cm.on('change',clear)
    cm.on('cursorActivity',clear)
    cm.on('focus',clear)
    // Native selectionchange fires on each word of a drag. Only commit the
    // finished gesture so the voice panel cannot move under the pointer.
    pages.addEventListener('mousedown',event => {
      if (event.button !== 0) return
      dragging = true
      clear()
    })
    document.addEventListener('mouseup',() => {
      if (!dragging) return
      dragging = false
      capture()
    })
    window.addEventListener('blur',() => { dragging = false })
    pages.addEventListener('scroll',get,{passive:true})
    document.addEventListener('selectionchange',() => { if (!dragging) capture() })
    new MutationObserver(get).observe(pages,{attributes:true,attributeFilter:['data-document-id']})
    return {get,clear,resolve}
  }
  window.VoicePDFSelection = {create}
})()
