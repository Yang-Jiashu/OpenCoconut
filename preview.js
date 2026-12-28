// Keep a lightweight paper-sized placeholder for every page. Only the viewport
// and a small scroll margin have a bitmap and a selectable text layer.
window.Preview = class Preview {
  constructor(container, onError = console.error) {
    this.root = container
    this.onError = onError
    this.root.classList.add('pdf-preview')
    this.generation = 0
    this.zoom = 1
    this.uiScale = 1
    this.active = new Map()
    this.drawing = 0
    this.schedule = () => {
      if (!this.frame) this.frame = requestAnimationFrame(() => {
        this.frame = 0
        if (this.doc) this.layout()
      })
    }
    container.addEventListener('scroll', this.schedule, {passive: true})
    this.resize = new ResizeObserver(this.schedule)
    this.resize.observe(container)
  }

  get numPages() { return this.doc?.numPages || 0 }

  async show(blob) {
    const generation = ++this.generation
    const data = await blob.arrayBuffer()
    if (generation !== this.generation) return 0
    // Reuse the parser worker across builds, but release the old PDF and fonts.
    this.worker ||= new pdfjsLib.PDFWorker()
    const loading = pdfjsLib.getDocument({
      data, worker: this.worker, isEvalSupported: false,
      canvasMaxAreaInBytes: 32 * 1024 * 1024
    })
    let doc, first
    try {
      doc = await loading.promise
      first = (await doc.getPage(1)).getViewport({scale: 1})
    } finally {
      if (!first || generation !== this.generation) await loading.destroy()
    }
    if (generation !== this.generation) return 0

    const anchor = this.anchor()
    this.release()
    this.doc = doc
    this.etag = blob.etag
    this.root.style.setProperty('--paper-ratio', first.width / first.height)
    const pages = document.createDocumentFragment()
    for (let n = 1; n <= doc.numPages; n++) {
      const node = document.createElement('div')
      node.className = 'pdf-sheet'
      node.dataset.pageNumber = n
      pages.appendChild(node)
    }
    this.root.replaceChildren(pages)
    this.layout(anchor)
    return doc.numPages
  }

  setUiScale(factor) {
    this.uiScale = factor
    this.schedule()
  }

  setZoom(factor) {
    this.zoom = factor
    this.schedule()
  }

  cancelPending() {
    this.generation++
  }

  clear() {
    this.cancelPending()
    this.etag = null
    this.release()
    this.root.replaceChildren()
    this.root.scrollTo(0, 0)
  }

  release() {
    for (const node of this.active.keys()) this.evict(node)
    this.doc?.destroy().catch(this.onError)
    this.doc = null
  }

  firstAt(y) {
    const nodes = this.root.children
    let low = 0, high = nodes.length - 1
    while (low < high) {
      const mid = Math.floor((low + high) / 2)
      const node = nodes[mid]
      if (node.offsetTop + node.offsetHeight < y) low = mid + 1
      else high = mid
    }
    return nodes[low]
  }

  // Preserve page number and relative offset across recompile, zoom and resize.
  anchor() {
    const node = this.firstAt(this.root.scrollTop)
    if (!node?.offsetHeight) return
    return {
      index: Number(node.dataset.pageNumber) - 1,
      offset: (this.root.scrollTop - node.offsetTop) / node.offsetHeight,
      left: this.root.scrollLeft / node.offsetWidth
    }
  }

  restore(anchor) {
    if (!anchor) return
    const node = this.root.children[anchor.index] || this.root.lastElementChild
    this.root.scrollTop = node.offsetTop + node.offsetHeight * anchor.offset
    this.root.scrollLeft = node.offsetWidth * anchor.left
  }

  layout(anchor) {
    const root = this.root
    if (!root.clientWidth || !root.clientHeight) {
      // No layout boxes while collapsed. Retain the document, release bitmaps.
      for (const node of this.active.keys()) this.evict(node)
      return
    }
    const style = getComputedStyle(root)
    const width = Math.max(100, root.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight))
    const paperWidth = Math.round(width * this.zoom * this.uiScale)
    if (paperWidth !== this.width) {
      anchor ||= this.anchor()
      for (const node of this.active.keys()) this.evict(node)
      this.width = paperWidth
      root.style.setProperty('--paper-width', paperWidth + 'px')
    }
    this.restore(anchor)

    const wanted = new Set()
    const end = root.scrollTop + root.clientHeight + 140
    for (let node = this.firstAt(root.scrollTop - 140); node && node.offsetTop < end; node = node.nextElementSibling) {
      wanted.add(node)
    }
    for (const node of this.active.keys()) if (!wanted.has(node)) this.evict(node)
    for (const node of wanted) {
      if (this.drawing >= 2) break
      if (this.active.has(node)) continue
      const slot = {}
      this.active.set(node, slot)
      this.drawing++
      this.draw(node, slot).catch(error => {
        if (this.active.get(node) === slot) this.onError(error)
      }).finally(() => {
        this.drawing--
        this.schedule()
      })
    }
  }

  evict(node) {
    const slot = this.active.get(node)
    this.active.delete(node)
    slot.paint?.cancel()
    slot.text?.cancel()
    if (slot.canvas) slot.canvas.width = slot.canvas.height = 0
    node.replaceChildren()
    slot.page?.cleanup()
  }

  async draw(node, slot) {
    const page = await this.doc.getPage(Number(node.dataset.pageNumber))
    if (this.active.get(node) !== slot) return
    slot.page = page
    const native = page.getViewport({scale: 1})
    const view = page.getViewport({scale: this.width / native.width})
    // Some documents mix landscape figures with portrait article pages.
    if (Math.abs(node.offsetHeight - view.height) > 1) {
      const anchor = this.anchor()
      node.style.aspectRatio = view.width / view.height
      this.restore(anchor)
    }

    // Constrain the preview bitmap only. The PDF itself remains vector data.
    const {width, height} = view
    const area = width * height
    const viewportArea = width * (this.root.clientHeight + 280)
    const density = Math.min(2, Math.max(1.5, devicePixelRatio),
      Math.sqrt(4_000_000 / area), Math.sqrt(8_000_000 / viewportArea),
      8192 / Math.max(width, height))
    const canvas = slot.canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.floor(width * density))
    canvas.height = Math.max(1, Math.floor(height * density))
    const layer = document.createElement('div')
    layer.className = 'textLayer'
    layer.style.setProperty('--scale-factor', view.scale)
    slot.paint = page.render({
      canvasContext: canvas.getContext('2d', {alpha: false}),
      viewport: view, transform: [density, 0, 0, density, 0, 0]
    })
    await slot.paint.promise
    slot.paint = null
    if (this.active.get(node) !== slot) return
    node.append(canvas, layer)
    slot.text = pdfjsLib.renderTextLayer({
      container: layer, viewport: view, textContentSource: page.streamTextContent()
    })
    await slot.text.promise
    slot.text = null
  }
}
