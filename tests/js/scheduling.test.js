// Run with node --test tests/js/scheduling.test.js. No browser, network or TeX needed.
const test = require('node:test')
const assert = require('node:assert/strict')
const {readFileSync} = require('node:fs')
const {join} = require('node:path')
const vm = require('node:vm')
const script = readFileSync(join(__dirname, '..', '..', 'frontend', 'js', 'app.js'), 'utf8')
const flush = () => new Promise(resolve => setImmediate(resolve))

// Run the production event handlers against a virtual clock. Each simulated
// compiler response can complete independently, even after abort or navigation.
function editor({holdRead = false} = {}) {
  let time = 0, seq = 0, text = '', releaseRender
  const timers = new Map(), ui = {}, events = {}, requests = [], builds = [], proofs = [], shown = []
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
    getValue:() => text, setValue:v => { text = v }, setOption(){}, getOption(){}, clearHistory(){}, refresh(){},
    getInputField:() => ({addEventListener(name,fn){ events[name] = fn }}),
    on(name, fn){ events[name] = fn }
  }
  const preview = {
    generation:0, numPages:0, page:1,
    proofPage(){ return this.page },
    clearProof(){ this.proof = null },
    async showProof(blob, page){ this.proof = [blob.name, page] },
    cancelPending(){ this.generation++ },
    clear(){ this.cancelPending(); this.etag = null; this.numPages = 0 },
    async show(blob) {
      const token = ++this.generation
      if (this.block) await new Promise(resolve => { releaseRender = resolve })
      if (token !== this.generation) return 0
      this.clearProof()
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
      if (req.op === 'prepareEdit' || (holdRead && req.op === 'read'))
        return new Promise(resolve => {
          req.reply = value => resolve({ok:true, headers:{get(){}}, json:() => ({value})})
        })
      if (req.op !== 'build' && req.op !== 'proof') {
        return {ok:true, headers:{get(){}}, json:() => ({value:'example'})}
      }
      if (req.op === 'proof') proofs.push(req)
      else builds.push(req)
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
  return {run, ui, builds, proofs, shown, preview, tick, events, requests,
    hints:() => requests.filter(r => r.op === 'prepareEdit'),
    longPaper(){
      run("project.files = []; compiled = revision; preview.numPages = 93; preview.sync = 'base'")
    },
    saves:() => requests.filter(r => r.op === 'save'),
    edit(value, origin = '+input', line, removed){
      text = value
      events.change(cm, {origin, from:{line}, text:value.split('\n'), removed})
    },
    auto(enabled){ ui.auto.checked = enabled; ui.auto.onchange() },
    enter(shiftKey = false){ events.keydown({key:'Enter',ctrlKey:true,shiftKey,preventDefault(){}}) },
    ctrlS(){ events.keydown({key:'s',ctrlKey:true,preventDefault(){}}) },
    render(){ releaseRender() }
  }
}

test('only a previously compiled base gets marked, even across an unsaved burst', async () => {
  const e = editor()
  e.auto(false)
  e.enter()
  await e.tick()
  e.builds[0].finish('good')
  await e.tick()
  e.edit('a')
  e.edit('ab')
  await e.tick(130)
  e.edit('abc')
  await e.tick(130)
  assert.deepEqual(e.saves().map(s => s.compiledBase),[true,false])
  assert.equal(e.builds.length,1)
})

test('a joined build follows the current revision through saving and PDF loading without double compiling', async () => {
  const e = editor()
  e.enter()
  await e.tick()
  e.edit('new voice edit')
  let settled = 0
  const request = () => e.run('build()').then(() => settled++)
  const a = request()
  e.builds[0].finish('old')
  await e.tick()
  const b = request()
  assert.equal(e.builds.length, 2)
  assert.equal(settled, 0)
  e.preview.block = true
  e.builds[1].finish('new')
  await e.tick()
  assert.equal(settled, 0)
  e.render()
  await Promise.all([a,b])
  assert.equal(settled, 2)
  assert.deepEqual(e.shown,['new'])
  assert.equal(e.builds.length, 2)
})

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

test('a proof shows only the chosen page and never replaces the download or confirms success', async () => {
  const e = editor()
  e.preview.numPages = 93
  e.preview.page = 3
  e.ui.download.href = 'blob:original'
  e.edit('new title')
  await e.tick(200)
  assert.equal(e.proofs.length, 1)
  assert.equal(e.proofs[0].page, 3)
  assert.notEqual(e.proofs[0].client, e.builds[0].client)
  e.proofs[0].finish('partial')
  await e.tick()
  assert.deepEqual(e.preview.proof, ['partial', 3])
  assert.equal(e.ui.download.href, 'blob:original')
  assert.equal(e.run('compiled'), -1)
  e.builds[0].fail(Error('bad last chapter'))
  await e.tick()
  assert.equal(e.preview.proof, null)
  assert.equal(e.ui.download.href, 'blob:original')
  assert.match(e.ui.errors.textContent, /bad last chapter/)
})

test('a new edit, a finished build and a manual bypass invalidate late proofs', async () => {
  const e = editor()
  e.preview.numPages = 50
  e.edit('one')
  await e.tick(240)
  e.edit('two')
  e.proofs[0].finish('obsolete')
  e.builds[0].finish('obsolete')
  await e.tick(250)
  assert.equal(e.preview.proof, null)
  e.builds[1].finish('final')
  await e.tick()
  e.proofs[1].finish('late')
  await e.tick()
  assert.equal(e.preview.proof, null)
  assert.equal(e.ui.download.href, 'blob:final')
  e.preview.numPages = 50
  e.edit('three')
  await e.tick(250)
  e.enter(true)
  e.proofs[2].finish('ignored')
  await e.tick()
  assert.equal(e.preview.proof, null)
  e.builds[2].finish('ignored')
  await e.tick()
  assert.equal(e.builds[3].force, true)
  assert.equal(e.proofs.length, 3)
})

test('short papers, distant or hidden pages and strict mode skip extra TeX work', async () => {
  for (const [pages, page, strict] of [[6,1,false],[100,13,false],[18,7,false],[70,0,false],[50,2,true]]) {
    const e = editor()
    e.preview.numPages = pages
    e.preview.page = page
    e.run('project.strict = ' + strict)
    e.edit('chapter')
    await e.tick(500)
    assert.equal(e.proofs.length, 0)
    assert.equal(e.builds.length, 1)
  }
})

test('opening a large source tree can preview page one before any successful build', async () => {
  const e = editor()
  e.run("project.files = ['1.tex', '2.tex', '3.tex', '4.tex', '5.tex', '6.tex']; $('pages').clientWidth = 600; $('pages').clientHeight = 800; build({resume:true})")
  await e.tick()
  assert.equal(e.proofs.length, 1)
  assert.equal(e.proofs[0].opening, true)
  assert.equal(e.proofs[0].page, 1)
  e.proofs[0].finish('prefix')
  await e.tick()
  assert.deepEqual(e.preview.proof, ['prefix', 1])
  assert.equal(e.ui.download.href, undefined)
  e.builds[0].finish('complete')
  await e.tick()
  assert.equal(e.preview.proof, null)
  assert.equal(e.ui.download.href, 'blob:complete')
})

test('live edits stay local during a burst, then converge on one full build', async () => {
  const e = editor()
  let calls = 0
  e.run("$('instant').hidden = true")
  e.preview.instant = {
    change(){ calls++; e.ui.instant.hidden = false },
    clear(){ e.ui.instant.hidden = true }
  }
  e.preview.numPages = 93
  e.edit('a')
  await e.tick(100)
  for (let i=0; i<10; i++) {
    e.edit('b'+i)
    await e.tick(275)
    assert.equal(e.builds.length, 0)
  }
  assert.equal(calls,11)
  assert.equal(e.ui.instant.hidden,false)
  await e.tick(145)
  assert.equal(e.builds.length,1)
  e.builds[0].fail(Error('invalid reference'))
  await e.tick()
  assert.equal(e.ui.instant.hidden,true)
  assert.match(e.ui.errors.textContent,/invalid reference/)
  e.auto(false)
  e.edit('manual mode')
  assert.equal(calls,11)
})

test('reused bytes may carry a new source map, and an unavailable map clears the old one', async () => {
  const e = editor()
  for (const [name,sync] of [['first','a'],[null,'b'],['next',null]]) {
    e.enter()
    await e.tick()
    e.builds.at(-1).finish(name,{sync})
    await e.tick()
    assert.equal(e.preview.sync,sync)
  }
})

test('undo and redo request replay promptly, while the auto toggle still wins', async () => {
  const e = editor()
  e.edit('a', 'undo')
  e.edit('b', 'undo')
  await e.tick(17)
  assert.equal(e.builds.length, 1)
  e.builds[0].finish('old', {reused:true, replay:'revision'})
  await e.tick(1)
  assert.match(e.ui.status.textContent, /已恢复版本 PDF/)
  e.edit('c', 'redo')
  await e.tick(17)
  assert.equal(e.builds.length, 2)
  e.builds[1].finish(null, {reused:true, replay:'inputs'})
  await e.tick(1)
  assert.match(e.ui.status.textContent, /已复用 PDF/)
  e.auto(false)
  e.edit('a', 'undo')
  await e.tick(500)
  assert.equal(e.builds.length, 2)
})

test('manual check of an already compiled revision validates the full build without a parallel proof', async () => {
  const e = editor()
  e.preview.numPages = 40
  e.run('compiled = revision')
  e.enter()
  await e.tick()
  assert.equal(e.builds.length,1)
  assert.equal(e.proofs.length,0)
  e.builds[0].finish('verified')
  await e.tick()
})

test('confirmed edits save and compile promptly even in a long paper with an active instant preview', async () => {
  for (const origin of ['ai', 'voice-edit', 'paste', 'citation', 'figure', 'replaceAll','replace','format','comment']) {
    const e = editor()
    e.preview.numPages = 45
    e.preview.instant = {change(){ e.ui.instant.hidden = false }, clear(){}}
    e.edit('typing')
    await e.tick(50)
    e.edit('intermediate', origin)
    e.edit('confirmed', origin)
    await e.tick(15)
    assert.equal(e.builds.length, 0)
    await e.tick(1)
    assert.deepEqual(e.saves().map(r => r.text), ['confirmed'])
    assert.deepEqual(e.builds.map(r => r.time), [66])
    e.builds[0].finish('new')
    await e.tick(500)
    assert.equal(e.saves().length, 1)
    assert.equal(e.builds.length, 1)
  }
})

test('typing again or disabling auto cancels a confirmed edit timer without losing the save', async () => {
  const e = editor()
  e.edit('proposed', 'voice-edit')
  await e.tick(8)
  e.edit('revised')
  await e.tick(199)
  assert.equal(e.builds.length, 0)
  await e.tick(1)
  e.builds[0].finish('revised')
  await e.tick()
  e.edit('accepted', 'ai')
  e.auto(false)
  await e.tick(500)
  assert.equal(e.builds.length, 1)
  assert.deepEqual(e.saves().map(r => r.text), ['revised', 'accepted'])
})

test('manual compilation and large imports can preview with automatic builds off', async () => {
  const e = editor()
  e.auto(false)
  e.run("project.files = Array(6).fill('part.tex'); $('pages').clientWidth = 600; $('pages').clientHeight = 800; build({resume:true})")
  await e.tick()
  assert.equal(e.proofs.length, 1)
  assert.equal(e.proofs[0].opening, true)
  e.proofs[0].finish('first')
  await e.tick()
  assert.deepEqual(e.preview.proof, ['first', 1])
  e.builds[0].finish('full')
  await e.tick()
  e.preview.numPages = 26
  e.edit('edited')
  await e.tick(800)
  assert.equal(e.builds.length, 1)
  assert.equal(e.proofs.length, 1)
  e.enter()
  await e.tick()
  e.proofs[1].finish('revised')
  await e.tick()
  assert.deepEqual(e.preview.proof, ['revised', 1])
  assert.equal(e.ui.download.href, 'blob:full')
  e.builds[1].finish('complete')
  await e.tick()
  assert.equal(e.preview.proof, null)
  assert.equal(e.ui.download.href, 'blob:complete')
})

test('only an edit to the current main document can hint where to pause the next pass', async () => {
  const e = editor()
  e.edit('edited', '+input', 107)
  e.enter()
  await e.tick()
  assert.equal(e.builds[0].editLine, 107)
  e.builds[0].finish('ok')
  await e.tick()
  e.run("file = 'chapter.tex'")
  e.edit('chapter', '+input', 54)
  e.enter()
  await e.tick()
  assert.equal(e.builds[1].editLine, undefined)
})


test('read and prepare overlap, and an accepted hint speeds up the first edit', async () => {
  const e = editor({holdRead:true})
  e.longPaper()
  const loading = e.run("load(project, 'intro.tex')")
  await e.tick()
  assert.deepEqual(e.requests.map(r => [r.op,r.file]), [['read','intro.tex'],['prepareEdit','intro.tex']])
  assert.equal(e.hints()[0].sync,'base')
  e.requests[0].reply('old')
  await loading
  e.events.focus()
  e.edit('updated')
  await e.tick(80)
  e.hints()[0].reply(true)
  await e.tick(39)
  assert.equal(e.builds.length,0)
  await e.tick(1)
  assert.equal(e.hints().length,1)
  assert.equal(e.builds[0].time,120)
  assert.equal(e.saves()[0].file,'intro.tex')
  assert.equal(e.saves()[0].text,'updated')
  assert.equal(e.proofs.length,0)
  e.builds[0].finish('already complete')
  await e.tick(500)
  assert.equal(e.proofs.length,0)
  assert.deepEqual(e.shown,['already complete'])
})

test('refused and unanswered hints never block builds or accelerate the typing timer', async () => {
  for (const reply of [false, undefined]) {
    const e = editor()
    e.longPaper()
    e.events.focus()
    if (reply !== undefined) e.hints()[0].reply(reply)
    await e.tick()
    e.events.mousedown()
    e.edit('edited')
    await e.tick(199)
    assert.equal(e.hints().length,1)
    assert.equal(e.builds.length,0)
    await e.tick(1)
    assert.equal(e.builds[0].time,200)
    assert.equal(e.proofs.length,1)
  }
})

test('a rejected hint can retry on later activity without waking the engine on a timer', async () => {
  const e = editor()
  e.longPaper()
  e.events.focus()
  e.hints()[0].reply(false)
  await e.tick(2000)
  assert.equal(e.hints().length,1)
  e.events.mousedown()
  e.hints()[1].reply(true)
  await e.tick()
  e.events.focus()
  e.edit('new')
  await e.tick(120)
  assert.equal(e.hints().length,2)
  assert.equal(e.builds.length,1)
  await e.tick(299)
  assert.equal(e.proofs.length,0)
  await e.tick(1)
  assert.equal(e.proofs.length,1)
})

test('only the last switched file can queue behind a running preparation', async () => {
  const e = editor()
  e.longPaper()
  for (const name of ['a.tex','b.tex','c.tex']) await e.run("load(project, '"+name+"')")
  assert.deepEqual(e.hints().map(r => r.file), ['a.tex'])
  e.hints()[0].reply(true)
  await e.tick()
  assert.deepEqual(e.hints().map(r => r.file), ['a.tex','c.tex'])
  e.hints()[1].reply(false)
  await e.tick()
  e.edit('latest')
  await e.tick(199)
  assert.equal(e.builds.length,0)
  await e.tick(1)
  assert.equal(e.builds[0].file,'c.tex')
})

test('a stale preparation cannot wake another project or enable its fast path', async () => {
  const e = editor()
  e.longPaper()
  e.events.focus()
  await e.run("load(project, 'old.tex')")
  await e.run("load({id:'b',main:'new.tex',files:[]}, 'new.tex')")
  e.hints()[0].reply(true)
  await e.tick()
  assert.equal(e.hints().length,1)
  assert.equal(e.builds[0].id,'b')
  e.builds[0].finish('new')
  await e.tick()
  e.edit('changed')
  await e.tick(199)
  assert.equal(e.builds.length,1)
})

test('accepted hints coalesce typing and wait for IME commit without stale builds', async () => {
  const e = editor()
  e.longPaper()
  e.events.focus()
  e.hints()[0].reply(true)
  await e.tick()
  for (let i=0; i<12; i++) { e.edit('abc'+i); await e.tick(100) }
  e.events.compositionstart()
  await e.tick(500)
  e.edit('zhong')
  await e.tick(500)
  e.edit('中文')
  await e.tick(500)
  assert.equal(e.builds.length,0)
  e.events.compositionend()
  await e.tick(120)
  assert.equal(e.builds.length,1)
  assert.equal(e.saves().at(-1).text,'中文')
})

test('disabling automatic compilation drops a held composition request', async () => {
  const e = editor()
  e.events.compositionstart()
  e.edit('中文')
  await e.tick(500)
  e.auto(false)
  e.events.compositionend()
  await e.tick(500)
  assert.equal(e.builds.length,0)
  assert.equal(e.saves().at(-1).text,'中文')
})

test('a warm editor without local preview also coalesces sustained input', async () => {
  const e = editor()
  e.longPaper()
  e.events.focus()
  e.hints()[0].reply(true)
  await e.tick()
  e.edit('a')
  await e.tick(100)
  for (let i=0; i<8; i++) {
    e.edit('abcd'+i)
    await e.tick(275)
  }
  assert.equal(e.builds.length,0)
  await e.tick(45)
  assert.equal(e.builds.length,1)
  assert.equal(e.saves().at(-1).text,'abcd7')
})

test('a single selection replacement is a complete edit but follow-up typing still coalesces', async () => {
  for (const origin of ['+input', null]) {
    const e = editor()
    e.longPaper()
    e.edit('D', origin, 2, ['A'])
    await e.tick(15)
    assert.equal(e.builds.length,0)
    await e.tick(1)
    assert.deepEqual(e.saves().map(s => s.text), ['D'])
    assert.equal(e.builds.length,1)
    e.builds[0].finish('changed')
    await e.tick(50)
    e.edit('E', origin, 2, ['D'])
    await e.tick(100)
    assert.equal(e.builds.length,1)
    e.edit('End')
    await e.tick(200)
    assert.equal(e.builds.length,2)
    assert.equal(e.saves().at(-1).text,'End')
  }
})

test('selection replacement honors cancellation, compositions and typing-only actions', async () => {
  const e = editor()
  e.longPaper()
  e.events.compositionstart()
  e.edit('词', '+input', 5, ['旧词'])
  await e.tick(500)
  assert.equal(e.builds.length,0)
  e.events.compositionend()
  e.auto(false)
  await e.tick(500)
  assert.equal(e.builds.length,0)
  for (const [added, removed, origin] of [['', ['abc'], '+input'], ['x', [''], '+input'],
           ['suffix', ['prefix'], 'completion']]) {
    const t = editor()
    t.edit(added, origin, 5, removed)
    await t.tick(199)
    assert.equal(t.builds.length,0)
    await t.tick(1)
    assert.equal(t.builds.length,1)
  }
})
