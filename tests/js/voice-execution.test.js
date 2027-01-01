'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const {create,previewReady} = require('../../frontend/js/voice-execution')

function editor() {
  const scope = {owner:{},file:'private.tex',session:{secret:'token'},revision:1}
  const events = []
  let text = 'Secret X.'
  const state = {scope, events, write(value) { text = value; scope.revision++ },
    result:{pages:93,visible:true}}
  const execution = create({
    snapshot:() => scope,
    source:() => text,
    output:() => state.result,
    onChange:event => events.push(event)
  })
  return {...execution,state}
}
const patch = {start:7,before:'X',after:'Y'}
const noop = () => {}
test('a receipt requires exact source replacement and a separate full build',async()=>{
  const ledger = editor(), {state} = ledger
  const t = ledger.begin()
  assert.equal(ledger.replace(t,patch,()=>assert.fail()),false)
  assert.equal(ledger.review(t),true)
  assert.equal(ledger.replace(t,patch,()=>state.write('Secret Y.')),true)
  assert.equal(ledger.status().sourceVerified,true)
  assert.equal(ledger.status().pdfVerified,undefined)
  assert.equal(ledger.replace(t,patch,()=>assert.fail()),false)
  const result = await ledger.compile(t,noop)
  assert.deepEqual(result,{id:1,operation:'edit',revision:2,stage:'verified',
    sourceVerified:true,pdfVerified:true,pages:93,visible:true})
  assert.deepEqual(state.events.map(x=>x.stage),['preparing','review','applying','applied','building','verified'])
  assert.ok(state.events.every(Object.isFrozen))
  assert.doesNotMatch(JSON.stringify(state.events),/Secret|private|token/)
  assert.equal((await ledger.compile(t,()=>assert.fail())).stage,'stale')
})
test('a rejected or transformed write cannot advance a plan or its history',async()=>{
  for (const [where,write] of [[3,()=>assert.fail()],[7,noop],[7,s=>s.write('Omitted Y.')],[7,s=>s.write('Secret Z.')]]) {
    const ledger = editor(), t = ledger.begin('undo')
    assert.equal(ledger.replace(t,{...patch,start:where},()=>write(ledger.state)),false)
    assert.equal(ledger.status().stage,'failed')
    assert.equal((await ledger.compile(t,()=>assert.fail())).stage,'stale')
  }
})
test('undo and redo are checked against the changed range before any PDF claim',async()=>{
  const ledger = editor()
  const t = ledger.begin('undo')
  assert.equal(ledger.replace(t,patch,()=>ledger.state.write('Secret Y.')),true)
  ledger.state.result = null
  const failed = await ledger.compile(t,noop)
  assert.equal(failed.sourceVerified,true)
  assert.equal(failed.stage,'failed')
  assert.equal(failed.reason,'compile')
  assert.equal(failed.pdfVerified,undefined)
  const redo = ledger.begin('redo')
  assert.ok(ledger.replace(redo,{start:7,before:'Y',after:'X'},()=>ledger.state.write('Secret X.')))
  ledger.state.result = {pages:1,visible:false}
  const verified = await ledger.compile(redo,noop)
  assert.equal(verified.pdfVerified,true)
  assert.equal(verified.visible,false)
})
test('a restore verifies the actual file against its local history preview',async()=>{
  for (const contents of ['Original','Other']) {
    const ledger = editor(), t = ledger.begin('restore')
    ledger.review(t)
    const label = await ledger.restore(t,()=>{ ledger.state.write(contents); return 'restored' },s=>s==='Original')
    assert.equal(label,contents==='Original' ? 'restored' : undefined)
    assert.equal(ledger.status().stage,contents==='Original' ? 'applied' : 'failed')
  }
})
test('stage evidence cannot outlive a switch, interruption or superseding revision',async()=>{
  for (const change of [{owner:{}},{session:{}},{file:'next.tex'},{revision:2}]) {
    const ledger = editor(), t = ledger.begin()
    ledger.review(t)
    Object.assign(ledger.state.scope,change)
    assert.equal(ledger.status(),undefined)
    assert.equal(ledger.replace(t,patch,()=>assert.fail()),false)
  }
  const ledger = editor(), t = ledger.begin()
  ledger.cancel(t)
  assert.equal(ledger.status().stage,'cancelled')
  assert.equal(ledger.review(t),false)
  const running = ledger.begin('compile')
  let release
  const finished = ledger.compile(running,()=>new Promise(resolve=>{ release=resolve }))
  ledger.reset()
  release()
  assert.equal((await finished).stage,'stale')
  assert.equal(ledger.status(),undefined)
})
test('only a checked mark may rebind to a different source file before review',()=>{
  const ledger = editor(), logo = ledger.begin()
  ledger.state.scope.file = 'publisher.cls'
  assert.equal(ledger.review(logo,true),true)
  ledger.state.scope.file = 'other.cls'
  assert.equal(ledger.replace(logo,patch,()=>assert.fail()),false)
})
test('a new source revision while compiling prevents success on the previous revision',async()=>{
  const ledger = editor(), t = ledger.begin('compile')
  const result = await ledger.compile(t,()=>{ ledger.state.scope.revision++ })
  assert.equal(result.stage,'stale')
  assert.ok(!ledger.state.events.some(x=>x.pdfVerified))
  const next = ledger.begin('compile')
  ledger.state.result = {renderError:true}
  assert.equal((await ledger.compile(next,noop)).reason,'render')
})
test('proof, fallback and old edition pixels never satisfy visible PDF verification',async t=>{
  let observer
  const Previous = globalThis.MutationObserver
  globalThis.MutationObserver = class {
    constructor(cb) { observer=cb }
    observe() {}
    disconnect() { observer=null }
  }
  t.after(()=>{
    if (Previous) globalThis.MutationObserver = Previous
    else delete globalThis.MutationObserver
  })
  const canvas = {dataset:{documentId:'old',renderId:'2'}}
  const sheet = {dataset:{state:'fallback'},querySelector:()=>canvas}
  const root = {clientWidth:600,clientHeight:800,dataset:{documentId:'new',renderId:'2'},
    children:[sheet],addEventListener:noop,removeEventListener:noop}
  const view = {doc:{numPages:3},root,proofPage:()=>1}
  const result = previewReady(view,()=>true)
  sheet.dataset.state = 'ready'
  observer()
  canvas.dataset.documentId = 'new'
  view.proof = {}
  observer()
  view.proof = null
  observer()
  assert.deepEqual(await result,{pages:3,visible:true})
  assert.equal(observer,null)
  view.proof = {}
  const cancelled = previewReady(view,()=>true)
  root.dataset.documentId = 'changed'
  observer()
  assert.equal(await cancelled,null)
  view.proof = null
  view.proofPage = () => 0
  root.clientWidth = 0
  assert.deepEqual(await previewReady(view,()=>true),{pages:3,visible:false})
})
test('reconnecting never grants speech authority over a surviving manual diff',()=>{
  const ledger = editor(), ticket = ledger.begin()
  ledger.review(ticket)
  assert.equal(ledger.replace({...ticket},patch,()=>assert.fail()),false)
  ledger.reset()
  ledger.state.scope.session = null
  assert.equal(ledger.replace(ticket,patch,()=>assert.fail()),false)
  const manual = ledger.manual(ticket)
  assert.notEqual(manual,ticket)
  assert.equal(ledger.manual(ticket),undefined)
  assert.equal(ledger.replace(manual,patch,()=>ledger.state.write('Secret Y.')),true)
})
test('a failed preflight, an empty edit and a mismatched restore cannot be promoted',async()=>{
  const ledger = editor(), trial = ledger.begin()
  ledger.failed(trial)
  ledger.cancel(trial)
  assert.equal(ledger.status().reason,'preflight')
  assert.equal(ledger.review(trial),false)
  const edit = ledger.begin()
  ledger.review(edit)
  assert.equal(await ledger.restore(edit,()=>assert.fail(),()=>true),undefined)
  assert.equal(ledger.replace(edit,{...patch,after:'X'},()=>assert.fail()),false)
  assert.equal(ledger.review(ledger.begin('undo')),false)
})
test('compile and show requires the requested sheet to be visible in the new edition',()=>{
  const canvas = {dataset:{documentId:'current',renderId:'2'}}
  const sheet = {dataset:{state:'ready'},offsetTop:500,offsetHeight:400,querySelector:()=>canvas}
  const root = {clientHeight:300,scrollTop:0,dataset:canvas.dataset,children:[{},sheet]}
  const view = {doc:{numPages:2},root,proofPage:()=>1}
  assert.equal(previewReady(view,()=>true,2).renderError,true)
  assert.equal(previewReady(view,()=>true,3).renderError,true)
  root.scrollTop = 500
  assert.deepEqual(previewReady(view,()=>true,2),{pages:2,visible:true})
})
