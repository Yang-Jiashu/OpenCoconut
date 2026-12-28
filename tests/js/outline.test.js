const test = require('node:test')
const assert = require('node:assert/strict')
const vm = require('node:vm')
const {readFileSync} = require('node:fs')
const {join} = require('node:path')
const source = readFileSync(join(__dirname, '..', '..', 'frontend', 'js', 'outline.js'), 'utf8')
const window = {}
vm.runInNewContext(source, {window})
const {scanner, current} = window.FileOutline

function parse(lines) {
  const scan = scanner()
  lines.forEach(scan.read)
  return Array.from(scan.entries, entry => ({...entry}))
}

test('extracts starred and multiline long titles with nested groups and source coordinates', () => {
  const entries = parse([
    '  \\chapter*{概述}', '\\section[短标题]{研究 \\emph{背景} \\& 目标}',
    '\\subsection % no short title', '{A {nested} % note', ' B \\label{sec:b}}',
    '\\paragraph{Results \\{v2\\}}', '\\section{结论}', '\\part{附录}'
  ])
  assert.deepEqual(entries, [
    {line:0, ch:2, title:'概述', depth:0},
    {line:1, ch:0, title:'研究 背景 & 目标', depth:1},
    {line:2, ch:0, title:'A nested B', depth:2},
    {line:5, ch:0, title:'Results {v2}', depth:3},
    {line:6, ch:0, title:'结论', depth:1},
    {line:7, ch:0, title:'附录', depth:0}
  ])
})

test('ignores comments, escaped commands, inline literals, verbatim blocks and incomplete headings', () => {
  const lines = [
    '% \\section{hidden}', '\\\\section{escaped}', '\\sectionname{wrong}',
    '\\verb|\\section{ignored}|', '\\verb*+\\chapter{ignored}+',
    '\\lstinline[language=TeX]!\\part{ignored}!', '\\\\% \\part{hidden}',
    '\\% \\section{Visible \\%} % \\section{comment}'
  ]
  for (const env of ['verbatim', 'verbatim*', 'Verbatim', 'minted', 'lstlisting', 'comment']) {
    lines.push('\\begin{' + env + '}', '\\section{not a real section}', '\\end{' + env + '}')
  }
  lines.push('\\section{Last}', '\\section{incomplete')
  assert.deepEqual(parse(lines).map(e => e.title), ['Visible %', 'Last'])
})

test('cursor lookup respects multiple headings on one line and preamble text', () => {
  const entries = parse(['preface', '\\section{A} \\subsection{B}', 'paragraph', '\\section{C}'])
  assert.equal(current(entries, {line:0, ch:3}), -1)
  assert.equal(current(entries, {line:1, ch:0}), 0)
  assert.equal(current(entries, {line:1, ch:entries[1].ch}), 1)
  assert.equal(current(entries, {line:2, ch:0}), 1)
  assert.equal(current(entries, {line:3, ch:0}), 2)
})

// Exercise the real event handlers with a synthetic million-character file.
test('closed outlines do no work, updates are debounced and sliced, and rows stay virtual', () => {
  const events = {}, timers = new Map(), handles = []
  let serial = 0, reads = 0, time = 0, file = 'source.tex', shown, cursor = {line:0, ch:0}
  const tick = () => {
    const [id, timer] = timers.entries().next().value
    timers.delete(id)
    timer.fn()
  }
  class Element {
    constructor() { this.style = {setProperty(){}}; this.dataset = {}; this.children = [] }
    append(...nodes){ this.children.push(...nodes) }
    replaceChildren(...nodes){ this.children = nodes }
    setAttribute(k,v){ this[k] = v }
    removeAttribute(k){ delete this[k] }
    closest(){ return this }
    querySelector(){ return this.children.find(node => node['aria-current']) }
  }
  const list = new Element(), rows = {firstElementChild:list, scrollTop:0, clientHeight:224}
  const count = {}
  const panel = {open:false, clientWidth:230, querySelector:q => q === '.tree-count' ? count : rows}
  const cm = {
    on:(key, fn) => { events[key] = fn }, firstLine:() => 0, lastLine:() => 9999,
    getLine:n => { reads++; return n % 10 ? 'x'.repeat(120) : '\\section{Title ' + n + '}' },
    getLineHandle:n => (handles[n] ||= {line:n}), getLineNumber:h => h.line,
    getCursor:() => cursor, setCursor:p => { cursor = p }, getOption:() => false,
    scrollIntoView(){}, focus(){}
  }
  const app = {showPane:id => { shown = id }}
  vm.runInNewContext(source, {
    window:app, document:{createElement:() => new Element()}, ResizeObserver:class { observe(){} },
    setTimeout(fn, delay){ timers.set(++serial, {fn, delay}); return serial },
    clearTimeout(id){ timers.delete(id) }, performance:{now:() => (time += 3)}
  })
  app.FileOutline.attach(cm, panel, () => file.endsWith('.tex'))
  events.change(cm, {origin:'+input'})
  assert.equal(timers.size, 0)
  panel.open = true
  panel.ontoggle()
  tick()
  assert.ok(reads > 0 && reads < 10000)
  for (let n = 0; n < 100; n++) events.change(cm, {origin:'+input'})
  assert.equal(timers.size, 1)
  assert.equal([...timers.values()][0].delay, 350)
  while (timers.size) tick()
  assert.equal(count.textContent, 1000)
  assert.equal(list.children.length, 24)
  const before = reads
  cursor = {line:9392, ch:0}
  events.cursorActivity()
  const active = list.querySelector('[aria-current]')
  assert.equal(active.dataset.index, 939)
  assert.equal(reads, before)
  handles[9390].line++
  list.onclick({target:active})
  assert.equal(shown, 'sourcePane')
  assert.equal(cursor.line, 9391)
  file = 'sources.bib'
  events.change(cm, {origin:'setValue'})
  assert.equal(panel.hidden, true)
  assert.equal(timers.size, 0)
})
