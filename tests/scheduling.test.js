// Run with node --test tests/scheduling.test.js. No browser, network or TeX needed.
const test = require('node:test')
const assert = require('node:assert/strict')
const {readFileSync} = require('node:fs')
const {join} = require('node:path')
const vm = require('node:vm')
const script = readFileSync(join(__dirname, '..', 'app.js'), 'utf8')
const flush = () => new Promise(resolve => setImmediate(resolve))

// Run the production event handlers against a virtual clock. Each simulated
// compiler response can complete independently, even after abort or navigation.
function editor() {
  let time = 0, seq = 0, text = '', releaseRender
  const timers = new Map(), ui = {}, events = {}, requests = [], builds = [], shown = []
  function element(id) {
    return ui[id] ||= {style:{}, title:'', hidden:true, replaceChildren(){},
      removeAttribute(name){ delete this[name] }}
  }
  element('auto').checked = true
  element('download')
  async function tick(ms = 0) {
    const end = time + ms
    await flush()
    while (timers.size) {
      const [id, timer] = [...timers].sort((a,b) => a[1].when - b[1].when)[0]
      if (timer.when > end) break
      time = timer.when
      timers.delete(id)
      timer.fn()
      await flush()
    }
    time = end
  }
  const cm = {
    getValue:() => text, setValue:v => { text = v }, setOption(){}, clearHistory(){}, refresh(){},
    on(name, fn){ events[name] = fn }
  }
  const preview = {
    generation:0,
    cancelPending(){ this.generation++ },
    clear(){ this.cancelPending(); this.etag = null; this.numPages = 0 },
    async show(blob) {
      const token = ++this.generation
      if (this.block) await new Promise(resolve => { releaseRender = resolve })
      if (token !== this.generation) return 0
      shown.push(blob.name)
      this.etag = blob.etag
      return this.numPages = 2
    }
  }
  const context = vm.createContext({
    navigator:{platform:'Linux'}, pdfjsLib:{GlobalWorkerOptions:{}}, AbortController,
    CodeMirror:() => cm, Preview:class { constructor(){ return preview } }, Option:class {},
    URL:{createObjectURL:blob => 'blob:' + blob.name, revokeObjectURL(){}},
    window:{addEventListener(name,fn){ events[name] = fn }, showWorkspace(){}},
    document:{getElementById:element, querySelectorAll:() => [], querySelector:q => q === '[name=session]' ? {content:'testing'} : null},
    performance:{now:() => time}, clearTimeout:id => timers.delete(id),
    setTimeout(fn, ms){ timers.set(++seq, {when:time + ms, fn}); return seq },
    fetch(_, options) {
      const req = {...JSON.parse(options.body), time, headers:options.headers, signal:options.signal}
      requests.push(req)
      if (req.op !== 'build') {
        return {ok:true, headers:{get(){}}, json:() => ({value:'example'})}
      }
      builds.push(req)
      return new Promise((resolve, reject) => {
        req.finish = (name, info) => resolve({
          ok:true, status:name ? 200 : 204,
          headers:{get:key => key === 'ETag' ? name : key === 'X-Compile' ? JSON.stringify(info) : 'application/pdf'},
          blob:() => ({name})
        })
        req.fail = reject
      })
    }
  })
  const run = source => vm.runInContext(source, context)
  run(script)
  run("project = {id:'a',main:'main.tex'}; file = 'main.tex'; old = ''")
  return {run, ui, builds, shown, preview, tick,
    saves:() => requests.filter(r => r.op === 'save'),
    edit(value){ text = value; events.change(cm, {origin:'+input'}) },
    auto(enabled){ ui.auto.checked = enabled; ui.auto.onchange() },
    enter(shiftKey = false){ events.keydown({key:'Enter',ctrlKey:true,shiftKey,preventDefault(){}}) },
    ctrlS(){ events.keydown({key:'s',ctrlKey:true,preventDefault(){}}) },
    render(){ releaseRender() }
  }
}

test('continuous input saves within 1.2s but waits for 200ms of quiet before compiling', async () => {
  const e = editor()
  for (let i = 0; i < 25; i++) { e.edit(String(i)); await e.tick(100) }
  assert.deepEqual(e.saves().map(r => r.time), [1200,2400])
  await e.tick(99)
  assert.equal(e.builds.length, 0)
  await e.tick(1)
  assert.equal(e.builds[0].time, 2600)
  assert.equal(e.saves().at(-1).text, '24')
  assert.equal(e.builds[0].force, undefined)
})

test('slow project raises debounce to 400ms, manual requests remain immediate and merge', async () => {
  const e = editor()
  e.edit('first')
  e.enter()
  e.ui.compile.onclick({})
  await e.tick(1800)
  e.enter()
  assert.equal(e.builds.length, 1)
  assert.equal(e.builds[0].time, 0)
  e.builds[0].finish('first')
  await e.tick()
  assert.match(e.ui.status.textContent, /1800 ms/)
  e.edit('second')
  await e.tick(399)
  assert.equal(e.builds.length, 1)
  await e.tick(1)
  assert.equal(e.builds.length, 2)
})

test('disabling auto cancels queued work and still autosaves; Shift triggers one forced build', async () => {
  const e = editor()
  e.enter()
  await e.tick()
  e.edit('new')
  await e.tick(250)
  e.auto(false)
  e.builds[0].finish('obsolete')
  e.edit('latest')
  await e.tick(120)
  assert.equal(e.saves().at(-1).text, 'latest')
  await e.tick(2000)
  assert.equal(e.builds.length, 1)
  assert.deepEqual(e.shown, [])
  e.enter(true)
  await e.tick()
  e.ui.compile.onclick({shiftKey:true})
  e.builds[1].finish('latest')
  await e.tick()
  assert.equal(e.builds.length, 2)
  assert.equal(e.builds[1].force, true)
})

test('only the newest settled revision runs after an in-flight request', async () => {
  const e = editor()
  e.enter()
  for (const update of ['one','two','three']) { await e.tick(); e.edit(update); await e.tick(230) }
  assert.equal(e.builds.length, 1)
  e.builds[0].fail(Error('stale log'))
  await e.tick()
  assert.equal(e.builds.length, 2)
  assert.equal(e.ui.errors.textContent, '')
  e.builds[1].finish('three')
  await e.tick()
  assert.deepEqual(e.shown, ['three'])
  assert.equal(e.run('compiled === revision'), true)
})

test('204 reuses an identical PDF and download URL; only build sends the preview tag', async () => {
  const e = editor()
  e.enter()
  await e.tick()
  assert.equal(e.builds[0].headers['X-Preview-ETag'], undefined)
  e.builds[0].finish('first')
  await e.tick()
  e.edit('comment')
  await e.tick(200)
  assert.equal(e.saves()[0].headers['X-Preview-ETag'], undefined)
  assert.equal(e.builds[1].headers['X-Preview-ETag'], 'first')
  e.builds[1].finish(null)
  await e.tick()
  assert.deepEqual(e.shown, ['first'])
  assert.equal(e.ui.download.href, 'blob:first')
  assert.match(e.ui.status.textContent, /^已复用 PDF · 2 页/)
  assert.equal(e.run('compiled === revision'), true)
})

test('a new edit invalidates a pending PDF parse and prevents obsolete downloads', async () => {
  const e = editor()
  e.preview.block = true
  e.enter()
  await e.tick()
  e.builds[0].finish('stale')
  await e.tick()
  e.edit('next')
  e.render()
  await e.tick()
  assert.deepEqual(e.shown, [])
  assert.equal(e.ui.download.href, undefined)
  assert.equal(e.run('compiled'), -1)
})

test('switching projects aborts old work and isolates late responses', async () => {
  const e = editor()
  e.enter()
  await e.tick()
  await e.run("load({id:'b',main:'new.tex',title:'B',files:['new.tex']},'new.tex')")
  await e.tick()
  assert.equal(e.builds[0].signal.aborted, true)
  assert.equal(e.builds[1].id, 'b')
  e.builds[1].finish('b')
  await e.tick()
  e.builds[0].finish('a')
  await e.tick()
  assert.deepEqual(e.shown, ['b'])
  assert.equal(e.ui.download.download, 'new.pdf')
})

test('Shift click during a normal request queues just one explicit cache bypass', async () => {
  const e = editor()
  e.enter()
  await e.tick()
  e.ui.compile.onclick({shiftKey:true})
  e.enter(true)
  e.enter()
  e.builds[0].finish('cached')
  await e.tick()
  assert.equal(e.builds[1].force, true)
  e.builds[1].finish('fresh')
  await e.tick()
  assert.equal(e.builds.length, 2)
  assert.deepEqual(e.shown, ['fresh'])
})

test('Ctrl+S keeps one normal manual request even when auto is switched off', async () => {
  const e = editor()
  e.enter()
  await e.tick()
  e.edit('final')
  await e.tick(200)
  e.ctrlS()
  e.auto(false)
  e.builds[0].finish('old')
  await e.tick()
  assert.equal(e.builds.length, 2)
  assert.equal(e.builds[1].force, undefined)
  e.builds[1].finish('final')
  await e.tick()
  assert.deepEqual(e.shown, ['final'])
})

test('going home discards queued work and ignores an old project error', async () => {
  const e = editor()
  e.enter()
  await e.tick()
  e.edit('latest')
  await e.tick(200)
  e.run('clearTimeout(compileTimer); pending = false; revision++; project = null; preview.clear()')
  e.builds[0].fail(Error('old error'))
  await e.tick(2000)
  assert.equal(e.builds.length, 1)
  assert.equal(e.ui.errors.textContent, '')
  assert.deepEqual(e.shown, [])
})

test('a matching older project shows the cached page before rechecking it once', async () => {
  const e = editor()
  e.run('build({resume:true})')
  await e.tick()
  assert.equal(e.builds[0].resume, true)
  e.builds[0].finish('earlier', {reused:true, refresh:true})
  await e.tick()
  assert.deepEqual(e.shown, ['earlier'])
  assert.equal(e.run('compiled'), -1)
  assert.equal(e.builds.length, 2)
  assert.equal(e.builds[1].resume, false)
  await e.tick(2200)
  assert.match(e.ui.status.textContent, /2 s/)
  e.builds[1].finish('checked')
  await e.tick()
  assert.equal(e.run('compiled'), 0)
  assert.equal(e.builds.length, 2)
  assert.deepEqual(e.shown, ['earlier', 'checked'])
})
