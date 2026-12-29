'use strict'
const api = acquireVsCodeApi()
const title = document.querySelector('output')
const viewer = document.querySelector('main')
let pdf, worker, zoom = 1, generation = 0, pageNo = 1, render
async function paint() {
  const id = ++generation
  render?.cancel()
  try {
    const page = await pdf.getPage(pageNo)
    if (generation !== id) return
    const base = page.getViewport({scale:1})
    const scale = Math.max(100,viewer.clientWidth - 32) / base.width * zoom
    const ratio = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(12000000 / (base.width * base.height)) / scale)
    const viewport = page.getViewport({scale:scale * ratio})
    const canvas = document.createElement('canvas')
    canvas.width = Math.ceil(viewport.width)
    canvas.height = Math.ceil(viewport.height)
    canvas.style.width = (base.width * scale) + 'px'
    const task = render = page.render({canvasContext:canvas.getContext('2d'),viewport})
    await task.promise
    if (id !== generation) return
    viewer.replaceChildren(canvas)
    title.textContent = pageNo + ' / ' + pdf.numPages + ' · ' + Math.round(100*zoom) + '%'
    api.postMessage({rendered:pageNo,pages:pdf.numPages})
    page.cleanup()
  } catch (e) {
    if (generation === id) { title.textContent = e.message; api.postMessage({error:e.message}) }
  }
}
let incoming = 0
window.addEventListener('message', async ({data}) => {
  if (data.type !== 'pdf') return
  const serial = ++incoming
  try {
    worker ||= fetch(document.body.dataset.worker).then(async response => {
      if (!response.ok) throw Error('Cannot load PDF worker')
      pdfjsLib.GlobalWorkerOptions.workerSrc = URL.createObjectURL(await response.blob())
    })
    await worker
    const doc = await pdfjsLib.getDocument({data:new Uint8Array(data.bytes), isEvalSupported:false}).promise
    if (serial !== incoming) return doc.destroy()
    const old = pdf
    pdf = doc
    pageNo = data.reset ? 1 : Math.min(pageNo, doc.numPages)
    paint()
    old?.destroy()
  } catch (e) { if (serial === incoming) { title.textContent = e.message; api.postMessage({error:e.message}) } }
})
document.addEventListener('click', ({target}) => {
  if (!pdf || target.tagName !== 'BUTTON') return
  if (target.dataset.page) {
    pageNo = Math.max(1, Math.min(pdf.numPages, pageNo + Number(target.dataset.page)))
    viewer.scrollTop = 0
  } else zoom = Math.min(3, Math.max(.5, zoom + Number(target.dataset.zoom)))
  paint()
})
window.addEventListener('resize', () => { if (pdf) paint() })
api.postMessage({ready:true})
