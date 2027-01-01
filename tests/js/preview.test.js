// Deterministic page paints, without a browser, PDF files or a real worker.
const test = require('node:test')
const assert = require('node:assert/strict')
const {readFileSync} = require('node:fs')
const {join} = require('node:path')
const vm = require('node:vm')
const script = readFileSync(join(__dirname, '..', '..', 'frontend', 'js', 'preview.js'), 'utf8')
const flush = () => new Promise(resolve => setImmediate(resolve))

// Sheet geometry follows the preview's paper width and aspect ratio. The
// synthetic worker lets a cancelled render finish after a replacement job.
function viewer(width = 640) {
  const jobs = [], frames = [], errors = []
  class Element {
    constructor(tag) {
      this.tag = tag
      this.dataset = {}
      this.style = {setProperty(key, value){ this[key] = value }}
      this.children = []
      this.classList = {add(){}}
    }
    addEventListener(){}
    setAttribute(key, value){ this[key] = value }
    removeAttribute(key){ delete this[key] }
    scrollTo(x, y){ this.scrollLeft = x; this.scrollTop = y }
    appendChild(el) {
      if (el.tag === 'fragment') this.children.push(...el.children)
      else this.children.push(el)
    }
    replaceChildren(...nodes){ this.children = nodes }
    remove(){ root.children.splice(this.index, 1) }
    get lastElementChild(){ return this.children.at(-1) }
    get index(){ return Number(this.dataset.pageNumber) - 1 }
    get nextElementSibling(){ return root.children[this.index + 1] }
    get previousElementSibling(){ return root.children[this.index - 1] }
    get offsetTop(){
      return root.children.slice(0, this.index).reduce((y, node) => y + node.offsetHeight + 16, 20)
    }
    get offsetWidth(){ return parseInt(root.style['--paper-width']) || 600 }
    get offsetHeight(){ return Math.round(this.offsetWidth / (this.style.aspectRatio || root.style['--paper-ratio'])) }
    getContext(){ return {canvas:this, drawImage(){}} }
  }
  const root = new Element('root')
  root.clientWidth = width
  root.clientHeight = 500
  root.scrollTo(0, 0)
  const window = {}
  vm.runInNewContext(script, {
    window, devicePixelRatio:2, ResizeObserver:class {
      constructor(notify) { this.notify = notify }
      observe(){}
    },
    document:{createElement:tag => new Element(tag), createDocumentFragment:() => new Element('fragment')},
    getComputedStyle:() => ({paddingLeft:'20px', paddingRight:'20px'}),
    requestAnimationFrame:fn => frames.push(fn),
    pdfjsLib:{
      PDFWorker:class {
        constructor() { this.promise = Promise.resolve() }
        destroy() { this.destroyed = true }
      },
      getDocument:({data, worker}) => {
        data.worker = worker
        return {promise:Promise.resolve(data), destroy:() => data.destroy()}
      },
      renderTextLayer:() => ({promise:Promise.resolve()})
    }
  })
  const preview = new window.Preview(root, error => errors.push(error))
  function pdf(etag, numPages = 100, heights = {}) {
    return {
      etag, numPages, async arrayBuffer(){ return this },
      async destroy(){ this.destroyed = true },
      async getPage(n) {
        return {
          getViewport:({scale}) => ({scale, width:500 * scale, height:(heights[n] || 700) * scale}),
          streamTextContent:() => { this.lastTextPage = n }, cleanup(){},
          render({canvasContext}) {
            const job = {n, etag, canvas:canvasContext.canvas, cancel(){ this.cancelled = true }}
            job.promise = new Promise((resolve, reject) => { job.finish = resolve; job.fail = reject })
            jobs.push(job)
            return job
          }
        }
      }
    }
  }
  async function frame() {
    await flush()
    for (const fn of frames.splice(0)) fn()
    await flush()
  }
  async function jump(page, fraction = .1) {
    const sheet = root.children[page - 1]
    root.scrollTop = sheet.offsetTop + sheet.offsetHeight * fraction
    preview.schedule()
    await frame()
    return sheet
  }
  return {window, preview, root, jobs, errors, pdf, frame, jump}
}

test('a voice page request paints the destination first and checks for cancellation after parsing', async () => {
  const {preview, root, pdf, jobs, frame} = viewer()
  await preview.show(pdf('target'), () => 37)
  await frame()
  assert.equal(jobs[0].n, 37)
  const before = root.scrollTop
  let requested = 80
  const job = preview.show(pdf('cancelled'), () => requested)
  requested = false
  await job
  assert.equal(root.scrollTop, before)
  await preview.show(pdf('out-of-range'), () => 999)
  assert.equal(root.scrollTop, before)
})

test('warm PDF.js once when the pane opens and reuse it for the first document', async () => {
  const {preview, root, pdf, jobs} = viewer(0)
  preview.resize.notify()
  assert.ok(!preview.worker)
  root.clientWidth = 640
  preview.resize.notify()
  const worker = preview.worker
  assert.ok(worker)
  preview.resize.notify()
  assert.equal(jobs.length, 0)
  const doc = pdf('first')
  await preview.show(doc)
  assert.equal(doc.worker, worker)
})

test('a jump preempts slow pages and starts with visible content, then the direction of travel', async () => {
  const {preview, jobs, pdf, frame, jump, root, errors} = viewer()
  assert.equal(await preview.show(pdf('long', 1000)), 1000)
  await frame()
  assert.deepEqual(jobs.map(job => job.n), [1, 2])
  const sheet = await jump(905)
  assert.deepEqual(jobs.map(job => job.n), [1, 2, 905, 906])
  assert.ok(jobs[0].cancelled && jobs[1].cancelled)
  assert.equal(jobs[0].canvas.width, 0)
  jobs[0].finish()
  jobs[1].fail(Error('superseded'))
  jobs[2].finish()
  jobs[3].finish()
  await frame()
  assert.deepEqual(errors, [])
  assert.equal(root.children[0].children.length, 0)
  assert.equal(sheet.children[0].dataset.state, 'ready')
  assert.equal(sheet.children[1].className, 'textLayer')
  assert.equal(sheet.nextElementSibling.children.length, 1)
  await jump(42)
  assert.deepEqual(jobs.slice(-2).map(job => job.n), [42, 41])
  assert.equal(sheet.children.length, 0)
  assert.equal(jobs[2].canvas.height, 0)
})

test('recompile and rapid zoom retain only the visible old bitmap until a matching replacement is ready', async () => {
  const {preview, jobs, pdf, frame, root} = viewer()
  const original = pdf('initial')
  await preview.show(original)
  await frame()
  const sheet = root.children[0], old = jobs[0].canvas
  jobs[0].finish()
  jobs[1].finish()
  await frame()
  assert.equal(sheet.children.length, 2)
  await preview.show(pdf('revision', 4))
  await frame()
  assert.equal(original.destroyed, true)
  assert.equal(root.children.length, 4)
  assert.equal(root.children[0], sheet)
  assert.deepEqual(sheet.children, [old])
  assert.equal(old.dataset.state, 'fallback')
  assert.equal(old['aria-hidden'], 'true')
  assert.notEqual(old.dataset.documentId, root.dataset.documentId)
  assert.equal(jobs[1].canvas.width, 0)
  const obsolete = jobs.at(-1)
  preview.setZoom(1.2)
  await frame()
  preview.setZoom(1.4)
  await frame()
  obsolete.finish()
  await frame()
  assert.equal(root.scrollTop, 0)
  assert.equal(obsolete.cancelled, true)
  assert.deepEqual(sheet.children, [old])
  assert.ok(old.width > 0)
  const newest = jobs.at(-1)
  newest.finish()
  await frame()
  assert.equal(old.width, 0)
  assert.equal(sheet.children[0], newest.canvas)
  assert.equal(newest.canvas.dataset.state, 'ready')
  assert.equal(newest.canvas.dataset.renderId, root.dataset.renderId)
  assert.equal(newest.canvas.dataset.documentId, root.dataset.documentId)
  assert.equal(sheet.children[1].className, 'textLayer')
  preview.clear()
  assert.equal(newest.canvas.width, 0)
  assert.equal(preview.etag, null)
  assert.equal(root.children.length, 0)
})

test('mixed page sizes preserve a relative position across zoom and a shorter revision', async () => {
  const {preview, pdf, jump, frame} = viewer()
  await preview.show(pdf('mixed', 60, {40:450, 39:420}))
  await jump(40, .25)
  preview.setZoom(1.8)
  await frame()
  assert.equal(preview.anchor().index, 39)
  assert.equal(preview.anchor().offset, .25)
  await preview.show(pdf('shorter', 25))
  assert.equal(preview.anchor().index, 24)
  assert.equal(preview.anchor().offset, .25)
})

test('verified undo and redo swap one complete bitmap, but re-read text from each new document', async () => {
  const {preview, jobs, pdf, frame, root, errors} = viewer()
  const node = () => root.children[0]
  const painted = []
  for (const tag of ['a','b']) {
    await preview.show(pdf(tag, 31))
    await frame()
    const job = jobs.find(j => j.etag === tag && j.n === 1)
    job.finish()
    await frame()
    painted.push(job.canvas)
  }
  assert.equal(preview.cachedPage.canvas, painted[0])
  for (const i of [0,1,0,1]) {
    const before = node().children[1]
    const doc = pdf(i ? 'b' : 'a', 31)
    doc.info = {replay:'revision'}
    await preview.show(doc)
    await frame()
    const [canvas, layer] = node().children
    assert.equal(canvas, painted[i])
    assert.equal(canvas.dataset.documentId, root.dataset.documentId)
    assert.equal(canvas.dataset.renderId, root.dataset.renderId)
    assert.equal(canvas.dataset.state, 'ready')
    assert.equal(canvas['aria-hidden'], undefined)
    assert.notEqual(layer, before)
    assert.equal(doc.lastTextPage, 1)
    assert.equal(preview.cachedPage.canvas, painted[1-i])
    assert.equal(jobs.filter(j => j.n === 1).length, 2)
    assert.ok(jobs.reduce((sum,j) => sum + j.canvas.width * j.canvas.height, 0) <= 12_000_000)
  }
  assert.deepEqual(errors, [])
  preview.clear()
  assert.ok(painted.every(c => c.width === 0))
})

test('a missing replay flag, wrong tag, scale, aspect ratio or resolution forces a real paint', async () => {
  for (const mismatch of ['flag','tag','scale','ratio','resolution','density']) {
    const {preview, jobs, pdf, frame, root} = viewer()
    for (const tag of ['a','b']) {
      await preview.show(pdf(tag, 1))
      await frame()
      jobs.at(-1).finish()
      await frame()
    }
    const doc = pdf(mismatch === 'tag' ? 'other' : 'a', 1, mismatch === 'ratio' ? {1:500} : {})
    if (mismatch !== 'flag') doc.info = {replay:'revision'}
    if (mismatch === 'scale') preview.setZoom(1.25)
    if (mismatch === 'resolution') jobs[0].canvas.width--
    if (mismatch === 'density') root.clientHeight = 2500
    await preview.show(doc)
    await frame()
    assert.equal(jobs.length, 3, mismatch)
    jobs[2].finish()
    await frame()
    assert.equal(root.children[0].children[0], jobs[2].canvas)
    assert.equal(jobs[0].canvas.width, 0)
  }
})

test('a different visible page and a cancelled recompile cannot promote an unrelated bitmap', async () => {
  const {preview, jobs, pdf, frame, jump, root} = viewer()
  await preview.show(pdf('a', 31))
  await frame()
  jobs[0].finish()
  await frame()
  await preview.show(pdf('b', 31))
  await frame()
  jobs.find(j => j.etag === 'b').finish()
  await frame()
  const sheet = await jump(27)
  jobs.find(j => j.etag === 'b' && j.n === 27).finish()
  await frame()
  const undo = pdf('a', 31)
  undo.info = {replay:'revision'}
  await preview.show(undo)
  await frame()
  const slow = jobs.find(j => j.etag === 'a' && j.n === 27)
  assert.ok(slow)
  assert.notEqual(sheet.children[0], jobs[0].canvas)
  await preview.show(pdf('c', 31))
  await frame()
  slow.finish()
  jobs.find(j => j.etag === 'c' && j.n === 27).finish()
  await frame()
  assert.equal(slow.canvas.width, 0)
  assert.equal(sheet.children[0].dataset.documentId, root.dataset.documentId)
  assert.equal(preview.cachedPage, null)
})

test('large high-DPI pages stay within the bitmap budget and release on collapse', async () => {
  const {preview, jobs, pdf, frame, jump, root} = viewer(4200)
  await preview.show(pdf('wide'))
  await jump(50)
  for (let i = 0; i < 5; i++) {
    for (const job of jobs) job.finish()
    await frame()
  }
  const sizes = jobs.map(({canvas}) => canvas.width * canvas.height)
  assert.ok(sizes.every(size => size <= 4_000_000))
  assert.ok(sizes.reduce((sum, size) => sum + size, 0) <= 12_000_000)
  assert.ok(sizes.some(size => size > 3_900_000))
  root.clientWidth = 0
  preview.layout()
  assert.ok(jobs.every(job => job.canvas.width === 0))
  assert.equal(preview.numPages, 100)
})

test('cancelled parsing cannot overwrite the displayed PDF or ETag', async () => {
  const {preview, pdf, root} = viewer()
  await preview.show(pdf('current'))
  const old = root.dataset.renderId
  const next = preview.show(pdf('cancelled'))
  preview.cancelPending()
  assert.equal(await next, 0)
  assert.equal(preview.etag, 'current')
  assert.equal(root.dataset.renderId, old)
})

test('superseded byte reads, PDF.js loads and page lookups release the build without waiting for stale work', async () => {
  for (const stage of ['bytes','parser','page']) {
    const {preview, pdf, root, errors} = viewer()
    await preview.show(pdf('original'))
    const pending = pdf('pending')
    let reject, calls = 0, destroyed = 0
    const stalled = () => new Promise((_,fail) => { calls++; reject = fail })
    if (stage === 'bytes') pending.arrayBuffer = stalled
    if (stage === 'page') pending.getPage = stalled
    const open = preview.openPDF.bind(preview)
    preview.openPDF = data => data !== pending ? open(data) : {
      promise:stage === 'parser' ? stalled() : Promise.resolve(data),
      destroy:async () => { destroyed++ }
    }
    const loading = preview.show(pending)
    await flush()
    assert.equal(calls, 1)
    if (stage === 'parser') preview.cancelPending()
    else await preview.show(pdf('newer'))
    assert.equal(await Promise.race([loading,flush().then(() => 'still blocked')]), 0)
    assert.equal(destroyed, stage === 'bytes' ? 0 : 1)
    const id = root.dataset.documentId
    reject(Error('stale'))
    await flush()
    assert.deepEqual(errors, [])
    assert.equal(root.dataset.documentId,id)
    assert.equal(preview.etag, stage === 'parser' ? 'original' : 'newer')
  }
})

test('byte-identical builds preserve the ready canvas and text, still clear proofs and honor navigation', async () => {
  const app = viewer()
  const {preview, pdf, root, jobs, frame} = app
  const hash = '"'+ 'a'.repeat(64) +'"'
  const doc = pdf(hash, 7)
  await preview.show(doc)
  await frame()
  jobs[0].finish()
  await frame()
  const sheet = root.children[0], [canvas,layer] = sheet.children
  const proof = preview.showProof(pdf('proof',1),1)
  await frame()
  jobs.find(job => job.etag === 'proof').finish()
  assert.equal(await proof, true)
  let cleared = 0
  preview.instant = {clear() { cleared++ }}
  const same = {etag:hash,arrayBuffer(){ assert.fail('identical bytes read twice') }}
  assert.equal(await preview.show(same),7)
  assert.equal(cleared,1)
  assert.equal(preview.doc,doc)
  assert.ok(!doc.destroyed && !preview.proof)
  assert.equal(sheet.children[0],canvas)
  assert.equal(sheet.children[1],layer)
  assert.equal(jobs.filter(job => job.etag === hash && job.n === 1).length,1)
  await preview.show(same,() => 6)
  assert.equal(preview.proofPage(),6)
  for (const tag of [undefined, 'W/'+hash, '"short"']) {
    const a = pdf(tag), b = pdf(tag)
    await preview.show(a)
    await preview.show(b)
    assert.equal(preview.doc,b)
    assert.ok(a.destroyed)
  }
})

test('a visible paint failure releases both buffers and does not keep retrying each frame', async () => {
  const {preview, jobs, pdf, frame, root, errors} = viewer()
  await preview.show(pdf('original', 1))
  await frame()
  jobs[0].finish()
  await frame()
  await preview.show(pdf('broken', 1))
  await frame()
  const error = Error('render failed')
  jobs[1].fail(error)
  await frame()
  preview.schedule()
  await frame()
  assert.deepEqual(errors, [error])
  assert.equal(jobs.length, 2)
  assert.ok(jobs.every(job => job.canvas.width === 0))
  assert.equal(root.children[0].dataset.state, 'error')
  assert.equal(root.children[0].children.length, 0)
})

test('restore the last on-screen page only for the exact same PDF, with bounded memory', async () => {
  const {preview, root, jobs, pdf, frame, jump} = viewer()
  await preview.show(pdf('large'))
  const node = await jump(42)
  jobs.find(j => j.n === 42).finish()
  await frame()
  const y = root.scrollTop
  preview.clear()
  assert.equal(preview.recent.size, 1)
  await preview.show(pdf('different'))
  assert.equal(root.scrollTop, 0)
  assert.equal(preview.fallback.size, 0)
  preview.clear()
  await preview.show(pdf('large'))
  await frame()
  assert.equal(root.scrollTop, y)
  const restored = root.children[41].children[0]
  assert.equal(restored.dataset.state, 'restored')
  assert.ok(restored.width * restored.height <= 1_000_000)
  jobs.filter(j => j.n === 42).at(-1).finish()
  await frame()
  assert.equal(restored.width, 0)
  assert.equal(root.children[41].children[0].dataset.state, 'ready')
  for (let i=0;i<5;i++) {
    preview.clear()
    await preview.show(pdf('revision-' + i))
    await frame()
    jobs.filter(j => j.n === 1).at(-1).finish()
    await frame()
  }
  assert.equal(preview.recent.size, 3)
})

async function proofViewer(page = 1, width) {
  const app = viewer(width)
  const {preview, pdf, jobs, jump, frame} = app
  assert.equal(preview.proofPage(), 0)
  await preview.show(pdf('original', 4))
  await frame()
  const sheet = await jump(page)
  jobs.findLast(job => job.n === page).finish()
  await frame()
  assert.equal(preview.proofPage(), page)
  async function display() {
    const draft = pdf('draft', page)
    const result = preview.showProof(draft, page)
    await frame()
    const job = jobs.findLast(job => job.etag === 'draft')
    assert.equal(job.n, page)
    job.finish()
    assert.equal(await result, true)
    assert.equal(draft.destroyed, true)
    assert.equal(sheet.dataset.state, 'proof')
    assert.equal(sheet.children[1].textContent, '快览 · 全文编译中')
    return job.canvas
  }
  return {...app, sheet, display}
}

test('a proof displays only the central page, drops stale text, and restores the original synchronously', async () => {
  const {preview, root, sheet, display, pdf} = await proofViewer(3, 2400)
  const original = sheet.children
  const {renderId, documentId} = root.dataset
  assert.equal(await preview.showProof(pdf('wrong', 3), 2), false)
  assert.equal(await preview.showProof(pdf('short', 2), 3), false)
  const proof = await display()
  assert.ok(proof.width * proof.height <= 2_000_000)
  assert.equal(sheet.children[0], proof)
  assert.equal(proof.dataset.state, 'proof')
  assert.equal(root.children.filter(n => n.dataset.state === 'proof').length, 1)
  assert.equal(sheet.children.some(n => n.className === 'textLayer'), false)
  assert.equal(preview.etag, 'original')
  assert.equal(preview.numPages, 4)
  assert.deepEqual(root.dataset, {renderId, documentId})
  preview.clearProof()
  assert.equal(proof.width, 0)
  assert.deepEqual(sheet.children, original)
  assert.equal(sheet.children[1].className, 'textLayer')
})

test('both PDFs use the optional decoder and the proof survives until the full replacement is painted', async () => {
  const {window, preview, pdf, frame, sheet, jobs, display} = await proofViewer(2)
  const original = sheet.children[0], worker = preview.worker, decoded = []
  window.preparePreviewData = async blob => {
    decoded.push(blob.etag)
    return blob.arrayBuffer()
  }
  const proof = await display()
  await preview.show(pdf('complete'))
  await frame()
  assert.equal(sheet.children[0], proof)
  assert.equal(preview.worker, worker)
  assert.deepEqual(decoded, ['draft', 'complete'])
  const full = jobs.find(job => job.etag === 'complete' && job.n === 2)
  full.finish()
  await frame()
  assert.equal(sheet.children[0], full.canvas)
  assert.equal(sheet.dataset.state, 'ready')
  assert.equal(sheet.children[1].className, 'textLayer')
  assert.equal(proof.width, 0)
  assert.equal(original.width, 0)
})

test('in-flight proof cancellation releases the worker document and a late paint cannot attach', async () => {
  const {preview, sheet, jobs, frame, pdf, errors} = await proofViewer()
  const draft = pdf('obsolete', 1)
  const pending = preview.showProof(draft, 1)
  await frame()
  const job = jobs.find(j => j.etag === 'obsolete')
  preview.cancelPending()
  assert.equal(job.cancelled, true)
  assert.equal(job.canvas.width, 0)
  assert.equal(draft.destroyed, true)
  assert.equal(await pending, false)
  job.fail(Error('cancelled'))
  await frame()
  assert.equal(sheet.dataset.state, 'ready')
  assert.deepEqual(errors, [])
})

test('navigation, zoom, collapse and project changes clear proofs without caching temporary pages', async () => {
  for (const action of ['scroll', 'zoom', 'ui', 'collapse', 'close']) {
    const {preview, display, sheet, root, jump} = await proofViewer()
    const proof = await display()
    if (action === 'scroll') await jump(2)
    if (action === 'zoom') preview.setZoom(1.5)
    if (action === 'ui') preview.setUiScale(1.2)
    if (action === 'collapse') {
      root.clientHeight = 0
      preview.layout()
      assert.equal(preview.proofPage(), 0)
    }
    if (action === 'close') preview.clear()
    assert.equal(proof.height, 0, action)
    assert.notEqual(sheet.dataset.state, 'proof', action)
    assert.equal(preview.recent.size, 0, action)
  }
})

test('partial PDF errors are nonfatal and a full PDF load failure restores selectable text', async () => {
  const {window, preview, sheet, display, jobs, frame, pdf, errors} = await proofViewer()
  const pending = preview.showProof(pdf('bad', 1), 1)
  await frame()
  const bad = jobs.find(job => job.etag === 'bad')
  bad.fail(Error('bad proof'))
  assert.equal(await pending, false)
  assert.equal(bad.canvas.width, 0)
  assert.deepEqual(errors, [])
  const proof = await display()
  window.preparePreviewData = async () => { throw Error('failed to read PDF') }
  await assert.rejects(preview.show(pdf('new')), /failed to read PDF/)
  assert.equal(proof.width, 0)
  assert.equal(preview.etag, 'original')
  assert.equal(sheet.children[1].className, 'textLayer')
})

test('a complete result supersedes a delayed proof decoder before any partial page starts rendering', async () => {
  const {window, preview, jobs, sheet, frame, pdf} = await proofViewer()
  let release
  window.preparePreviewData = blob => blob.etag === 'slow'
    ? new Promise(resolve => { release = () => resolve(blob) })
    : blob.arrayBuffer()
  const pending = preview.showProof(pdf('slow', 1), 1)
  await preview.show(pdf('final', 1))
  assert.equal(await pending, false)
  release()
  await frame()
  assert.equal(jobs.some(job => job.etag === 'slow'), false)
  jobs.find(job => job.etag === 'final').finish()
  await frame()
  assert.equal(preview.etag, 'final')
  assert.equal(sheet.dataset.state, 'ready')
  assert.equal(sheet.children[1].className, 'textLayer')
})

async function firstPageProof({preview, pdf, frame, jobs, root}) {
  const pending = preview.showProof(pdf('first', 1), 1)
  await frame()
  assert.equal(root.children.length, 0)
  jobs.at(-1).finish()
  assert.equal(await pending, true)
  await frame()
  assert.equal(root.children.length, 1)
  const [sheet] = root.children
  assert.equal(sheet.dataset.pageNumber, '1')
  assert.equal(sheet.children[0].dataset.state, 'proof')
  assert.equal(sheet.children[1].textContent, '快览 · 全文编译中')
  assert.equal(sheet.children.length, 2)
  assert.equal(preview.proofPage(), 0)
  assert.equal(preview.numPages, 0)
  assert.ok(!preview.etag)
  assert.equal(preview.active.size, 0)
  return sheet
}

test('the first proof is reused in-place until the large PDF has painted its first page', async () => {
  const app = viewer()
  const {preview, root, jobs, pdf, frame} = app
  const sheet = await firstPageProof(app)
  const proof = sheet.children[0]
  root.scrollTop = 90
  await preview.show(pdf('large', 500))
  await frame()
  assert.equal(root.children.length, 500)
  assert.equal(root.children[0], sheet)
  assert.equal(sheet.children[0], proof)
  assert.equal(root.scrollTop, 90)
  const first = jobs.find(job => job.etag === 'large' && job.n === 1)
  first.finish()
  await frame()
  assert.equal(sheet.children[0], first.canvas)
  assert.equal(sheet.children[1].className, 'textLayer')
  assert.equal(proof.width, 0)
  assert.equal(preview.proofPage(), 1)
})

test('cancelling the only proof restores an empty viewer, with no recent document', async () => {
  const app = viewer()
  const {preview, root, pdf, frame} = app
  assert.equal(await preview.showProof(pdf('second'), 2), false)
  for (const action of ['clearProof', 'clear', 'collapse']) {
    const sheet = await firstPageProof(app)
    const proof = sheet.children[0]
    if (action === 'collapse') {
      root.clientWidth = 0
      preview.schedule()
      await frame()
    } else preview[action]()
    assert.equal(root.children.length, 0)
    assert.equal(proof.width, 0)
    assert.equal(preview.recent.size, 0)
  }
  assert.equal(await preview.showProof(pdf('hidden'), 1), false)
})

test('new TeX pages get a painted frame before work on text layers and nonvisible sheets', async () => {
  const {preview, jobs, root, pdf, frame} = viewer()
  const doc = pdf('reflow', 93)
  doc.info = {sync:'new-map', incremental:1}
  root.clientHeight = 1000
  await preview.show(doc)
  await frame()
  assert.deepEqual(jobs.map(job=>job.n), [1,2])
  jobs[0].finish()
  await frame()
  assert.equal(root.children[0].dataset.state, 'ready')
  assert.equal(root.children[0].children.length, 1)
  assert.equal(jobs.length, 2)
  jobs[1].finish()
  await frame()
  assert.equal(root.children[1].dataset.state, 'ready')
  assert.equal(root.children[1].children.length, 1)
  assert.equal(jobs.length, 2)
  await frame()
  assert.equal(root.children[0].children[1].className, 'textLayer')
  assert.equal(root.children[1].children[1].className, 'textLayer')
  assert.ok(jobs.some(j=>j.n===3))
})

test('a slow adjacent page cannot starve selection or revive stale layers after switching', async () => {
  const {preview, jobs, root, pdf, frame} = viewer()
  const doc = pdf('first', 93)
  doc.info = {sync:'sync'}
  root.clientHeight = 1000
  await preview.show(doc)
  await frame()
  jobs[0].finish()
  for (let i=0;i<4;i++) await frame()
  assert.equal(root.children[0].children[1].className, 'textLayer')
  assert.equal(root.children[1].dataset.state,'loading')
  await preview.show(pdf('other', 93))
  jobs[1].finish()
  await frame()
  assert.equal(root.children[1].dataset.state,'loading')
  assert.equal(root.children[0].children[0].dataset.state,'fallback')
  assert.equal(root.children[0].children.length,1)
})

test('a fresh visible PDF task can continue between frames, yields, and honors cancellation', () => {
  let now = 0, calls = 0
  const timers = []
  const ctx = {window:{}, pdfjsLib:{version:'3.11.174'}, Map, Set,
    performance:{now:()=>now}, setTimeout:fn=>timers.push(fn)}
  vm.runInNewContext(script, ctx)
  const task = {}, render = {task, _useRequestAnimationFrame:true}
  const neighbor = {task:{}, _useRequestAnimationFrame:true}
  const page = {_intentStates:new Map([['view', {renderTasks:new Set([neighbor, render])}]])}
  ctx.prioritizeVisiblePaint(page, task)
  assert.equal(render._useRequestAnimationFrame, false)
  assert.equal(neighbor._useRequestAnimationFrame, true)
  task.onContinue(()=>calls++)
  assert.equal(calls,1)
  now = 9
  task.onContinue(()=>calls++)
  assert.equal(calls,1)
  timers.shift()()
  assert.equal(calls,2)
  now = 20
  task.onContinue(()=>calls++)
  render.cancelled = true
  timers.shift()()
  assert.equal(calls,2)
  ctx.pdfjsLib.version = 'other'
  ctx.prioritizeVisiblePaint(page, neighbor.task)
  assert.equal(neighbor._useRequestAnimationFrame, true)
  assert.equal(neighbor.task.onContinue,undefined)
})
