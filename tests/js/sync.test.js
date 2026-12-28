const test = require('node:test')
const assert = require('node:assert/strict')
const vm = require('node:vm')
const {join} = require('node:path')
const {readFileSync} = require('node:fs')
const script = readFileSync(join(__dirname, '..', '..', 'frontend', 'js', 'sync.js'), 'utf8')

const map = {
  'main.tex': [[1,1,300,400], [6,2,75,400], [12,2,300,400]],
  'sections/a.tex': [[23,2,450,400], [24,2,450,414]],
  'missing.tex': [[1,2,445,400]]
}

function workspace() {
  const calls = [], panes = [], marks = new Set(), handlers = {}
  const sheet = {
    dataset:{pageNumber:'2', state:'ready'}, offsetLeft:20, offsetTop:1636, offsetWidth:1200, offsetHeight:1600,
    getBoundingClientRect:() => ({left:55, top:100, width:300, height:400}),
    style:{setProperty(key, value){ this[key] = value }},
    classList:{add:key => marks.add(key), remove:key => marks.delete(key)}
  }
  const pages = {
    children:[{}, sheet], clientWidth:500, clientHeight:600, contains:() => true,
    addEventListener(type, fn){ handlers[type] = fn },
    scrollTo(left, top){ this.position = [left, top] }
  }
  const ui = {pages, toPdf:{}, errors:{hidden:true, textContent:'unchanged'}}
  const hint = {setAttribute(){}}
  const viewBox = [0,0,600,800]
  const slot = {ready:true, canvas:{dataset:{state:'ready'}},
    view:{viewBox, width:1200, height:1600, convertToPdfPoint:(x,y) => [x/2,800-y/2]}}
  const page = {getViewport:() => ({viewBox, width:600, height:800, convertToViewportPoint:(x,y) => [x,800-y]})}
  const preview = {active:new Map([[sheet,slot]]), numPages:2, sync:'a',
    doc:{getPage:async () => page}, layout(){}, schedule(){}}
  const cm = {line:10, getOption:() => false, getCursor:() => ({line:cm.line}),
    lineCount:() => 40, setCursor(pos){ cm.line = pos.line }, scrollIntoView(){}, focus(){},
    addLineClass:line => marks.add(line) && line, removeLineClass:line => marks.delete(line),
    on(type, fn){ handlers[type] = fn }}
  const ctx = {cm, preview, loadId:0, revision:1, compiled:1, busy:false, pending:false, dirty:false,
    project:{files:['main.tex', 'sections/a.tex']}, file:'main.tex', $:id => ui[id],
    document:{body:{append(){}}, createElement:() => hint}, setTimeout(){}, clearTimeout(){},
    window:{showPane:id => panes.push(id), getSelection:() => ctx.selection},
    async load(owner, name){ ctx.loadId++; ctx.file = name; handlers.change() },
    async api(op, {token}){ calls.push([op, token]); return ctx.result || map }}
  vm.runInNewContext(script, ctx)
  const event = {detail:2, clientX:277.5, clientY:298.5, target:{closest:() => sheet}}
  return {ctx, sheet, pages, preview, slot, cm, hint, ui, panes, calls, marks,
    source:() => handlers.dblclick(event), pdf:ui.toPdf.onclick,
    press:fn => handlers.mousedown({...event, preventDefault:fn})}
}

test('lazy map, nearest source line, scaled PDF and cross-file reverse lookup', async () => {
  const w = workspace()
  assert.equal(w.calls.length, 0)
  await w.pdf()
  assert.deepEqual(w.pages.position, [370,2196])
  assert.equal(w.sheet.style['--sync-x'], '50%')
  assert.ok(w.marks.has('sync-target'))
  await w.source()
  assert.equal(w.ctx.file, 'sections/a.tex')
  assert.equal(w.cm.line, 22)
  assert.deepEqual([...w.marks], [22])
  assert.deepEqual(w.panes, ['previewPane','sourcePane'])
  assert.deepEqual(w.calls, [['sync','a']])
  w.preview.sync = 'b'
  await w.pdf()
  assert.equal(w.sheet.style['--sync-x'], '75%')
  assert.deepEqual(w.calls.at(-1), ['sync','b'])
})

test('drag selection, old bitmaps and partial pages never open source', async () => {
  const w = workspace()
  let prevented = false
  w.press(() => { prevented = true })
  assert.equal(prevented, true)
  w.ctx.selection = {isCollapsed:false}
  w.press(() => assert.fail('must not interrupt selected text'))
  await w.source()
  w.ctx.selection = null
  for (const state of ['fallback','restored','proof','loading','error']) {
    w.sheet.dataset.state = state
    await w.source()
  }
  w.sheet.dataset.state = 'ready'
  w.slot.canvas.dataset.state = 'fallback'
  await w.source()
  assert.equal(w.calls.length, 0)
})

test('baseline takes priority over a horizontally closer point on the next line', async () => {
  const w = workspace()
  w.ctx.result = {'main.tex':[[7,2,400,400], [8,2,445,412]]}
  await w.source()
  assert.equal(w.cm.line, 6)
})

test('unavailable builds leave compile status untouched', async () => {
  for (const field of [{dirty:true},{busy:true},{pending:true},{compiled:-1},{project:null},
                       {preview:{proof:{}}},{preview:{sync:null}}]) {
    const w = workspace()
    Object.assign(field.preview ? w.preview : w.ctx, field.preview || field)
    await w.pdf()
    await w.source()
    assert.ok(w.hint.textContent)
    assert.deepEqual(w.ui.errors, {hidden:true, textContent:'unchanged'})
    assert.equal(w.calls.length, 0)
  }
})

test('navigation, edits and replaced slots invalidate late responses', async () => {
  for (const change of [w => w.ctx.revision++, w => w.ctx.loadId++, w => w.ctx.project = {},
                        w => w.preview.sync = 'b', w => w.preview.active.clear()]) {
    const w = workspace()
    const pending = w.source()
    change(w)
    await pending
    assert.deepEqual(w.panes, [])
  }
})

test('switching files while fetching a PDF page cancels the scroll', async () => {
  const w = workspace()
  const page = w.preview.doc.getPage
  w.preview.doc.getPage = () => { w.ctx.loadId++; return page() }
  await w.pdf()
  assert.equal(w.pages.position, undefined)
  assert.deepEqual(w.panes, [])
})

test('overlapping requests reuse an in-flight map, failed requests can retry', async () => {
  const w = workspace()
  w.ctx.result = Promise.reject(Error('expired'))
  await w.pdf()
  assert.ok(w.hint.textContent)
  w.ctx.result = map
  await Promise.all([w.pdf(), w.source()])
  assert.equal(w.calls.length, 2)
  assert.deepEqual(w.panes, ['sourcePane'])
})
