const test = require('node:test')
const assert = require('node:assert/strict')
const vm = require('node:vm')
const {readFileSync} = require('node:fs')
const {join} = require('node:path')
const script = readFileSync(join(__dirname,'../../frontend/js/voice-logo-proof.js'),'utf8')
const mark = 'q .5 0 0 .5 20 30 cm q 1 0 0 1 -10 -15 cm /Fm24 Do Q Q '
const words = 'BT /F1 8 Tf 20 490 Td[<00ab>]TJ ET '
const chart = id => 'q 80 0 0 40 10 50 cm /Im'+id+' Do Q '
const before = [words,mark+words,chart(25)]
const after = [words,words,chart(24)]

// Supply decoded page commands, but preserve page order, resource names and
// the separate paint step. The browser suite uses real Tectonic/PDF.js files.
function exercise(oldPages,newPages,opts={}) {
  const paints = [], controller = new AbortController()
  let disposed = false
  function documentOf(pages,markVisible) {
    return {
      numPages:pages.length,
      getData:() => pages.map(text=>({obj:{bytes:Buffer.from(text),dict:'<</Filter/FlateDecode/Length '+text.length+'>>'}})),
      getPage:n => ({
        ref:{num:n,gen:0},rotate:0,userUnit:1,view:[0,0,100,100],
        getViewport:() => ({width:100,height:100}),
        render:({canvasContext})=>{
          paints.push(n)
          if (markVisible && !opts.blank) {
            const [x,right] = opts.extent || [5,16]
            for (let y=12;y<17;y++)
              canvasContext.data.fill(0,(y*100+x)*4,(y*100+right)*4)
          }
          return {promise:Promise.resolve()}
        }
      })
    }
  }
  const window = {PreviewStreams:{
    index:e=>e, text:e=>e.toString(), small:e=>e,
    compressedObject:(_,id)=>'/Type/Page/Parent 5 0 R/Contents['+(id-1)+' 0 R]'
  }}
  const pdfjsLib = {getDocument:()=>({
    promise:Promise.resolve(documentOf(newPages,false)),
    destroy:async()=>{ disposed = true }
  })}
  const document = {createElement:()=>({getContext:()=>({
    data:new Uint8Array(40000).fill(255),
    getImageData(){ return {data:this.data,width:100,height:100} }
  })})}
  vm.runInNewContext(script,{window,pdfjsLib,document})
  const result = window.VoiceLogoProof.verify({doc:documentOf(oldPages,true),
    blob:new Blob(['pdf']),page:opts.page || 2,box:opts.box || [0,0,.5,.5],locate:opts.locate,signal:controller.signal})
  if (opts.cancel) controller.abort()
  return result.then(value=>({value,paints,disposed}))
}

test('one isolated image removal permits resource renumbering and paints only the target page',async()=>{
  const {value,paints,disposed} = await exercise(before,after)
  assert.ok(value.ok)
  assert.deepEqual(Array.from(value.box),[.05,.12,.16,.17])
  assert.deepEqual(paints,[2,2])
  assert.ok(disposed)
})

test('page changes, wrong targets, repeated headers and shifted text fail before rasterization',async()=>{
  for (const args of [
    [before,before], [before,after.slice(0,2)], [before,after,{page:1}],
    [[mark+words,mark+words], [words,words]],
    [before,[words,words.replace('490','491'),chart(24)]],
    [before,[words,words,chart(24).replace('50 cm','51 cm')]],
    [before,[words,words,chart(21)]]
  ]) {
    const {value,paints,disposed} = await exercise(...args)
    assert.ok(value.error)
    assert.deepEqual(paints,[])
    assert.ok(disposed)
  }
})

test('invisible or misplaced marks and cancelled checks cannot authorize the edit',async()=>{
  for (const opts of [{box:[.5,0,1,.5]},{blank:true},{cancel:true}]) {
    const {value} = await exercise(before,after,opts)
    assert.ok(value.error)
    assert.ok(!value.box)
  }
})

test('local position discovery finds a unique mark on another page and rejects multiple changes',async()=>{
  const {value,paints} = await exercise(before,after,{locate:true,page:3})
  assert.equal(value.page,2)
  assert.deepEqual(paints,[2,2])
  for (const trial of [before,[words,words,words],[words+words,words,chart(24)]]) {
    const result = await exercise(before,trial,{locate:true,page:3})
    assert.ok(result.value.error)
    assert.deepEqual(result.paints,[])
  }
})

test('a named page search measures centered content and still enforces the small-mark limit',async()=>{
  const opts={locate:true,box:[0,0,1,1],extent:[44,56]}
  const {value}=await exercise(before,after,opts)
  assert.deepEqual(Array.from(value.box),[.44,.12,.56,.17])
  for (const extra of [{blank:true},{extent:[12,85]}]) {
    const {value}=await exercise(before,after,{...opts,...extra})
    assert.match(value.error,/小标志/)
    assert.ok(!value.box)
  }
})
