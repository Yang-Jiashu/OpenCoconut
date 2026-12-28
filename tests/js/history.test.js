const {readFileSync} = require('node:fs')
const test = require('node:test')
const assert = require('node:assert/strict')
const vm = require('node:vm')
const script = require.resolve('../../frontend/js/history.js')
const {diff} = require(script)

test('line diff keeps unchanged text and numbers, including a distant second edit', () => {
  assert.deepEqual(diff('Same','Same'), [])
  const rows = diff('a\nb\nc\nd\ne', 'a\nB\nc\nd\nE')
  assert.deepEqual(rows.map(r => [r.kind,r.number,r.text]), [
    [' ',1,'a'],['-',2,'b'],['+',2,'B'],[' ',3,'c'],[' ',4,'d'],['-',5,'e'],['+',5,'E']
  ])
  const huge = diff('one\n'.repeat(8000), 'two\n'.repeat(8000))
  assert.ok(huge.length <= 703)
  assert.equal(huge.at(-1).kind,'…')
})

function editor(guest = false) {
  const ui = {}, events = {}, watch = [], applied = []
  const el = tag => ({tag, value:'', before(node){ ui.before = node }, after(node){ ui.after = node },
    setAttribute(){}, replaceChildren(...children){ this.children = children }})
  const tools = {guest}
  const ctx = {
    project:{id:'local'}, file:'main.tex', client:'abcd', dirty:false, saving:false, old:'original',
    revision:1, loadId:0, $:id => ui[id] ||= el(id),
    cm:{on(){}, getOption:() => false, getValue:() => 'draft', getCursor:() => ({}), getScrollInfo:() => ({}),
        setValue:v => applied.push(v), clearHistory(){}, setCursor(){}, scrollTo(){}},
    noteChange(){ ctx.revision++ }, status(){},
    api(op,args){ return new Promise(resolve => watch.push({op,args,resolve})) },
    window:{workspaceTools:tools, addEventListener(name,fn){ events[name] = fn }},
    document:{createElement:el, body:{append(){}}, addEventListener(){}},
    setInterval(fn){ events.tick = fn }, setTimeout(){}
  }
  vm.runInNewContext(readFileSync(script,'utf8'), ctx)
  return {ctx, ui, tools, applied, watch, events}
}

test('polling refreshes clean buffers once, retaining the stamp for small responses', async () => {
  const e = editor()
  const pending = e.events.tick()
  assert.equal(e.watch[0].op,'watch')
  e.watch[0].resolve({stamp:'abc', signal:'one', text:'updated', author:'B', peers:['B'], open:1})
  await pending
  assert.deepEqual(e.applied,['updated'])
  assert.match(e.ui.saved.textContent,/B/)
  assert.match(e.ui.after.textContent,/待处理/)
  const poll = e.events.tick()
  assert.equal(e.watch[1].args.stamp,'abc')
  e.watch[1].resolve({stamp:'abc', signal:'one'})
  await poll
  assert.deepEqual(e.applied,['updated'])
})

test('dirty buffers survive conflicting saves, including in the guest window', async () => {
  for (const guest of [true,false]) {
    const e = editor(guest)
    e.ctx.dirty = true
    const pending = e.events.tick()
    e.watch[0].resolve({text:'different',stamp:'new'})
    await pending
    assert.deepEqual(e.applied,[])
    assert.equal(e.ctx.old,'original')
    assert.equal(e.ui.before.hidden,false)
    assert.equal(typeof e.tools.review,'function')
    assert.equal(typeof e.tools.history,guest ? 'undefined' : 'function')
  }
})

test('late poll cannot clobber typing, a pending write, or the next file', async () => {
  for (const change of [{revision:3}, {saving:true}, {file:'b.tex'}, {loadId:2}, {project:null}]) {
    const e = editor()
    const pending = e.events.tick()
    Object.assign(e.ctx, change)
    e.watch[0].resolve({text:'late'})
    await pending
    assert.deepEqual(e.applied,[])
  }
})
