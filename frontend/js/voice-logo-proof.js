'use strict'
// Only a single removed image paint qualifies. Check Tectonic's page streams
// first, then render just the target page to measure the actual visible change.
;(() => {
  const MiB = 1024*1024
  const mismatch = '试编译还改变了其他内容，未生成标志修改。'
  const unsupported = '无法核对这两份 PDF 的页面内容，请重新完整编译后再试。'
  const outside = '变化不在指定页角，或无法确认是单个小标志。'

  async function contents(doc,signal) {
    const {index,compressedObject,small,text} = window.PreviewStreams
    const entries = await index(await doc.getData())
    if (!entries) throw Error()
    // Hold a single inflated object container per document. Never scan raw
    // bytes for page boundaries or rely on the ordering of object numbers.
    const cache = {}
    let remaining = 32*MiB
    return async number => {
      const sheet = await doc.getPage(number)
      if (signal.aborted || !sheet.ref || sheet.ref.gen !== 0) throw Error()
      const page = await compressedObject(entries,sheet.ref.num,cache)
      let id = /\/Type\/Page\/Parent \d+ 0 R\/Contents\[(\d+) 0 R\]/.exec(page)?.[1]
      if (!id && / \/Type \/Page >>$/.test(page)) {
        const value = / \/Contents (?:\[ (\d+) 0 R \]|(\d+) 0 R) /.exec(page)
        id = value?.[1] || /^\[(\d+) 0 R\]$/.exec(entries[value?.[2]]?.array)?.[1]
      }
      const stream = entries[id]?.obj
      if (!/^<<\/Filter\/FlateDecode\/Length \d+>>$/.test(stream?.dict)) throw Error()
      const compressed = stream.bytes
      return {sheet,compressed,async commands() {
        const bytes = await small(compressed,Math.min(remaining,MiB,65536+compressed.length*40))
        remaining -= bytes.length
        return text(bytes)
      }}
    }
  }

  // xdvipdfmx numbers forms and bitmaps together. Removing image N can shift
  // every later resource down one. Leave all text and drawing coordinates exact.
  function renumber(commands,id) {
    return commands.replace(/\/(Fm|Im)(\d+) Do\b/g,(s,type,n) =>
      +n > id ? '/'+type+(n-1)+' Do' : s)
  }
  function removed(before,after) {
    // A literal includegraphics paint consists of nested graphics state
    // saves (q), transforms (cm), optional clipping and one XObject (Do).
    const paint = /\/(?:Fm|Im)(\d+) Do /g
    let hit, attempts = 0
    while ((hit = paint.exec(before)) && ++attempts<=100) {
      let start = hit.index
      for (let depth=1;depth<=4;depth++) {
        start = before.lastIndexOf('q ',start-1)
        if (start<0 || hit.index-start>400 ||
            !/^(?:[-.\d ]|q |cm |re W n )+$/.test(before.slice(start,hit.index))) break
        const end = paint.lastIndex + 2*depth
        if (before.slice(paint.lastIndex,end) !== 'Q '.repeat(depth)) break
        const rest = before.slice(0,start)+before.slice(end)
        if (rest === after || renumber(rest,+hit[1]) === after) return +hit[1]
      }
    }
  }
  async function compare(doc,trial,page,signal,locate) {
    const [before,after] = await Promise.all([contents(doc,signal),contents(trial,signal)])
    let target,id
    for (let i=0;i<doc.numPages;i++) {
      if (signal.aborted) throw Error()
      // For a unique named asset, find the sole changed page locally in
      // document order. Its position can prompt clarification, never a write.
      const n = locate ? i+1 : !i ? page : i >= page ? i+1 : i
      const [a,b] = await Promise.all([before(n),after(n)])
      if (a.sheet.rotate!==b.sheet.rotate || a.sheet.userUnit!==b.sheet.userUnit ||
          a.sheet.view.some((v,k)=>v!==b.sheet.view[k])) return
      // Most pages are byte-identical. Avoid inflating them, particularly in
      // long papers with many paragraphs and only a few additional figures.
      if (a.compressed.length===b.compressed.length && a.compressed.every((v,k)=>v===b.compressed[k])) {
        if (!locate && !i) return
        continue
      }
      const [left,right] = await Promise.all([a.commands(),b.commands()])
      if (locate && left === right) continue
      if (!target) {
        id = removed(left,right)
        if (id === undefined) return
        target = {page:n,sheets:[a.sheet,b.sheet]}
      } else if (left !== right && renumber(left,id) !== right) return
    }
    return target
  }
  async function pixels(sheet,view,signal) {
    if (signal.aborted) throw Error()
    const canvas = document.createElement('canvas')
    canvas.width = Math.ceil(view.width)
    canvas.height = Math.ceil(view.height)
    const ctx = canvas.getContext('2d',{alpha:false})
    const task = sheet.render({canvasContext:ctx,viewport:view,background:'white'})
    const cancel = () => task.cancel()
    signal.addEventListener('abort',cancel,{once:true})
    try {
      await task.promise
      return ctx.getImageData(0,0,canvas.width,canvas.height)
    } finally {
      signal.removeEventListener('abort',cancel)
      canvas.width = canvas.height = 0
    }
  }
  function difference(a,b,box) {
    const {width:w,height:h} = a
    let l=w, t=h, r=0, bottom=0, count=0
    for (let i=0;i<a.data.length;i+=4) {
      if (Math.abs(a.data[i]-b.data[i])<4 && Math.abs(a.data[i+1]-b.data[i+1])<4 &&
          Math.abs(a.data[i+2]-b.data[i+2])<4) continue
      const x = (i/4)%w, y = Math.floor(i/4/w)
      l=Math.min(l,x); t=Math.min(t,y); r=Math.max(r,x+1); bottom=Math.max(bottom,y+1)
      count++
    }
    const dx = r-l, dy = bottom-t
    if (count<20 || dx<4 || dy<4 || dx>w*.32 || dy>h*.18 || dx*dy>w*h*.03 ||
        l<w*box[0] || t<h*box[1] || r>w*box[2] || bottom>h*box[3]) return
    return [l/w,t/h,r/w,bottom/h]
  }
  async function verify({doc,blob,page,box,locate = false,signal = new AbortController().signal}) {
    let task, stopping
    const stop = () => { if (task) stopping ||= task.destroy().catch(()=>{}) }
    try {
      if (!doc || doc.numPages>500 || !Number.isInteger(page) || page<1 || page>doc.numPages ||
          !Array.isArray(box) || box.length!==4 || !box.every(v=>Number.isFinite(v) && v>=0 && v<=1) ||
          !blob?.size || blob.size>64*MiB || signal.aborted) throw Error()
      if (doc.getDownloadInfo && (await doc.getDownloadInfo()).length>64*MiB) throw Error()
      const data = await (window.preparePreviewData?.(blob,()=>!signal.aborted) || blob.arrayBuffer())
      if (signal.aborted) throw Error()
      task = pdfjsLib.getDocument({data,isEvalSupported:false,canvasMaxAreaInBytes:32*MiB})
      signal.addEventListener('abort',stop,{once:true})
      const trial = await task.promise
      if (doc.numPages !== trial.numPages) return {error:mismatch}
      const target = await compare(doc,trial,page,signal,locate)
      if (!target) return {error:mismatch}
      const {sheets} = target
      const {width,height} = sheets[0].getViewport({scale:1})
      const scale = Math.min(3,Math.sqrt(1600000/(width*height)),2400/Math.max(width,height))
      const view = sheets[0].getViewport({scale})
      const a = await pixels(sheets[0],view,signal)
      const b = await pixels(sheets[1],view,signal)
      if (signal.aborted) throw Error()
      const changed = difference(a,b,box)
      if (!changed) return {error:locate ? '试编译的可见差异不足以确认一个独立小标志。' : outside}
      return {ok:true,page:target.page,box:changed}
    } catch {
      return {error:signal.aborted ? '已取消标志核对。' : unsupported}
    } finally {
      signal.removeEventListener('abort',stop)
      stop()
      await stopping
    }
  }
  window.VoiceLogoProof = {verify}
})()
