// PDF.js pages are cheap placeholders. Only nearby pages own raster buffers,
// and only pages that have entered the viewport need a selectable text layer.
const PDF_PAGE_PIXELS = 4_000_000
const PDF_BUFFER_PIXELS = 12_000_000
const PDF_PARALLEL_PAINTS = 2
const PDF_PROOF_PIXELS = 2_000_000

function previewBytes(blob, current) {
  return window.preparePreviewData ? window.preparePreviewData(blob, current) : blob.arrayBuffer()
}

function freePDFCanvas(canvas) {
  if (canvas) canvas.width = canvas.height = 0
}

// PDF.js 3.11 schedules another animation frame every time a font or
// operator chunk arrives. The newly visible sheet already has a frame
// scheduled for its swap. Use short continuations until the next yield.
// Keep normal display intent, annotation rules, canvas scale and cancellation.
// Only the pinned renderer exposes this flag. Other versions keep PDF.js
// scheduling, as do prefetch, resizing and temporary proof paints.
function prioritizeVisiblePaint(page, task) {
  if (pdfjsLib.version !== '3.11.174' || !(page._intentStates instanceof Map) || task.onContinue) return
  for (const state of page._intentStates.values()) {
    if (!(state?.renderTasks instanceof Set)) continue
    for (const render of state.renderTasks) {
      if (render.task !== task || render._useRequestAnimationFrame !== true ||
          Object.isFrozen(render) || Object.isFrozen(task)) continue
      let start
      render._useRequestAnimationFrame = false
      task.onContinue = resume => {
        const now = performance.now()
        start ??= now
        if (now - start < 8) resume()
        else setTimeout(() => {
          start = performance.now()
          if (!render.cancelled) resume()
        }, 0)
      }
      return
    }
  }
}

function pdfSheet(number) {
  const node = document.createElement('div')
  node.className = 'pdf-sheet'
  node.dataset.pageNumber = String(number)
  return node
}

window.Preview = class Preview {
  constructor(container, onError = console.error) {
    this.root = container
    this.onError = onError
    container.classList.add('pdf-preview')
    this.generation = 0
    this.renderId = 0
    this.zoom = 1
    this.uiScale = 1
    this.active = new Map()
    this.recent = new Map()
    this.fallback = new Map()
    this.direction = 1
    this.lastTop = 0
    this.schedule = () => {
      if (!this.frame) this.frame = requestAnimationFrame(() => {
        this.frame = 0
        if (this.doc || this.proof) this.layout()
      })
    }
    container.addEventListener('scroll', () => {
      if (this.proof && this.proofTarget() !== this.proof.number) this.clearProof()
      this.schedule()
    }, {passive:true})
    this.resize = new ResizeObserver(() => {
      // Start PDF.js while TeX is still running. A hidden editor or collapsed
      // pane shouldn't pay for a worker until its preview becomes visible.
      if (!this.worker && container.clientWidth && container.clientHeight) {
        try {
          const worker = this.worker = new pdfjsLib.PDFWorker()
          worker.promise.catch(() => {
            if (this.worker === worker) this.worker = null
            worker.destroy()
          })
        } catch { /* Let openPDF retry and report errors on a real document. */ }
      }
      this.schedule()
    })
    this.resize.observe(container)
  }

  get numPages() { return this.doc?.numPages || 0 }

  openPDF(data, editable = false) {
    this.worker ||= new pdfjsLib.PDFWorker()
    return pdfjsLib.getDocument({
      data, worker:this.worker, isEvalSupported:false, fontExtraProperties:editable,
      canvasMaxAreaInBytes:32 * 1024 * 1024
    })
  }

  proofPage() {
    const root = this.root
    if (!this.doc || !root.clientWidth || !root.clientHeight) return 0
    return Number(this.firstAt(root.scrollTop + root.clientHeight / 2)?.dataset.pageNumber) || 0
  }

  // An empty viewer can accept a first-page proof without advertising a PDF.
  proofTarget() {
    return !this.doc && this.root.clientWidth && this.root.clientHeight ? 1 : this.proofPage()
  }

  async showProof(blob, number) {
    this.clearProof()
    if (!number || number !== this.proofTarget() || (!this.doc && this.root.children.length)) return false
    const proof = this.proof = {number, node:this.root.children[number - 1]}
    const cancelled = new Promise(resolve => { proof.abort = () => resolve(false) })
    return Promise.race([this.paintProof(blob, proof), cancelled])
  }

  // A proof is a temporary bitmap, never a replacement for the full PDF.
  // Keep it separate from the page cache, text, download and document tag.
  async paintProof(blob, proof) {
    const current = () => this.proof === proof && this.proofTarget() === proof.number
    try {
      const data = await previewBytes(blob, () => this.proof === proof)
      if (!current()) return false
      const loading = proof.loading = this.openPDF(data)
      const doc = await loading.promise
      if (!current() || proof.number > doc.numPages) return false
      const page = await doc.getPage(proof.number)
      if (!current()) return false
      this.layout()
      if (!current()) return false
      const view = page.getViewport({scale:this.width / page.getViewport({scale:1}).width})
      const density = Math.min(this.density(view.height), Math.sqrt(PDF_PROOF_PIXELS / (view.width * view.height)))
      this.paint(proof, page, view, density)
      await proof.paint.promise
      if (!current()) return false
      proof.paint = null
      proof.canvas.dataset.state = 'proof'
      proof.canvas.setAttribute('aria-hidden', 'true')
      proof.label = document.createElement('span')
      proof.label.className = 'proof-label'
      proof.label.textContent = blob.info?.replay === 'earlier' ? '上次排版 · 重新编译中' :
        blob.info?.replay === 'title' ? '简化首页快览 · 全文编译中' : '快览 · 全文编译中'
      if (!proof.node) {
        proof.node = pdfSheet(1)
        this.root.style.setProperty('--paper-ratio', view.width / view.height)
        this.root.appendChild(proof.node)
      }
      this.instant?.clear()
      proof.shown = true
      this.syncSheet(proof.node)
      this.schedule()
      return true
    } catch {
      // A partial PDF may be unavailable. The full build is authoritative.
      return false
    } finally {
      if (proof.loading) {
        proof.loading.destroy().catch(() => {})
        proof.loading = null
      }
      if (!proof.shown && this.proof === proof) this.clearProof()
    }
  }

  clearProof() {
    const proof = this.proof
    if (!proof) return
    this.proof = null
    window.preparePreviewData?.cancelObsolete?.()
    proof.abort()
    proof.paint?.cancel()
    proof.loading?.destroy().catch(() => {})
    proof.loading = null
    if (proof.shown && this.doc) this.syncSheet(proof.node)
    else if (proof.shown) {
      this.root.replaceChildren()
      this.root.scrollTo(0, 0)
    }
    freePDFCanvas(proof.canvas)
    this.schedule()
  }

  async show(blob, targetPage) {
    const generation = ++this.generation
    this.cancelLoad()
    if (this.proof && !this.proof.shown) this.clearProof()
    // A fresh TeX run can still produce byte-identical output. Reuse only
    // the server's full content hash, never a weak tag or a failed preview.
    if (this.doc && this.etag === blob.etag && /^"[0-9a-f]{64}"$/.test(blob.etag) &&
        ![...this.active.values()].some(slot => slot.error)) {
      this.instant?.clear()
      this.clearProof()
      const page = targetPage?.()
      if (Number.isSafeInteger(page) && page >= 1 && page <= this.numPages)
        this.layout({index:page-1, offset:0, gap:0, left:0})
      return this.numPages
    }
    // Interrupt every asynchronous stage. PDF.js can leave its loading
    // promise pending after destroy(), so don't make the next build wait.
    const cancelled = new Promise(resolve => { this.abortLoad = resolve })
    const wait = task => Promise.race([task,cancelled])
    let doc, first, loading
    try {
      const data = await wait(previewBytes(blob, () => generation === this.generation))
      if (generation !== this.generation) return 0
      loading = this.openPDF(data, true)
      doc = await wait(loading.promise)
      if (generation !== this.generation) return 0
      const page = await wait(doc.getPage(1))
      if (generation !== this.generation) return 0
      first = page.getViewport({scale:1})
    } finally {
      if (generation === this.generation) {
        this.abortLoad = null
        if (!first) this.clearProof()
      }
      if (!first) loading?.destroy().catch(() => {})
    }
    if (generation !== this.generation) return 0

    const saved = !this.doc && this.recent.get(blob.etag)
    // Resolve only after parsing. The user may have interrupted or navigated.
    const page = targetPage?.()
    const anchor = Number.isSafeInteger(page) && page >= 1 && page <= doc.numPages
      ? {index:page-1, offset:0, gap:0, left:0} : saved?.anchor || this.anchor()
    if (this.proof?.shown) this.proof.replacing = true
    else this.clearProof()
    this.invalidate(true, blob)
    this.doc?.destroy().catch(this.onError)
    this.doc = doc
    this.etag = blob.etag
    const root = this.root
    root.dataset.documentId = String(generation)
    root.style.setProperty('--paper-ratio', first.width / first.height)
    // Keep existing sheet boxes (including their measured aspect ratios) in
    // place so a rebuild doesn't recreate thousands of nodes or reset scroll.
    while (root.children.length > doc.numPages) {
      this.evict(root.lastElementChild)
      root.lastElementChild.remove()
    }
    if (root.children.length < doc.numPages) {
      const pages = document.createDocumentFragment()
      for (let n = root.children.length + 1; n <= doc.numPages; n++) pages.appendChild(pdfSheet(n))
      root.appendChild(pages)
    }
    if (saved) {
      // Only restore a bitmap when the server confirms identical PDF bytes.
      this.recent.delete(blob.etag)
      const node = root.children[saved.page]
      if (node && root.clientWidth && node !== this.proof?.node) {
        node.style.aspectRatio = saved.ratio
        node.replaceChildren(saved.canvas)
        this.fallback.set(node, saved.canvas)
      } else freePDFCanvas(saved.canvas)
    }
    this.layout(anchor, true)
    return doc.numPages
  }

  setUiScale(factor) {
    if (this.uiScale !== factor) this.clearProof()
    this.uiScale = factor
    this.schedule()
  }

  setZoom(factor) {
    if (this.zoom !== factor) this.clearProof()
    this.zoom = factor
    this.schedule()
  }

  cancelPending() {
    this.clearProof()
    this.generation++
    this.cancelLoad()
  }

  cancelLoad() {
    if (!this.abortLoad) return
    this.abortLoad()
    this.abortLoad = null
    window.preparePreviewData?.cancelObsolete?.()
  }

  remember() {
    if (!this.etag || !this.doc || !this.root.clientWidth || this.proof?.shown) return
    const middle = this.root.scrollTop + this.root.clientHeight / 2
    const sheet = this.firstAt(middle)
    const slot = this.active.get(sheet)
    if (!slot?.ready) return
    const source = slot.canvas
    const scale = Math.min(1, Math.sqrt(1_000_000 / (source.width * source.height)))
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.floor(source.width * scale))
    canvas.height = Math.max(1, Math.floor(source.height * scale))
    const ctx = canvas.getContext('2d', {alpha:false})
    if (!ctx?.drawImage) return
    try { ctx.drawImage(source, 0, 0, canvas.width, canvas.height) } catch { return }
    canvas.dataset.state = 'restored'
    canvas.setAttribute('aria-hidden','true')
    this.recent.set(this.etag, {anchor:this.anchor(), page:Number(sheet.dataset.pageNumber)-1,
      ratio:sheet.offsetWidth / sheet.offsetHeight, canvas})
    if (this.recent.size > 3) {
      const key = this.recent.keys().next().value
      freePDFCanvas(this.recent.get(key).canvas)
      this.recent.delete(key)
    }
  }

  clear() {
    this.sync = null
    this.instant?.clear()
    this.remember()
    this.cancelPending()
    this.etag = null
    this.invalidate(false)
    this.doc?.destroy().catch(this.onError)
    this.doc = null
    this.direction = 1
    this.lastTop = 0
    delete this.root.dataset.documentId
    this.root.replaceChildren()
    this.root.scrollTo(0, 0)
  }

  // During a resize or recompile, retain only the visible bitmaps. Never keep
  // stale text, PDF page objects or detached work in the replacement queue.
  invalidate(retain = true, replacement) {
    this.instant?.clear()
    this.dragAnchor = null
    this.fastScroll = false
    if (replacement) {
      for (const canvas of this.fallback.values()) {
        if (canvas.dataset.state === 'resizing') canvas.dataset.state = 'fallback'
      }
    }
    // A fresh TeX document gets the next frame for the visible pixels.
    // Retain the ordinary scroll/resize/verified-undo path.
    this.canvasFirst = replacement?.info?.sync && !replacement.info.replay ? 3 : 0
    this.root.dataset.renderId = String(++this.renderId)
    // Keep a single detached page only for a server-verified undo/redo.
    // Never carry this cache through a project switch, resize or collapse.
    this.outgoing = null
    if (this.cachedPage && (replacement?.info?.replay !== 'revision' ||
        replacement.etag !== this.cachedPage.etag)) {
      freePDFCanvas(this.cachedPage.canvas)
      this.cachedPage = null
    }
    const top = this.root.scrollTop, end = top + this.root.clientHeight
    const nodes = new Set([...this.active.keys(), ...this.fallback.keys()])
    const keep = new Set()
    if (retain && end > top) {
      let best = 0
      for (const n of nodes) {
        const overlap = Math.min(end, n.offsetTop + n.offsetHeight) - Math.max(top, n.offsetTop)
        if (overlap <= 0) continue
        keep.add(n)
        const slot = this.active.get(n)
        if (overlap > best && replacement?.etag && this.etag && replacement.etag !== this.etag &&
            !this.proof?.shown && slot?.ready && slot.canvas.dataset.state === 'ready') {
          best = overlap
          const {scale, width, height} = slot.view
          this.outgoing = {etag:this.etag, number:n.dataset.pageNumber, scale, width, height,
            density:slot.density}
        }
      }
    }
    for (const node of nodes) this.evict(node, keep.has(node))
  }

  evict(node, keep = false) {
    if (!keep && this.proof?.node === node) this.clearProof()
    const slot = this.active.get(node)
    this.active.delete(node)
    slot?.paint?.cancel()
    slot?.text?.cancel()
    if (slot?.page && !slot.ready && !slot.error) slot.page.cleanup()
    if (keep && slot?.ready) {
      slot.canvas.dataset.state = 'fallback'
      slot.canvas.setAttribute('aria-hidden','true')
      this.fallback.set(node, slot.canvas)
    } else freePDFCanvas(slot?.canvas)
    if (!keep) {
      freePDFCanvas(this.fallback.get(node))
      this.fallback.delete(node)
    }
    this.syncSheet(node)
  }

  // Swap a whole page in one DOM operation. Detaching the text layer prevents
  // a selection on a proof from referring to the previous edition's words.
  syncSheet(node) {
    const proof = this.proof
    if (proof?.shown && proof.node === node) {
      if (node.dataset.state !== 'proof') node.replaceChildren(proof.canvas, proof.label)
      node.dataset.state = 'proof'
      return
    }
    const slot = this.active.get(node)
    if (slot?.ready) {
      node.replaceChildren(slot.canvas)
      if (slot.layer) node.appendChild(slot.layer)
      node.dataset.state = 'ready'
    } else if (this.fallback.has(node)) {
      const canvas = this.fallback.get(node)
      node.replaceChildren(canvas)
      node.dataset.state = canvas.dataset.state === 'resizing' ? 'resizing' : 'fallback'
    } else {
      node.replaceChildren()
      if (slot) node.dataset.state = slot.error ? 'error' : 'loading'
      else delete node.dataset.state
    }
  }

  firstAt(y) {
    const nodes = this.root.children
    let low = 0, high = nodes.length - 1
    while (low < high) {
      const mid = Math.floor((low + high) / 2)
      const node = nodes[mid]
      if (node.offsetTop + node.offsetHeight <= y) low = mid + 1
      else high = mid
    }
    return nodes[low]
  }

  anchor() {
    const node = this.firstAt(this.root.scrollTop)
    if (!node?.offsetHeight) return
    const y = this.root.scrollTop - node.offsetTop
    return {
      index:Number(node.dataset.pageNumber) - 1,
      // Scale the position within a page, but not the gap above it.
      offset:Math.max(0, y) / node.offsetHeight,
      gap:Math.min(0, y),
      left:this.root.scrollLeft / node.offsetWidth
    }
  }

  restore(anchor) {
    if (!anchor) return
    const node = this.root.children[anchor.index] || this.root.lastElementChild
    this.root.scrollTop = node.offsetTop + node.offsetHeight * anchor.offset + anchor.gap
    this.root.scrollLeft = node.offsetWidth * anchor.left
    this.lastTop = this.root.scrollTop
  }

  density(height) {
    // A viewport contains at most one full screen of interior sheets and
    // two partial edge sheets. Scale down extremely tall or wide bitmaps.
    return Math.min(2, Math.max(1.5, devicePixelRatio),
      Math.sqrt(PDF_PAGE_PIXELS / (this.width * Math.max(height, this.root.clientHeight))),
      8192 / Math.max(this.width, height))
  }

  pixels(node) {
    const canvas = this.active.get(node)?.canvas
    if (canvas) return canvas.width * canvas.height
    return this.width * node.offsetHeight * this.density(node.offsetHeight) ** 2
  }

  layout(anchor, fresh = false) {
    const root = this.root
    if (!root.clientWidth || !root.clientHeight) {
      this.clearProof()
      if (this.active.size || this.fallback.size) this.invalidate(false)
      return
    }
    const style = getComputedStyle(root)
    const width = Math.max(100, root.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight))
    const paperWidth = Math.round(width * this.zoom * this.uiScale)
    const dragging = (paperWidth !== this.width || this.dragAnchor) && !fresh && this.doc &&
      !this.proof && root.closest?.('.workspace-panes.is-resizing')
    if (!dragging || root.scrollTop !== this.lastTop) this.dragAnchor = null
    if (paperWidth !== this.width) {
      anchor ||= this.dragAnchor || this.anchor()
      if (!this.doc) {
        if (this.proof?.shown || this.proof?.paint) this.clearProof()
      } else if (!fresh && !this.dragAnchor) {
        this.clearProof()
        this.invalidate()
        // Scale the current bitmap with CSS throughout a divider drag. Hold
        // one precise anchor so rounding cannot accumulate at every width.
        // Never present an earlier edition or a proof as a current page.
        if (dragging && anchor && this.fallback.size &&
            [...this.fallback.values()].every(c => c.dataset.documentId === root.dataset.documentId)) {
          this.dragAnchor = anchor
          for (const [node,canvas] of this.fallback) {
            node.dataset.state = canvas.dataset.state = 'resizing'
          }
          dragging.addEventListener('lostpointercapture', this.schedule, {once:true})
        }
      }
      this.width = paperWidth
      root.style.setProperty('--paper-width', paperWidth + 'px')
    }
    if (!this.doc) return
    this.restore(anchor)
    if (this.dragAnchor) return
    if (this.proof && this.proofPage() !== this.proof.number) this.clearProof()
    const top = root.scrollTop, end = top + root.clientHeight
    // Once multiple large displacements arrive on consecutive frames, draw
    // visible pages only. Resume prefetch on the first stationary frame,
    // even when no page paint is pending. Isolated jumps stay immediate.
    const fast = Math.abs(top - this.lastTop) > root.clientHeight / 2
    const moving = fast && this.fastScroll
    this.fastScroll = fast
    if (fast) this.schedule()
    if (top !== this.lastTop) this.direction = Math.sign(top - this.lastTop)
    this.lastTop = top
    const visible = []
    for (let node = this.firstAt(top); node && node.offsetTop < end; node = node.nextElementSibling) {
      visible.push(node)
    }
    if (!visible.length) {
      if (this.active.size || this.fallback.size) this.invalidate(false)
      return
    }
    // Paint the most visible sheet first. Queue two sheets in the direction
    // of travel and one behind, only when those buffers fit the pixel budget.
    const low = visible[0], high = visible[visible.length - 1]
    const ahead = this.direction > 0 ? 'nextElementSibling' : 'previousElementSibling'
    const next = this.direction > 0 ? high.nextElementSibling : low.previousElementSibling
    const back = this.direction > 0 ? low.previousElementSibling : high.nextElementSibling
    const overlap = n => Math.min(end, n.offsetTop + n.offsetHeight) - Math.max(top, n.offsetTop)
    visible.sort((a,b) => overlap(b) - overlap(a))
    const wanted = new Set(visible)
    let budget = PDF_BUFFER_PIXELS - visible.reduce((sum, n) => sum + this.pixels(n), 0)
    if (this.proof) budget -= PDF_PROOF_PIXELS
    if (this.cachedPage) budget -= this.cachedPage.canvas.width * this.cachedPage.canvas.height
    for (const n of this.fallback.keys()) {
      if (!wanted.has(n)) this.evict(n)
    }
    // Starting a neighboring PDF.js render and creating hundreds of text
    // spans here can block the actual canvas swap in WebKit. Let visible
    // sheets paint first. Never hold selection indefinitely for a slow or
    // broken neighbor. A stationary viewer must also resume prefetch.
    const canvasFirst = this.canvasFirst > 0
    if (canvasFirst && visible.some(n => this.active.get(n)?.ready)) {
      const complete = visible.every(n => this.active.get(n)?.ready || this.active.get(n)?.error)
      this.canvasFirst = complete ? 0 : this.canvasFirst - 1
      this.schedule()
    }
    if (!canvasFirst && !this.fallback.size) {
      for (const n of [next, back, next?.[ahead]]) {
        if (!n) continue
        const size = this.pixels(n)
        if (size <= budget) {
          wanted.add(n)
          budget -= size
        }
      }
    }

    // Superseded getPage promises and text layout must not block a jump.
    const limit = PDF_PARALLEL_PAINTS - (this.proof && !this.proof.shown ? 1 : 0)
    const queue = [...wanted].filter(n => {
      const slot = this.active.get(n)
      if (moving && !slot && !visible.includes(n)) return false
      return !slot || (!slot.ready && !slot.error)
    }).slice(0, limit)
    for (const [node, slot] of this.active) {
      if (!wanted.has(node)) this.evict(node)
      else if (!slot.ready && !slot.error && !queue.includes(node)) this.evict(node, visible.includes(node))
    }
    for (const node of queue) {
      if (this.active.has(node)) continue
      const slot = {}
      this.active.set(node, slot)
      this.syncSheet(node)
      this.draw(node, slot).catch(error => {
        if (this.active.get(node) !== slot) return
        slot.paint = null
        slot.error = error
        freePDFCanvas(slot.canvas)
        slot.page?.cleanup()
        freePDFCanvas(this.fallback.get(node))
        this.fallback.delete(node)
        if (this.proof?.node === node) this.clearProof()
        this.syncSheet(node)
      }).finally(this.schedule)
    }
    for (const node of visible) {
      const slot = this.active.get(node)
      if (slot?.error && !slot.reported) {
        slot.reported = true
        this.onError(slot.error)
      }
      if (!canvasFirst && slot?.ready && !slot.layer && node.dataset.state !== 'proof') this.selectable(node, slot)
    }
  }

  paint(slot, page, view, density) {
    const canvas = slot.canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.floor(view.width * density))
    canvas.height = Math.max(1, Math.floor(view.height * density))
    slot.paint = page.render({
      canvasContext:canvas.getContext('2d', {alpha:false}),
      viewport:view, transform:[density, 0, 0, density, 0, 0]
    })
  }

  async draw(node, slot) {
    const page = await this.doc.getPage(Number(node.dataset.pageNumber))
    if (this.active.get(node) !== slot) return
    slot.page = page
    const native = page.getViewport({scale:1})
    const view = slot.view = page.getViewport({scale:this.width / native.width})
    if (Math.abs(node.offsetHeight - view.height) > 1) {
      const anchor = this.anchor()
      node.style.aspectRatio = view.width / view.height
      this.restore(anchor)
      this.schedule()
    }
    const density = slot.density = this.density(view.height)
    const cached = this.cachedPage
    if (cached && cached.etag === this.etag && cached.number === node.dataset.pageNumber &&
        cached.scale === view.scale && cached.width === view.width && cached.height === view.height &&
        cached.density === density && cached.canvas.width === Math.max(1, Math.floor(view.width * density)) &&
        cached.canvas.height === Math.max(1, Math.floor(view.height * density))) {
      // Reuse pixels only. The new page and viewport own a fresh text layer.
      this.cachedPage = null
      slot.canvas = cached.canvas
      slot.canvas.removeAttribute('aria-hidden')
    } else {
      this.paint(slot, page, view, density)
      if (this.canvasFirst > 0) prioritizeVisiblePaint(page, slot.paint)
      await slot.paint.promise
      if (this.active.get(node) !== slot) return
      slot.paint = null
    }
    const canvas = slot.canvas
    canvas.dataset.documentId = this.root.dataset.documentId
    canvas.dataset.renderId = this.root.dataset.renderId
    // Drop the page's image buffers and graphics operators immediately.
    // PDF.js fetches selectable text through an independent stream.
    page.cleanup()
    slot.ready = true
    canvas.dataset.state = 'ready'
    if (this.proof?.replacing && this.proof.node === node) this.clearProof()
    else this.syncSheet(node)
    const old = this.fallback.get(node)
    if (old?.dataset.state === 'fallback' && this.outgoing?.number === node.dataset.pageNumber) {
      freePDFCanvas(this.cachedPage?.canvas)
      this.cachedPage = {...this.outgoing, canvas:old}
      this.outgoing = null
    } else freePDFCanvas(old)
    this.fallback.delete(node)
  }

  async selectable(node, slot) {
    const layer = slot.layer = document.createElement('div')
    layer.className = 'textLayer'
    layer.style.setProperty('--scale-factor', slot.view.scale)
    node.appendChild(layer)
    try {
      const stream = slot.page.streamTextContent()
      slot.text = pdfjsLib.renderTextLayer({
        container:layer, viewport:slot.view,
        textContentSource:window.InstantPreview?.capture(stream,slot) || stream
      })
      await slot.text.promise
      slot.text = null
      if (this.active.get(node) === slot) this.instant?.textReady()
    } catch (error) {
      if (this.active.get(node) === slot) this.onError(error)
    }
  }
}
