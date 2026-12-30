// The feed shares the real editor parser and never reads text from the log DOM.
const test = require('node:test')
const assert = require('node:assert/strict')
const vm = require('node:vm')
const {readFileSync} = require('node:fs')
const {join} = require('node:path')
const script = readFileSync(join(__dirname,'..','..','frontend','js','diagnostics.js'),'utf8')

function setup() {
  const log = {hidden:true, before(){}}
  const ctx = {
    $:() => log, window:{}, busy:false, revision:1, file:'main.tex',
    project:{files:['main.tex','chapter A/sub.tex']},
    document:{createElement:() => ({
      setAttribute(){}, classList:{remove(){}}, replaceChildren(){}, append(){}
    })},
    cm:{on(_, fn) { ctx.change = fn }, lineCount:() => 3, addLineClass(){}, removeLineClass(){}}
  }
  vm.runInNewContext(script,ctx)
  const render = (message, compile = true) => {
    log.hidden = !message
    ctx.window.renderDiagnostics(message,compile)
  }
  return {ctx, render, current:ctx.window.currentCompileIssues}
}

test('current errors use only known project paths, single-line messages, and fresh copies', () => {
  const {render,current} = setup()
  render([
    'note: private trace',
    'error: C:\\chapter A\\sub.tex:1: invalid',
    'error: /main.tex:1: invalid',
    'error: \\\\main.tex:1: invalid',
    'error: chapter A/../main.tex:1: invalid',
    'error: another/sub.tex:1: invalid',
    'error: main.tex:0: invalid',
    'error: .\\chapter A\\.\\sub: 4: Undefined control sequence',
    'l.4 private source text',
    'error: chapter A/sub.tex:4: duplicate',
    'error: main.tex:2: ' + 'x'.repeat(999)
  ].join('\r\n'))
  const first = current()
  assert.equal(first.length,2)
  assert.deepEqual({...first[0]}, {name:'chapter A/sub.tex',line:4,message:'Undefined control sequence',
    hint:'检查命令拼写，以及定义它的宏包是否已加载。'})
  assert.equal(first[1].message.length,500)
  assert.doesNotMatch(JSON.stringify(first), /invalid|private|duplicate/)
  first[0].name = 'other.tex'
  first.pop()
  assert.equal(current().length,2)
  assert.equal(current()[0].name,'chapter A/sub.tex')
})

test('keep locations across input navigation, never offer stale or non-compiler failures', () => {
  const {ctx,render,current} = setup()
  const log = 'error: main.tex:2: Missing $ inserted'
  render(log,false)
  assert.equal(current().length,0)
  ctx.busy = true
  render(log)
  assert.equal(current().length,0)
  ctx.busy = false
  ctx.file = 'chapter A/sub.tex'
  ctx.change(ctx.cm,{origin:'setValue'})
  assert.equal(current().length,1)
  for (const change of [
    () => ctx.change(ctx.cm,{origin:'+input'}),
    () => ctx.revision++,
    () => { ctx.project = {...ctx.project} },
    () => render(''),
    () => render(log,false),
    () => ctx.project.files.shift()
  ]) {
    render(log)
    assert.equal(current().length,1)
    change()
    assert.equal(current().length,0)
  }
})
