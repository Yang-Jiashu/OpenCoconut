'use strict'
;(() => {
  // Keep a few recently edited files' native undo stacks. The on-disk
  // content is always read again and must still match the saved base.
  const histories = new WeakMap(), budget = 2 * 1024 * 1024
  window.editorFiles = {
    prune(owner) {
      const paths = new Set(owner.files)
      for (const map of [histories.get(owner),owner.positions]) {
        if (map) for (const path of map.keys()) if (!paths.has(path)) map.delete(path)
      }
    },
    clear(owner) {
      histories.delete(owner)
      owner.positions?.clear()
    },
    remember(owner,path,base) {
      const files = histories.get(owner) || new Map()
      files.delete(path)
      const {undo,redo} = cm.historySize()
      if ((!undo && !redo) || base.length > budget) return
      const history = cm.getHistory()
      let size = base.length
      for (const stack of [history.done,history.undone]) {
        for (const event of stack) {
          size += 64
          for (const change of event.changes || []) {
            size += 64 + change.text.length * 8
            for (const line of change.text) size += line.length
          }
          if (size > budget) return
        }
      }
      files.set(path,{base,history,size})
      let total = 0
      for (const entry of files.values()) total += entry.size
      while (files.size > 6 || total > budget) {
        const first = files.keys().next().value
        total -= files.get(first).size
        files.delete(first)
      }
      histories.set(owner,files)
    },
    restore(owner,path,base) {
      const files = histories.get(owner), entry = files?.get(path)
      files?.delete(path)
      if (entry && entry.base === base) cm.setHistory(entry.history)
    }
  }
  function wrap(before, after = '}') {
    const text = cm.getSelection(), index = cm.indexFromPos(cm.getCursor('from')) + before.length
    cm.replaceSelection(before + text + after, 'end', 'format')
    cm.setSelection(cm.posFromIndex(index), cm.posFromIndex(index + text.length))
  }
  function comment() {
    const from = cm.getCursor('from'), to = cm.getCursor('to')
    const end = to.line > from.line && !to.ch ? to.line - 1 : to.line
    const prefix = /\.(py|r|sh|jl|yaml|yml)$/i.test(file) ? '#' :
      /\.(js|java|c|h|cpp|rs|asy)$/i.test(file) ? '//' : /\.(lua)$/i.test(file) ? '--' : '%'
    const start = {line:from.line,ch:0}, stop = {line:end,ch:cm.getLine(end).length}
    const lines = cm.getRange(start,stop).split('\n')
    const remove = lines.every(s => !s.trim() || s.trimStart().startsWith(prefix))
    const anchor = {...cm.getCursor('anchor')}, head = {...cm.getCursor('head')}
    let changed = false
    const result = lines.map((s,i) => {
      const trimmed = s.trimStart(), ch = s.length - trimmed.length
      if (!trimmed && lines.length > 1) return s
      const cut = remove && trimmed ? prefix.length + (trimmed[prefix.length] === ' ' ? 1 : 0) : 0
      const insert = cut ? '' : prefix+' '
      for (const pos of [anchor,head]) {
        if (pos.line === from.line+i && pos.ch >= ch)
          pos.ch = Math.max(ch,pos.ch-cut)+insert.length
      }
      changed = true
      return s.slice(0,ch)+insert+trimmed.slice(cut)
    })
    if (!changed) return
    // One CodeMirror change also means one lint, save and preview update.
    cm.operation(() => {
      cm.replaceRange(result.join('\n'),start,stop,'comment')
      cm.setSelection(anchor,head)
    })
  }

  const bar = $('findBar'), query = $('findText')
  let buffer, matches, previous
  function resetFind() {
    buffer = matches = previous = null
    $('matchCount').textContent = ''
  }
  cm.on('change',()=>{ if (buffer != null || !bar.hidden) resetFind() })
  function match(back = false, typing = false) {
    const term = query.value
    if (!term) return resetFind()
    const text = buffer ??= cm.getValue()
    if (term !== previous) {
      previous = term
      matches = []
      for (let n=text.indexOf(term); n>=0 && matches.length<=10000; n=text.indexOf(term,n+term.length))
        matches.push(n)
    }
    if (!matches.length) { $('matchCount').textContent = '无匹配'; return }
    const start = cm.indexFromPos(cm.getCursor(back || typing ? 'from' : 'to'))
    let index
    if (matches.length > 10000) {
      index = back ? (start ? text.lastIndexOf(term,start-1) : -1) : text.indexOf(term,start)
      if (index < 0) index = back ? text.lastIndexOf(term) : matches[0]
      $('matchCount').textContent = '10000+'
    } else {
      let lo = 0, hi = matches.length
      while (lo < hi) {
        const mid = (lo+hi) >>> 1
        if (matches[mid] < start) lo = mid+1
        else hi = mid
      }
      const current = (lo + matches.length - Number(back)) % matches.length
      index = matches[current]
      $('matchCount').textContent = (current+1)+' / '+matches.length
    }
    cm.setSelection(cm.posFromIndex(index), cm.posFromIndex(index + term.length))
    cm.scrollIntoView(cm.getCursor(),60)
  }
  function find() {
    bar.hidden = false
    cm.refresh()
    if (cm.somethingSelected() && !cm.getSelection().includes('\n')) query.value = cm.getSelection()
    query.focus()
    query.select()
    match(false, true)
  }
  query.oninput = e => e.isComposing ? resetFind() : match(false,true)
  query.oncompositionend = () => match(false,true)
  $('prevMatch').onclick = () => match(true)
  $('nextMatch').onclick = () => match()
  $('closeFind').onclick = () => { resetFind(); bar.hidden = true; cm.refresh(); cm.focus() }
  $('replaceOne').onclick = () => {
    if (cm.getOption('readOnly')) return
    if (query.value && cm.getSelection() === query.value) cm.replaceSelection($('replacement').value,'end','replace')
    match()
  }
  $('replaceAll').onclick = () => {
    if (!query.value || cm.getOption('readOnly')) return
    const original = cm.getValue()
    const next = original.replaceAll(query.value, () => $('replacement').value)
    if (next !== original) {
      cm.replaceRange(next, {line:0,ch:0}, {line:cm.lastLine(),ch:cm.getLine(cm.lastLine()).length}, 'replaceAll')
      $('matchCount').textContent = '已替换'
    }
  }
  bar.onkeydown = e => {
    if (e.isComposing || e.keyCode === 229) return
    if (e.key === 'Escape') { e.preventDefault(); $('closeFind').click() }
    if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey) { e.preventDefault(); match(e.shiftKey) }
  }
  const actions = {
    undo:()=>cm.undo(), redo:()=>cm.redo(), bold:()=>wrap('\\textbf{'),
    italic:()=>wrap('\\textit{'), math:()=>wrap('$','$'), comment, find
  }
  function run(fn) {
    if (!cm.getOption('readOnly')) fn()
  }
  cm.setOption('extraKeys', Object.fromEntries(['Cmd','Ctrl'].flatMap(key =>
    Object.entries({B:actions.bold,I:actions.italic,'/':comment,F:find}).map(([k,fn])=>[key+'-'+k,()=>run(fn)]))))
  $('tools').querySelectorAll('button[data-edit]').forEach(button => {
    button.onclick = () => { cm.focus(); run(actions[button.dataset.edit]) }
  })
})()
