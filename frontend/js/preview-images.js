// Only the PDF.js display copy is rewritten. Keep the source Blob immutable,
// all object offsets fixed, and require Tectonic's exact stream layouts.
;(() => {
  const MiB = 1024 * 1024
  const maxFile = 64 * MiB
  const cache = new Map()
  let cacheSize = 0
  let decoder
  function text(bytes, start, end) {
    decoder ||= new TextDecoder('latin1')
    return decoder.decode(bytes.subarray(start, end))
  }

  if (typeof window !== 'undefined') {
    // Read-only inspection of Tectonic page streams reuses the same strict
    // cross-reference lookup as preview preparation, never a byte search.
    window.PreviewStreams = Object.freeze({index:pdf=>index(pdf,true),compressedObject,small,text})
    let worker, cancelObsolete, queue = Promise.resolve()
    function run(blob, current) {
      return new Promise((resolve, reject) => {
        worker ||= new Worker('preview-images.js')
        cancelObsolete = () => { if (!current()) reject() }
        worker.onerror = worker.onmessageerror = reject
        worker.onmessage = event => resolve(event.data)
        worker.postMessage(blob)
      })
    }
    window.preparePreviewData = (blob, current = () => true) => {
      // Avoid blocking a full PDF on a discarded proof's large image decode.
      // Keep the worker's image cache if it is idle or still doing useful work.
      cancelObsolete?.()
      if (!window.Worker || blob.size < 64 * 1024 || blob.size > maxFile) return blob.arrayBuffer()
      // One decode at a time, even if the single-page proof and full build overlap.
      const next = queue.then(async () => {
        if (!current()) return
        let timeout
        try {
          return await Promise.race([run(blob, current), new Promise((_, reject) => {
            timeout = setTimeout(reject, 15000)
          })])
        } catch {
          worker?.terminate()
          worker = null
          if (current()) return blob.arrayBuffer()
        } finally {
          cancelObsolete = null
          clearTimeout(timeout)
          if (worker) worker.onmessage = worker.onerror = worker.onmessageerror = null
        }
      })
      queue = next.then(() => {}, () => {})
      return next
    }
    window.preparePreviewData.cancelObsolete = () => cancelObsolete?.()
    return
  }

  function check(ok) {
    if (!ok) throw new Error('Unsupported preview stream')
  }

  // Small input chunks bound the inflate queue even for near-solid images.
  async function* inflate(bytes, limit) {
    let offset = 0
    const reader = new ReadableStream({
      pull(controller) {
        if (offset >= bytes.length) return controller.close()
        controller.enqueue(bytes.subarray(offset, offset+4096))
        offset += 4096
      }
    }).pipeThrough(new DecompressionStream('deflate')).getReader()
    try {
      while (true) {
        const {value, done} = await reader.read()
        if (done) break
        limit -= value.length
        check(limit >= 0)
        yield value
      }
    } finally {
      await reader.cancel()
    }
  }

  async function small(bytes, limit) {
    const output = new Uint8Array(limit)
    let length = 0
    for await (const part of inflate(bytes, limit)) {
      output.set(part, length)
      length += part.length
    }
    return output.subarray(0, length)
  }

  // The incremental writer (qpdf) reorders keys and adds spaces. Recognize
  // only complete, known dictionaries. Unknown filters and extra keys must
  // bypass the display transform, including on an otherwise supported file.
  function canonical(dict) {
    if (!dict.startsWith('<< /')) return dict
    const image = /^<< \/BitsPerComponent 8 \/ColorSpace (\/DeviceRGB|\/DeviceGray|\d+ 0 R) \/Filter \/FlateDecode \/Height (\d+)(?: \/SMask (\d+) 0 R)? \/Subtype \/Image \/Type \/XObject \/Width (\d+) \/Length (\d+) >>$/.exec(dict)
    if (image) {
      const [,space,h,mask,w,length] = image
      return '<</Type/XObject/Subtype/Image/Width '+w+'/Height '+h+'/ColorSpace'+
        (space.startsWith('/') ? space : ' '+space)+(mask ? '/SMask '+mask+' 0 R' : '')+
        '/BitsPerComponent 8/Length '+length+'/Filter/FlateDecode>>'
    }
    return dict
      .replace(/^<< \/Alternate \/DeviceRGB \/Filter \/FlateDecode \/N 3 \/Length (\d+) >>$/, '<</N 3/Alternate/DeviceRGB/Length $1/Filter/FlateDecode>>')
      .replace(/^<< \/Filter \/FlateDecode \/Length (\d+) >>$/, '<</Filter/FlateDecode/Length $1>>')
      .replace(/^<< \/Type \/ObjStm \/Length (\d+) \/Filter \/FlateDecode \/N (\d+) \/First (\d+) >>$/, '<</Type/ObjStm/N $2/First $3/Filter/FlateDecode/Length $1>>')
  }

  // Never discover objects by searching inside binary streams. A replacement
  // must end at exactly the next physical object in the original xref.
  function object(pdf, start, end) {
    const header = /^(\d+) 0 obj\n(<<[\x20-\x7e\n]{1,440}?>>)\nstream\n/.exec(text(pdf, start, start+480))
    if (!header) return
    const dict = header[2].replace(/\n/g, ' ')
    const length = Number(/\/Length (\d+)(?= ?(?:\/|>>))/.exec(dict)?.[1])
    const data = start + header[0].length
    if (data + length + 18 !== end || text(pdf, end-18, end) !== '\nendstream\nendobj\n') return
    return {id:+header[1], start, end, dict:canonical(dict), bytes:pdf.subarray(data, data+length)}
  }

  async function predictedTable(xref) {
    const m = /^<< \/Type \/XRef \/Length \d+ \/Filter \/FlateDecode \/DecodeParms << \/Columns (\d+) \/Predictor 12 >> \/W \[ 1 ([1-4]) ([12]) \] \/Info \d+ 0 R \/Root \d+ 0 R \/Size (\d+) \/ID \[<[\da-f]{32}><[\da-f]{32}>\] >>$/.exec(xref.dict)
    if (!m) return
    const stride = +m[1], width = +m[2], slot = +m[3], count = +m[4]
    check(1+width+slot === stride && count > 0 && count <= 50000)
    const encoded = await small(xref.bytes, (stride+1)*count)
    check(encoded.length === (stride+1)*count)
    const table = new Uint8Array((width+3)*count)
    const row = new Uint8Array(stride)
    for (let i=0, at=0, pos=0; i<count; i++) {
      // Fixed PNG Up predictor, with each row relative to the previous one.
      check(encoded[at++] === 2)
      for (let j=0; j<stride; j++) row[j] += encoded[at++]
      table.set(row.subarray(0,width+1),pos)
      table.set(row.subarray(width+1),pos+width+3-slot)
      pos += width+3
    }
    return {table,stride:width+3}
  }

  function trailer(pdf) {
    const tail = /startxref\n(\d+)\n%%EOF\n$/.exec(text(pdf, -48))
    if (tail) return {offset:+tail[1], end:pdf.length-tail[0].length}
  }

  // Only follow our own bounded, uncompressed xref chain. Read offsets
  // backwards, then apply newer entries in order. The initial PDF still
  // owns the large raster streams, including the original transparency mask.
  function delta(pdf, offset, end) {
    const marker = '%OpenCoconut-delta-v1\n'
    const header = /^(\d+) 0 obj\n<< \/Type \/XRef \/Length (\d+) \/W \[1 4 2\] \/Index \[([\d ]+)\] \/Info \d+ 0 R \/Root \d+ 0 R \/Size (\d+) \/ID \[<[\da-f]{32}><[\da-f]{32}>\] \/Prev (\d+) \/OCStart (\d+) \/OCCount (\d+) >>\nstream\n/.exec(text(pdf,offset,Math.min(end,offset+8192)))
    if (!header) return
    const size = +header[4], prev = +header[5], start = +header[6], count = +header[7]
    const data = offset + header[0].length
    check(count >= 1 && count <= 12 && 9 <= prev && prev < start && start < offset &&
          text(pdf,start,start+marker.length) === marker && +header[1] === size-1 && size <= 50000 &&
          data + Number(header[2]) + 18 === end && text(pdf,end-18,end) === '\nendstream\nendobj\n')
    const spans = header[3].split(' ').map(Number)
    check(spans.length % 2 === 0 && spans.length <= 128)
    const entries = []
    let at = data
    for (let i=0; i<spans.length; i+=2) {
      const id = spans[i], n = spans[i+1]
      check(id > (entries.at(-1)?.id || 0) && n > 0 && id+n <= size)
      for (let j=0; j<n; j++,at+=7) {
        check(at+7 <= end-18 && pdf[at] === 1 && !pdf[at+5] && !pdf[at+6])
        const ref = new DataView(pdf.buffer,pdf.byteOffset+at+1,4).getUint32(0)
        check(ref >= start+marker.length && ref <= offset && text(pdf,ref,ref+20).startsWith((id+j)+' 0 obj\n'))
        entries.push({id:id+j, type:1, ref, slot:0})
      }
    }
    check(at === end-18 && entries.at(-1)?.id === size-1 && entries.at(-1).ref === offset)
    return {start, prev, count, size, entries, end}
  }

  function directObjects(pdf, direct, end, inspect) {
    direct.sort((a, b) => a.ref - b.ref)
    for (let i=0; i<direct.length; i++) {
      const e = direct[i]
      const next = direct[i+1]?.ref ?? end
      check(e.ref >= 9 && e.ref < next && !e.slot)
      const obj = object(pdf, e.ref, next)
      if (obj?.id === e.id) e.obj = obj
      else if (!obj && next-e.ref <= 100) {
        const value = /^(\d+) 0 obj\n\[ (\/ICCBased )?(\d+) 0 R \]\nendobj\n$/.exec(text(pdf,e.ref,next))
        if (value && +value[1] === e.id) e.array = '['+(value[2] || '')+value[3]+' 0 R]'
      }
      if (!inspect && !obj && !e.array && next-e.ref <= 8192)
        e.raw = text(pdf,e.ref,next).split('\nstream\n',1)[0]
      // The voice logo verifier looks up the latest page's /Contents.
      if (inspect && !obj && !e.array && next-e.ref <= 8192) {
        const page = /^(\d+) 0 obj\n(<< [^<>\r\n]+ \/Type \/Page >>)\nendobj\n$/.exec(text(pdf,e.ref,next))
        if (page && +page[1] === e.id) e.page = page[2]
      }
    }
  }

  async function index(pdf, inspect = false) {
    check(text(pdf, 0, 9) === '%PDF-1.5\n')
    let tail = trailer(pdf)
    if (!tail) return
    const full = pdf, updates = []
    for (;;) {
      const update = delta(pdf,tail.offset,tail.end)
      if (!update) break
      check(!updates.length || update.count === updates.at(-1).count - 1)
      updates.push(update)
      pdf = pdf.subarray(0,update.start)
      tail = trailer(pdf)
      check(tail && tail.offset === update.prev)
    }
    check(!updates.length || updates.at(-1).count === 1)
    const xref = object(pdf, tail.offset, tail.end)
    // xdvipdfmx can encode its 16-byte IDs as literal strings instead of
    // hex. Accept exactly two complete 16-byte IDs for either encoding.
    const header = /^<<\/Type\/XRef\/ID\[(?:<[\da-f]{32}>){2}\]/.exec(xref?.dict) ||
      /^<<\/Type\/XRef\/ID\[(?:\((?:\\[0-7]{3}|\\[\\()nrtbf]|[^()\\]){16}\)){2}\]/.exec(xref?.dict)
    let table, stride
    if (header) {
      const layout = /^\/Root \d+ 0 R\/Info \d+ 0 R\/Size (\d+)\/W\[1 ([1-4]) 2\]\/Filter\/FlateDecode\/Length \d+>>$/.exec(xref.dict.slice(header[0].length))
      if (!layout || +layout[1] > 50000) return
      stride = 3 + Number(layout[2])
      table = await small(xref.bytes, stride * layout[1])
      check(table.length === stride * layout[1])
    } else {
      const parsed = xref && await predictedTable(xref)
      if (!parsed) return
      table = parsed.table
      stride = parsed.stride
    }
    const entries = [], direct = []
    for (let i = 0; i < table.length; i += stride) {
      let ref = 0
      for (let j = i+1; j < i+stride-2; j++) ref = ref*256 + table[j]
      const entry = {id:entries.length, type:table[i], ref, slot:table[i+stride-2]*256 + table[i+stride-1]}
      entries.push(entry)
      if (entry.type === 1) direct.push(entry)
    }
    directObjects(pdf, direct, tail.end, inspect)
    check(direct.at(-1)?.ref === tail.offset)
    for (const revision of updates.reverse()) {
      check(revision.size > entries.length)
      directObjects(full, revision.entries, revision.end, inspect)
      for (const entry of revision.entries) entries[entry.id] = entry
      check(!entries.includes(undefined))
    }
    return entries
  }

  async function compressedObject(entries, id, cache = {}) {
    const e = entries[id]
    if (e?.array) return e.array
    if (e?.page) return e.page
    if (e?.type !== 2) return false
    const container = entries[e.ref]?.obj
    const desc = /^<<\/Type\/ObjStm\/N (\d+)\/First (\d+)\/Filter\/FlateDecode\/Length \d+>>$/.exec(container?.dict)
    if (!desc || +desc[1] > 500 || e.slot >= +desc[1] || +desc[2] > 16384) return false
    if (cache.container !== container) {
      cache.data = await small(container.bytes, MiB)
      cache.offsets = text(cache.data, 0, +desc[2]).trim().split(/\s+/).map(Number)
      cache.container = container
    }
    const {data,offsets} = cache
    const first = +desc[2]
    if (offsets.length !== 2*desc[1] || offsets[e.slot*2] !== id) return false
    const start = first + offsets[e.slot*2+1]
    const end = e.slot+1 < +desc[1] ? first + offsets[e.slot*2+3] : data.length
    if (!(first <= start && start < end && end <= data.length)) return false
    return text(data, start, end).trim().replace(/^\[ \/ICCBased (\d+) 0 R \]$/, '[/ICCBased $1 0 R]')
  }

  // Imported figures often have an indirect [/ICCBased n 0 R] in an ObjStm.
  async function rgbProfile(entries, id) {
    const ref = /^\[\/ICCBased (\d+) 0 R\]$/.exec(await compressedObject(entries,id))
    return ref && /^<<\/N 3\/Alternate\/DeviceRGB\/Length \d+\/Filter\/FlateDecode>>$/.test(entries[ref[1]]?.obj?.dict)
  }

  // Hold two sampled scanlines per input stream, not the full decoded image.
  async function* rows(obj, stride, height, h) {
    const pair = new Uint8Array(2*stride)
    let offset = 0, row = 0
    const at = () => Math.floor((row+.5)*height/(2*h)) * stride
    let next = at()
    for await (const chunk of inflate(obj.bytes, stride*height)) {
      const end = offset + chunk.length
      while (next < end && row < 2*h) {
        const stop = Math.min(end, next+stride)
        const from = Math.max(next, offset)
        pair.set(chunk.subarray(from-offset, stop-offset), (row%2)*stride + from-next)
        if (stop < next+stride) break
        row++
        next = at()
        if (!(row%2)) yield pair
      }
      offset = end
    }
    check(offset === stride*height && row === 2*h)
  }

  async function compress(bytes) {
    const stream = new Blob([bytes]).stream().pipeThrough(new CompressionStream('deflate'))
    return new Uint8Array(await new Response(stream).arrayBuffer())
  }

  // An imported transparent wordmark can have more pixels than a poster.
  // Only use a smaller display raster if we can follow its sole use from
  // image -> isolated form -> page resources -> a single early paint.
  // Unknown forms, multiple uses, clipping, and arbitrary content all keep
  // the normal 3 MP budget. The original PDF never goes through this step.
  async function smallMark(entries, image, mask, aspect) {
    const form = entries.find(e => e.obj?.dict.includes('/Im1 '+image.id+' 0 R'))
    if (!form || entries.length > 8192) return false
    const box = /^<<\/Type\/XObject\/Subtype\/Form\/FormType 1\/BBox\[0 0 ([\d.]+) ([\d.]+)\]\/Matrix\[1 0 0 1 0 0\]\/Resources<<\/ProcSet\[\/PDF\/ImageB\/ImageC\/ImageI\]\/XObject<<\/Im1 \d+ 0 R>>>>\/Filter\/FlateDecode\/Length \d+>>$/.exec(form.obj.dict)
    if (!box || form.obj.bytes.length>512) return false
    const draw = text(await small(form.obj.bytes,512))
    if (draw !== 'q Q q /Perceptual ri q '+box[1]+' 0 0 '+box[2]+' 0 0 cm /Im1 Do Q Q') return false

    const objects = new Map(), cache = {}
    let budget = 3*MiB, groups = 32
    // Share a single inflate per object container even when page and link
    // IDs interleave in the cross-reference table.
    for (const e of entries.slice().sort((a,b)=>a.ref-b.ref)) {
      if (!e.type) continue
      if (e.type===2 && entries[e.ref]?.obj!==cache.container && --groups<0) return false
      const dict = e.obj?.dict || e.raw || e.array || await compressedObject(entries,e.id,cache)
      if (!dict || (budget-=dict.length)<0) return false
      objects.set(e.id,dict)
    }
    // Only this exact simple form may read the image and its alpha mask.
    const ref = id => new RegExp('(?:^|\\D)'+id+'\\s+0\\s+R\\b')
    const rgbRef = ref(image.id), alphaRef = ref(mask.id), formRef = ref(form.id)
    const uses = new Map()
    for (const [id,dict] of objects) {
      if ((id!==form.id && rgbRef.test(dict)) || (id!==image.id && alphaRef.test(dict))) return false
      if (!formRef.test(dict)) continue
      const name = /\/XObject\s*<<\s*\/(Fm\d+) (\d+) 0 R\s*>>/.exec(dict)
      if (!name || +name[2]!==form.id) return false
      uses.set(id,name[1])
    }
    let page,name
    for (const dict of objects.values()) {
      const resource = /\/Resources (\d+) 0 R/.exec(dict)
      if (!resource || !uses.has(+resource[1])) continue
      if (page || !/\/Type\s*\/Page\b/.test(dict)) return false
      page = dict
      name = uses.get(+resource[1])
    }
    if (!page) return false
    // Require a known media box with no crop or rotation in the ancestry.
    let media
    for (let d=page, depth=0; d; depth++) {
      if (depth>8 || /\/(?:Rotate|CropBox|UserUnit)/.test(d)) return false
      if (!media && d.includes('/MediaBox')) {
        const indirect = /\/MediaBox (\d+) 0 R/.exec(d)
        media = /\[\s*0 0 ([\d.]+) ([\d.]+)\s*\]/.exec(indirect ? objects.get(+indirect[1]) : d.split('/MediaBox')[1])
        if (!media) return false
      }
      const parent = /\/Parent (\d+) 0 R/.exec(d)
      if (!parent) break
      d = objects.get(+parent[1])
      if (!d) return false
    }
    if (!media) return false
    const id = /\/Contents\[(\d+) 0 R\]/.exec(page)?.[1] ||
      /^\[(\d+) 0 R\]$/.exec(entries[/\/Contents (\d+) 0 R/.exec(page)?.[1]]?.array)?.[1]
    const stream = entries[id]?.obj
    if (!/^<<\/Filter\/FlateDecode\/Length \d+>>$/.test(stream?.dict)) return false
    const content = text(await small(stream.bytes,256*1024))
    const parts = content.split(new RegExp('/'+name+'\\b'))
    if (parts.length!==2 || !parts[1].startsWith(' Do ') || parts[0].length>8192) return false
    const tokens = parts[0].trim().split(/\s+/), stack = []
    let x=1, y=1
    for (let i=0; i<tokens.length; i++) {
      const op = tokens[i]
      if (op==='q') stack.push([x,y])
      else if (op==='Q') {
        if (!stack.length) return false
        ;[x,y] = stack.pop()
      } else if (op==='cm') {
        if (tokens[i-5]!=='0' || tokens[i-4]!=='0') return false
        x *= +tokens[i-6]; y *= +tokens[i-3]
      } else if (!/^(?:[-.\d]+|\[\]|\/pgf@ca[\d.]+|[wmlchfdJgG]|gs|rg)$/.test(op)) return false
    }
    // At most 1/10th of either side of the editor's 8192 px canvas limit.
    const w = Math.abs(x*box[1])/media[1], h = Math.abs(y*box[2])/media[2]
    return w>0 && h>0 && w<=.1 && h*aspect<=.1 && w*h<.004
  }

  async function reduce(rgb, mask, width, height, mark) {
    const scale = mark ? 1024 / Math.max(width,height) : Math.sqrt(3_000_000 / (width*height))
    const w = Math.floor(width*scale), h = Math.floor(height*scale)
    check(w && h)
    const pixels = new Uint8Array(w*h*3)
    const alpha = mask && new Uint8Array(w*h)
    const xs = Uint32Array.from({length:w*2}, (_, i) => Math.floor((i+.5)*width/(w*2)))
    const masks = mask && rows(mask, width, height, h)
    let out = 0
    try {
      for await (const line of rows(rgb, 3*width, height, h)) {
        const a = masks && (await masks.next()).value
        check(!mask || a)
        for (let x = 0; x < w*2; x += 2) {
          // Four samples in premultiplied colour avoid dark mask fringes.
          let weight = 0, r = 0, g = 0, b = 0
          for (let i = 0; i < 4; i++) {
            const pos = xs[x+(i&1)] + (i >> 1)*width
            const k = a ? a[pos] : 255
            weight += k
            r += k*line[3*pos]
            g += k*line[3*pos+1]
            b += k*line[3*pos+2]
          }
          if (alpha) alpha[out/3] = Math.round(weight/4)
          if (!weight) { out += 3; continue }
          pixels[out++] = Math.round(r/weight)
          pixels[out++] = Math.round(g/weight)
          pixels[out++] = Math.round(b/weight)
        }
      }
      if (masks) check((await masks.next()).done)
    } finally {
      await masks?.return()
    }
    return {w, h, rgb:await compress(pixels), mask:alpha && await compress(alpha)}
  }

  async function resized(rgb, mask, width, height, mark) {
    const hash = async obj => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', obj.bytes))).join('.')
    const [color, gray] = await Promise.all([hash(rgb), mask && hash(mask)])
    const key = (mark?'mark:':'')+width+'x'+height+':rgb:'+color+(mask ? ':gray:'+gray : '')
    if (cache.has(key)) {
      const hit = cache.get(key)
      cache.delete(key)
      cache.set(key, hit)
      return hit
    }
    const item = await reduce(rgb, mask, width, height, mark)
    item.size = item.rgb.length + (item.mask?.length || 0)
    if (item.size > 16*MiB) return item
    while (cache.size >= 16 || cacheSize + item.size > 16*MiB) {
      const oldest = cache.keys().next().value
      cacheSize -= cache.get(oldest).size
      cache.delete(oldest)
    }
    cache.set(key, item)
    cacheSize += item.size
    return item
  }

  function replacement(obj, {w, h}, bytes) {
    check(bytes.length < obj.bytes.length)
    const dict = obj.dict.replace(/\/Width \d+/, '/Width '+w).replace(/\/Height \d+/, '/Height '+h)
      .replace(/\/Length \d+/, '/Length '+bytes.length)
    const head = new TextEncoder().encode(obj.id+' 0 obj\n'+dict+'\nstream\n')
    const tail = new TextEncoder().encode('\nendstream\n')
    check(head.length + bytes.length + tail.length + 7 <= obj.end - obj.start)
    return pdf => {
      pdf.set(head, obj.start)
      const start = obj.start + head.length
      pdf.set(bytes, start)
      pdf.set(tail, start + bytes.length)
      pdf.fill(32, start + bytes.length + tail.length, obj.end-7)
    }
  }

  async function prepare(blob) {
    const data = await blob.arrayBuffer()
    if (data.byteLength > maxFile) return data
    try {
      const pdf = new Uint8Array(data)
      const entries = await index(pdf)
      if (!entries) return data
      const changes = []
      let budget = 1024 * MiB
      for (const {obj} of entries) {
        const m = /^<<\/Type\/XObject\/Subtype\/Image\/Width (\d+)\/Height (\d+)\/ColorSpace(?:\/DeviceRGB| (\d+) 0 R)(?:\/SMask (\d+) 0 R)?\/BitsPerComponent 8\/Length \d+\/Filter\/FlateDecode>>$/.exec(obj?.dict)
        if (!m) continue
        const width = +m[1], height = +m[2]
        if (width*height <= 32_000_000 || width > 65535 || height > 65535) continue
        const mask = entries[m[4]]?.obj
        if (m[4] && mask?.dict !== '<</Type/XObject/Subtype/Image/Width '+width+'/Height '+height+
          '/ColorSpace/DeviceGray/BitsPerComponent 8/Length '+mask?.bytes.length+'/Filter/FlateDecode>>') continue
        budget -= width*height*(mask ? 4 : 3)
        check(budget >= 0)
        if (m[3] && !await rgbProfile(entries, +m[3])) continue
        const mark = mask && width >= height && width <= 5*height &&
          await smallMark(entries,obj,mask,width/height).catch(()=>false)
        const item = await resized(obj, mask, width, height, mark)
        changes.push(replacement(obj, item, item.rgb))
        if (mask) changes.push(replacement(mask, item, item.mask))
      }
      // Commit only after validating all offsets, streams and replacement sizes.
      for (const apply of changes) apply(pdf)
    } catch { /* Unsupported browser, PDF layout, or invalid compressed bytes. */ }
    return data
  }

  if (typeof module !== 'undefined') module.exports = prepare
  else self.onmessage = async ({data:blob}) => {
    const data = await prepare(blob)
    self.postMessage(data, [data])
  }
})()
