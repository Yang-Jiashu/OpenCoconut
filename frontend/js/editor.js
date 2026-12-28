'use strict'
;(() => {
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
    const lines = cm.getRange({line:from.line,ch:0}, {line:end,ch:cm.getLine(end).length}).split('\n')
    const remove = lines.every(s => !s.trim() || s.trimStart().startsWith(prefix))
    cm.operation(() => lines.forEach((s, i) => {
      const ch = s.length - s.trimStart().length, line = i + from.line
      if (!s.trim() && lines.length > 1) return
      if (remove && s.trim()) {
        const length = prefix.length + (s[ch+prefix.length] === ' ' ? 1 : 0)
        cm.replaceRange('', {line,ch}, {line,ch:ch + length}, 'comment')
      } else cm.replaceRange(prefix + ' ', {line,ch}, null, 'comment')
    }))
  }

  const bar = $('findBar'), query = $('findText')
  function match(back = false, typing = false) {
    const term = query.value
    if (!term) return $('matchCount').textContent = ''
    const text = cm.getValue()
    const start = cm.indexFromPos(cm.getCursor(back || typing ? 'from' : 'to'))
    let index = back ? (start ? text.lastIndexOf(term, start-1) : -1) : text.indexOf(term, start)
    if (index < 0) index = back ? text.lastIndexOf(term) : text.indexOf(term)
    $('matchCount').textContent = index < 0 ? '无匹配' : ''
    if (index >= 0) {
      cm.setSelection(cm.posFromIndex(index), cm.posFromIndex(index + term.length))
      cm.scrollIntoView(cm.getCursor(),60)
    }
  }
  function find() {
    bar.hidden = false
    cm.refresh()
    if (cm.somethingSelected() && !cm.getSelection().includes('\n')) query.value = cm.getSelection()
    query.focus()
    query.select()
    match(false, true)
  }
  query.oninput = () => match(false,true)
  $('prevMatch').onclick = () => match(true)
  $('nextMatch').onclick = () => match()
  $('closeFind').onclick = () => { bar.hidden = true; cm.refresh(); cm.focus() }
  $('replaceOne').onclick = () => {
    if (query.value && cm.getSelection() === query.value) cm.replaceSelection($('replacement').value,'end','replace')
    match()
  }
  $('replaceAll').onclick = () => {
    if (!query.value) return
    const original = cm.getValue()
    const next = original.replaceAll(query.value, () => $('replacement').value)
    if (next !== original) {
      cm.replaceRange(next, {line:0,ch:0}, {line:cm.lastLine(),ch:cm.getLine(cm.lastLine()).length}, 'replaceAll')
      $('matchCount').textContent = '已替换'
    }
  }
  bar.onkeydown = e => {
    if (e.key === 'Escape') $('closeFind').click()
    if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey) match(e.shiftKey)
  }
  const actions = {
    undo:()=>cm.undo(), redo:()=>cm.redo(), bold:()=>wrap('\\textbf{'),
    italic:()=>wrap('\\textit{'), math:()=>wrap('$','$'), comment, find
  }
  cm.setOption('extraKeys', Object.fromEntries(['Cmd','Ctrl'].flatMap(key =>
    Object.entries({B:actions.bold,I:actions.italic,'/':comment,F:find}).map(([k,fn])=>[key+'-'+k,fn]))))
  $('tools').querySelectorAll('button[data-edit]').forEach(button => {
    button.onclick = () => { cm.focus(); actions[button.dataset.edit]() }
  })
})()
