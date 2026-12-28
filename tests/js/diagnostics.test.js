// Exercise the real diagnostics + AI selection handlers, without a network or model.
const test = require('node:test')
const assert = require('node:assert/strict')
const {readFileSync} = require('node:fs')
const {join} = require('node:path')
const vm = require('node:vm')
const script = name => readFileSync(join(__dirname, '..', '..', 'frontend', 'js', name+'.js'), 'utf8')
const broken = String.raw`  \badmacro{one}`
const excerpt = ['Previous line.', broken, 'Following line.'].join('\n')
const log = [
  'note: Running TeX ...',
  'error: sections/part:3: Undefined control sequence',
  'error: something bad happened inside XeTeX; its output follows:',
  '! Undefined control sequence.',
  'l.3 ' + broken,
  'error: the XeTeX engine had an unrecoverable error'
].join('\n')

function editor(ai = true) {
  const ui = {}, loads = [], sends = [], changes = [], panes = []
  function element() {
    const classes = new Set()
    return {value:'', hidden:false, textContent:'', children:[],
      classList:{
        remove(key) { classes.delete(key) },
        toggle(key) { if (classes.delete(key)) return false; classes.add(key); return true }
      },
      setAttribute(key, value) { this[key] = value },
      append(...nodes) { this.children.push(...nodes) },
      before(node) { ui[node.id] = node },
      replaceChildren() { this.children = [] },
      addEventListener(){}, querySelectorAll:() => [], focus(){},
      showModal() { this.open = true },
      close() { this.open = false; this.onclose() }}
  }
  const lines = ['unrelated private text', ...excerpt.split('\n'), 'unrelated last line']
  const cm = {
    on(){}, getOption:() => false, lineCount:() => lines.length,
    getLine:n => lines[n], setCursor(pos){ this.line = pos.line },
    scrollIntoView(){}, focus(){}, addLineClass(n){ this.marked = n; return {line:n} },
    removeLineClass(){ this.marked = null },
    getRange:(a,b) => lines.slice(a.line,b.line+1).join('\n'),
    replaceRange:(value,a,b,origin) => changes.push([value,a.line,b.line,origin])
  }
  const ctx = {
    document:{createElement:element, addEventListener(){}},
    window:{addEventListener(){}, showPane:name => panes.push(name)},
    $:id => ui[id] ||= element(), cm, revision:1, loadId:0, modifier:'Ctrl',
    file:'main.tex', project:{files:['main.tex','sections/part.tex','space dir/name.tex']},
    async load(owner, name) { ctx.loadId++; loads.push(name); ctx.file = name },
    async api(op, {prompt}) { assert.equal(op, 'ai'); sends.push(prompt); return excerpt.replace('badmacro','textit') }
  }
  vm.createContext(ctx)
  if (ai) vm.runInContext(script('selection'), ctx)
  vm.runInContext(script('diagnostics'), ctx)
  function render(text) {
    ui.errors.hidden = !text
    ui.errors.textContent = text
    ctx.window.renderDiagnostics(text)
    return ui.diagnostics.children[0]?.children[0]?.children || []
  }
  return {ctx, ui, cm, loads, sends, changes, panes, render, lines}
}

test('Tectonic extensionless paths jump to the exact nested input without AI or changes', async () => {
  const w = editor(false)
  const [go, toggle] = w.render(log)
  assert.match(go.textContent, /sections\/part\.tex · 第 3 行/)
  await go.onclick()
  assert.deepEqual(w.loads, ['sections/part.tex'])
  assert.deepEqual(w.panes, ['sourcePane'])
  assert.equal(w.cm.line, 2)
  assert.equal(w.cm.marked, 2)
  toggle.onclick()
  assert.equal(toggle['aria-expanded'], 'true')
  assert.equal(w.ui.errors.textContent, log)
  assert.equal(w.ui.errors.hidden, false)
  assert.deepEqual(w.sends, [])
  w.render('')
  assert.equal(w.ui.diagnostics.hidden, true)
  assert.equal(w.cm.marked, null)
})

test('only known editable files are offered, and HTML in raw messages stays literal', async () => {
  const w = editor()
  for (const bad of ['error: ../main.tex:1: bad','error: /outside/main.tex:1: bad',
    'error: other/part:2: bad','error: main.tex:0: bad','l.3 bad','warning: main.tex:2: warning']) {
    assert.equal(w.render(bad).length, 0)
    assert.equal(w.ui.errors.textContent, bad)
  }
  const sample = 'error: .\\space dir\\name.tex:2: <img src=outside>'
  const [go] = w.render('\x1b[31m'+sample+'\x1b[0m\r\n'+sample)
  assert.equal(w.ui.diagnostics.children.length, 2) // one entry and a live region
  assert.equal(w.ui.diagnostics.children[0].children[1].textContent, '<img src=outside>')
  await go.onclick()
  assert.deepEqual(w.loads, ['space dir/name.tex'])
})

test('repair previews only the reported error and three lines, then requires Send and Confirm separately', async () => {
  const w = editor()
  const [, repair] = w.render(log)
  await repair.onclick()
  assert.equal(w.ui.panel.open, true)
  assert.equal(w.ui.source.value, excerpt)
  assert.equal(w.ui.task.value, 'edit')
  assert.match(w.ui.diagnosticIssue.textContent, /Undefined control sequence/)
  assert.match(w.ui.apply.textContent, /2–4/)
  assert.equal(w.ui.ask.disabled, false)
  assert.deepEqual(w.sends, [])
  assert.deepEqual(w.changes, [])
  await w.ui.ask.onclick()
  assert.equal(w.sends.length, 1)
  assert.match(w.sends[0], /Undefined control sequence/)
  assert.ok(w.sends[0].includes(excerpt))
  assert.doesNotMatch(w.sends[0], /unrelated|unrecoverable|XeTeX/)
  assert.deepEqual(w.changes, [])
  assert.equal(w.ui.apply.disabled, false)
  w.ui.apply.onclick()
  assert.deepEqual(w.changes, [[excerpt.replace('badmacro','textit'),1,3,'ai']])
  assert.equal(w.ui.panel.open, false)
})

test('late navigation, edits and stale suggestions cannot change another file', async () => {
  for (const invalidate of [w => w.ctx.loadId++, w => w.ctx.revision++, w => w.ctx.project = {}, w => w.render('')]) {
    const w = editor()
    const pending = w.render(log)[1].onclick()
    invalidate(w)
    await pending
    assert.deepEqual(w.panes, [])
    assert.deepEqual(w.sends, [])
    assert.ok(!w.ui.panel.open)
  }
  for (const invalidate of [w => w.ctx.revision++, w => w.ctx.project = {}, w => w.lines[2] = 'new text']) {
    const w = editor()
    await w.render(log)[1].onclick()
    await w.ui.ask.onclick()
    invalidate(w)
    w.ui.apply.onclick()
    assert.deepEqual(w.changes, [])
    assert.match(w.ui.aiState.textContent, /已变化/)
  }
})

test('oversized excerpts and line mismatches leave manual navigation and logs available', async () => {
  const w = editor()
  w.lines[2] = 'x'.repeat(2401)
  await w.render(log)[1].onclick()
  assert.equal(w.cm.line, 2)
  assert.ok(!w.ui.panel.open)
  await w.render('error: main.tex:999: bad')[1].onclick()
  assert.match(w.ui.diagnostics.children.at(-1).textContent, /超出/)
  assert.equal(w.sends.length, 0)
})

test('compile errors mark the current source immediately without moving the caret', () => {
  const w = editor(false)
  w.render('error: main.tex:3: Undefined control sequence')
  assert.equal(w.cm.marked, 2)
  assert.equal(w.cm.line, undefined)
  assert.deepEqual(w.panes, [])
  w.render('error: sections/part:3: Missing command')
  assert.equal(w.cm.marked, null)
})
