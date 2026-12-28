// Deterministic page paints, without a browser, PDF files or a real worker.
const test = require('node:test')
const assert = require('node:assert/strict')
const {readFileSync} = require('node:fs')
const {join} = require('node:path')
const vm = require('node:vm')
const script = readFileSync(join(__dirname, '..', 'preview.js'), 'utf8')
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
    window, devicePixelRatio:2, ResizeObserver:class { observe(){} },
    document:{createElement:tag => new Element(tag), createDocumentFragment:() => new Element('fragment')},
    getComputedStyle:() => ({paddingLeft:'20px', paddingRight:'20px'}),
    requestAnimationFrame:fn => frames.push(fn),
    pdfjsLib:{
      PDFWorker:class {},
      getDocument:({data}) => ({promise:Promise.resolve(data), destroy:() => data.destroy()}),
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
          streamTextContent(){}, cleanup(){},
          render({canvasContext}) {
            const job = {n, canvas:canvasContext.canvas, cancel(){ this.cancelled = true }}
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
  return {preview, root, jobs, errors, pdf, frame, jump}
}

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
