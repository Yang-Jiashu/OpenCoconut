const test = require('node:test')
const assert = require('node:assert/strict')
const {readFileSync} = require('node:fs')
const {join} = require('node:path')
const vm = require('node:vm')
const {createDeflate, deflateSync, inflateSync} = require('node:zlib')
const {webcrypto} = require('node:crypto')
const script = readFileSync(join(__dirname, '..', '..', 'frontend', 'js', 'preview-images.js'), 'utf8')

function decoder() {
  const context = {module:{}, Blob, TextDecoder, TextEncoder, ReadableStream, Response,
    CompressionStream, crypto:webcrypto, inflates:0,
    DecompressionStream:class extends DecompressionStream {
      constructor(type) { super(type); context.inflates++ }
    }}
  vm.runInNewContext(script, context)
  return context
}

// Exercise the real 32 MP threshold without allocating a 100 MB test raster.
async function raster(pattern) {
  const compressor = createDeflate({level:1})
  const block = Buffer.alloc(8192 * 32 * pattern.length/4, Buffer.from(pattern))
  const chunks = []
  compressor.on('data', chunk => chunks.push(chunk))
  for (let i = 0; i < 4096; i += 32) compressor.write(block)
  compressor.end()
  await new Promise((resolve, reject) => compressor.on('end', resolve).on('error', reject))
  return Buffer.concat(chunks)
}

// A minimal set of Tectonic stream objects, including an indirect ICC colour
// space inside an ObjStm and a FlateDecode xref with physical byte offsets.
function fixture(rgb, alpha, {width=8192, maskWidth=width, extra='', channels=3, id='0'} = {}) {
  const offsets = [0]
  let pdf = Buffer.from('%PDF-1.5\n%test\n')
  function add(n, dict, bytes) {
    offsets[n] = pdf.length
    const header = n+' 0 obj\n<<'+dict.replace('SIZE', bytes.length)+'>>\nstream\n'
    pdf = Buffer.concat([pdf, Buffer.from(header), bytes, Buffer.from('\nendstream\nendobj\n')])
  }
  const image = '/Type/XObject/Subtype/Image/Width '
  const bits = '/BitsPerComponent\n8/Length SIZE/Filter/FlateDecode'
  add(3, image+maskWidth+'/Height 4096/ColorSpace/DeviceGray'+bits, alpha)
  add(4, image+width+'/Height 4096/ColorSpace 5 0 R/SMask 3 0 R'+bits+extra, rgb)
  add(6, '/N '+channels+'/Alternate/DeviceRGB/Length SIZE/Filter/FlateDecode', deflateSync('profile'))
  add(7, '/Type/ObjStm/N 1/First 4/Filter/FlateDecode/Length SIZE', deflateSync('5 0 [/ICCBased 6 0 R]\n'))
  const table = Buffer.alloc(9*6)
  offsets[8] = pdf.length
  offsets.forEach((offset, n) => {
    if (!offset) return
    table[6*n] = 1
    table.writeUIntBE(offset, 6*n+1, 3)
  })
  table[6*5] = 2
  table.writeUIntBE(7, 6*5+1, 3)
  add(8, '/Type/XRef/ID[<'+id.repeat(32)+'><'+id.repeat(32)+'>]/Root\n1 0 R/Info 2 0 R/Size 9/W[1 3 2]/Filter/FlateDecode/Length SIZE', deflateSync(table))
  pdf = Buffer.concat([pdf, Buffer.from('startxref\n'+offsets[8]+'\n%%EOF\n')])
  return {pdf, offsets}
}

function readImage(pdf, start) {
  const end = pdf.indexOf('\nstream\n', start)
  const head = pdf.toString('ascii', start, end)
  const [width, height, length] = ['Width', 'Height', 'Length'].map(key => Number(head.match('/'+key+' (\\d+)')[1]))
  const bytes = pdf.subarray(end+8, end+8+length)
  assert.equal(pdf.toString('ascii', end+8+length, end+8+length+11), '\nendstream\n')
  return {width, height, data:inflateSync(bytes)}
}

test('reduces a large image and mask together; preserves offsets, source Blob and cached pixels', async () => {
  // Transparent red and opaque blue. The first four samples should produce
  // translucent blue, without blending invisible red into the result.
  const rgb = await raster([255,0,0, 255,0,0, 0,0,255, 0,0,255])
  const alpha = await raster([0,0,255,255])
  const ctx = decoder()
  const prepare = ctx.module.exports
  const {pdf, offsets} = fixture(rgb, alpha)
  const blob = new Blob([pdf])
  const data = Buffer.from(await prepare(blob))
  assert.equal(ctx.inflates, 4)
  assert.ok(Buffer.from(await blob.arrayBuffer()).equals(pdf))
  assert.equal(data.length, pdf.length)
  for (const n of [3,4,6,7,8]) assert.equal(data.indexOf(n+' 0 obj\n'), offsets[n])
  assert.ok(data.subarray(offsets[6]).equals(pdf.subarray(offsets[6])))
  const image = readImage(data, offsets[4])
  const mask = readImage(data, offsets[3])
  const area = image.width * image.height
  assert.ok(area > 2e6 && area < 4e6)
  assert.equal(image.width, mask.width)
  assert.equal(image.height, mask.height)
  assert.equal(image.data.length, area*3)
  assert.equal(mask.data.length, area)
  assert.deepEqual([...image.data.subarray(0, 3)], [0, 0, 255])
  assert.equal(mask.data[0], 128)

  // Another document ID, identical compressed image and mask. Only the xref
  // and the small ICC reference container need to be inflated this time.
  const other = fixture(rgb, alpha, {id:'a'}).pdf
  const second = Buffer.from(await prepare(new Blob([other])))
  assert.equal(ctx.inflates, 6)
  assert.ok(second.subarray(0, offsets[6]).equals(data.subarray(0, offsets[6])))
  assert.ok(second.subarray(offsets[6]).equals(other.subarray(offsets[6])))
  const badMask = Buffer.from(alpha)
  badMask[0] ^= 1
  const changed = fixture(rgb, badMask).pdf
  assert.ok(Buffer.from(await prepare(new Blob([changed]))).equals(changed))
})

test('leaves unsupported streams and corrupt files untouched', async () => {
  const ctx = decoder()
  const bytes = deflateSync('not a raster')
  for (const options of [{width:7000}, {extra:'/DecodeParms<</Predictor 15>>'}, {maskWidth:8000}, {channels:4}]) {
    const {pdf} = fixture(bytes, bytes, options)
    const before = ctx.inflates
    assert.ok(Buffer.from(await ctx.module.exports(new Blob([pdf]))).equals(pdf))
    assert.equal(ctx.inflates - before, options.channels ? 2 : 1)
  }
  const {pdf} = fixture(bytes, bytes)
  for (const raw of [pdf, pdf.subarray(0, -8), Buffer.from('not a PDF')]) {
    assert.ok(Buffer.from(await ctx.module.exports(new Blob([raw]))).equals(raw))
  }
  ctx.DecompressionStream = undefined
  assert.ok(Buffer.from(await ctx.module.exports(new Blob([pdf]))).equals(pdf))
})

test('browser serializes requests in one worker and falls back when it fails', async () => {
  let workers = 0, active = 0, peak = 0
  class Worker {
    constructor(url) { assert.equal(url, 'preview-images.js'); workers++ }
    postMessage(blob) {
      peak = Math.max(++active, peak)
      setImmediate(() => {
        active--
        if (blob.size === 65537) this.onerror(new Error('failed'))
        else this.onmessage({data:new ArrayBuffer(blob.size+1)})
      })
    }
    terminate() {}
  }
  const window = {Worker}
  vm.runInNewContext(script, {window, Worker, setTimeout, clearTimeout})
  const prepare = window.preparePreviewData
  const out = await Promise.all(['aa','bbb','c'].map(s => prepare(new Blob([new Uint8Array(65536),s]))))
  assert.deepEqual(out.map(x => x.byteLength - 65536), [3,4,1])
  assert.equal(peak, 1)
  assert.equal(workers, 1)
  assert.equal((await prepare(new Blob(['tiny']))).byteLength, 4)
  window.Worker = undefined
  assert.equal((await prepare(new Blob(['raw']))).byteLength, 3)
})

test('a full PDF preempts a superseded proof and skips any obsolete queued images', async () => {
  const sent = []
  let stopped = 0
  class Worker {
    postMessage(blob) {
      sent.push(blob.name)
      if (blob.name === 'full') setImmediate(() => this.onmessage({data:'painted'}))
    }
    terminate() { stopped++ }
  }
  const window = {Worker}
  vm.runInNewContext(script, {window, Worker, setTimeout, clearTimeout})
  const prepare = name => window.preparePreviewData({size:100000, name,
    arrayBuffer() { assert.fail('obsolete sources should not be read again') }
  }, () => current === name)
  let current = 'proof'
  const proof = prepare(current)
  await new Promise(resolve => setImmediate(resolve))
  const queued = prepare(current)
  current = 'full'
  const full = prepare(current)
  assert.deepEqual(await Promise.all([proof, queued, full]), [undefined, undefined, 'painted'])
  assert.deepEqual(sent, ['proof','full'])
  assert.equal(stopped, 1)
})

test('stopping a build interrupts the obsolete image worker even without another PDF', async () => {
  let stopped = 0, started = 0, current = true
  class Worker {
    postMessage() { started++ }
    terminate() { stopped++ }
  }
  const window = {Worker}
  vm.runInNewContext(script, {window, Worker, setTimeout, clearTimeout})
  const prepare = window.preparePreviewData
  const waiting = prepare({size:100000}, () => current)
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(started,1)
  prepare.cancelObsolete()
  assert.equal(stopped,0)
  current = false
  prepare.cancelObsolete()
  assert.equal(await waiting,undefined)
  assert.equal(stopped,1)
})
