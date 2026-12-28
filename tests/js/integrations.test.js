// The integration dialog must work in WKWebView without browser confirm().
const test = require('node:test')
const assert = require('node:assert/strict')
const vm = require('node:vm')
const {readFileSync} = require('node:fs')
const {join} = require('node:path')
const source = readFileSync(join(__dirname, '../../frontend/js/integrations.js'), 'utf8')
const flush = () => new Promise(resolve => setImmediate(resolve))

class Element {
  constructor(tag) { this.tag = tag; this.children = [] }
  set innerHTML(html) {
    this.parts = {}
    for (const selector of ['strong','p','.integration-content','[role=status]','button']) {
      this.parts[selector] = new Element(selector)
    }
  }
  querySelector(sel) { return this.parts[sel] }
  all() { return this.children.flatMap(child => [child, ...child.all()]) }
  querySelectorAll(sel) {
    assert.equal(sel, 'input:checked')
    return this.all().filter(node => node.checked)
  }
  setAttribute(name, val) { this[name] = val }
  append(...nodes) { for (const n of nodes) { n.parent=this; this.children.push(n) } }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes) }
  before(node) {
    this.parent.children.splice(this.parent.children.indexOf(this),0,node)
    node.parent = this.parent
  }
  focus(){}
  showModal() { this.open = true }
  close() { this.open = false; this.onclose() }
}

function workspace(mode = 'push') {
  const calls = [], reloads = [], document = {body:new Element('body'),createElement:tag=>new Element(tag)}
  const window = {workspaceTools:{}}
  const repo = {repo:'demo/paper', head:'a'.repeat(40), remote:'b'.repeat(40), branch:'main',
    files:[{name:'main.tex',status:'M'},{name:'extra.tex',status:'??'}], paths:['main.tex']}
  const api = async (op, data) => {
    assert.equal(op, 'integration')
    calls.push(data)
    if (data.kind === 'status') return repo
    if (data.kind === 'review') return {...repo, token:'review-1', mode}
    if (data.kind === 'search') return {items:[{key:'QWERTY12',title:'Demo'}]}
    if (data.kind === 'preview') return {changes:[{key:'k',entry:'display'}],skipped:[],token:'bib-1',path:data.path}
    if (data.kind === 'zotero') return {}
    return {changed:mode === 'pull',commit:'a1234567'}
  }
  const ctx = {window,document,api, project:{files:['main.tex'],main:'main.tex'},file:'main.tex',
    cm:{getOption:()=>false},save:async()=>{},load:async (_,path)=>reloads.push(path),
    refreshFiles:async changed => reloads.push(changed)}
  vm.runInNewContext(source,ctx)
  const content = document.body.children[0].parts['.integration-content']
  const inputs = () => content.all().filter(node => node.tag==='input')
  const click = async text => {
    const button = content.all().find(n=>n.tag==='button' && n.textContent===text)
    assert.ok(button, text)
    await button.onclick()
  }
  return {tools:window.workspaceTools, calls, inputs, click, reloads, content}
}

test('GitHub inspection is local, then selected changes require a separate in-app confirmation', async () => {
  const w = workspace()
  w.tools.git()
  await flush()
  assert.deepEqual(w.calls.map(x=>x.kind), ['status'])
  await w.click('检查远端差异')
  await w.click('提交并推送')
  assert.equal(w.calls.length, 2)
  w.inputs().find(n=>n.type==='checkbox').checked = true
  w.inputs().find(n=>n.maxLength).value = 'Edit title'
  await w.click('提交并推送')
  assert.equal(w.calls.length, 2)
  assert.ok(!w.content.all().some(n=>n.textContent==='extra.tex'))
  await w.click('返回核对')
  await w.click('提交并推送')
  await w.click('确认提交并推送')
  assert.deepEqual([...w.calls[2].names], ['main.tex'])
  assert.equal(w.calls[2].confirmed,true)
  assert.equal(w.calls[2].token,'review-1')
})

test('fast-forward requests and reloads happen only after preview and confirmation', async () => {
  const w = workspace('pull')
  w.tools.git()
  await flush()
  await w.click('检查远端差异')
  await w.click('拉取并快进')
  assert.deepEqual(w.reloads, [])
  assert.equal(w.calls.length, 2)
  await w.click('确认拉取并快进')
  assert.equal(w.calls[2].kind,'pull')
  assert.deepEqual(w.reloads, [true,'main.tex'])
})

test('no Zotero request on open, and only the selected entry is previewed before writing', async () => {
  const w = workspace()
  w.tools.zotero()
  assert.deepEqual(w.calls, [])
  await w.click('检索')
  w.inputs().find(n=>n.type==='checkbox').checked = true
  await w.click('预览勾选文献')
  assert.deepEqual(w.calls.map(c=>c.kind), ['search','preview'])
  assert.deepEqual([...w.calls[1].keys],['QWERTY12'])
  await w.click('确认写入 1 条')
  assert.equal(w.calls[2].token,'bib-1')
  assert.equal(w.calls[2].confirmed,true)
  assert.deepEqual(w.reloads,[true])
})
