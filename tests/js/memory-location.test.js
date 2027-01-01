'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const {runInNewContext} = require('node:vm')
const {readFileSync} = require('node:fs')
const script = readFileSync(require.resolve('../../frontend/js/memory-location'),'utf8')
const VoiceLocate = require('../../frontend/js/voice-locate')
const edition = 'a'.repeat(64)
const file = 'main.tex'
const source = {kind:'source',file,from:{line:0,ch:0},to:{line:0,ch:5}}
const pdf = {kind:'pdf',edition,page:1,box:[.1,.2,.8,.7]}
const record = {document_id:'opencoconut:'+'d'.repeat(32),quote:'hello',anchors:[source,pdf]}
const active = {...source,text:record.quote,revision:3}
const plain = value => JSON.parse(JSON.stringify(value))

function editor(text = 'hello world') {
  const marker = new Set()
  const layer = {contains:n=>n === node}
  const sheet = {
    dataset:{pageNumber:'1',state:'ready'},offsetWidth:500,offsetHeight:800,offsetTop:200,offsetLeft:0,
    classList:{add:k=>marker.add(k),remove:k=>marker.delete(k)},
    style:{setProperty(k,v){ this[k] = v },removeProperty(k){ delete this[k] }},
    getBoundingClientRect:()=>({left:60,top:20,width:500,height:800})
  }
  const node = {parentElement:{closest:()=>sheet}}
  const slot = {ready:true,layer,canvas:{dataset:{state:'ready',documentId:'12'}}}
  const pages = {children:[sheet],dataset:{documentId:'12'},clientWidth:600,clientHeight:600,
    scrollTo(x,y) { ctx.scroll = [x,y] }}
  const selection = {rangeCount:1,anchorNode:node,focusNode:node,toString:()=>record.quote,
    getRangeAt:()=>({getBoundingClientRect:()=>({left:110,right:460,top:180,bottom:580})})}
  const preview = {etag:'"'+edition+'"',active:new Map([[sheet,slot]]),
    doc:{numPages:1,async getPage(){return {getViewport:()=>({width:500,height:800})}}},
    schedule(){},layout(){}}
  const cm = {
    on(){},getOption:()=>false,getValue:()=>ctx.text,
    listSelections:()=>[{}],getCursor:side=>source[side],
    lineCount:()=>ctx.text.split('\n').length,getLine:n=>ctx.text.split('\n')[n],
    indexFromPos:({line,ch})=>ctx.text.split('\n').slice(0,line).reduce((n,s)=>n+s.length+1,0)+ch,
    posFromIndex(i) {
      const rows = ctx.text.slice(0,i).split('\n')
      return {line:rows.length-1,ch:rows.at(-1).length}
    },
    getRange:(a,b)=>ctx.text.slice(cm.indexFromPos(a),cm.indexFromPos(b)),
    setCursor:p=>{ctx.cursor=p},scrollIntoView(){},
    markText(a,b){ ctx.marked = cm.getRange(a,b); return {clear:()=>{ctx.marked=null}} }
  }
  const ctx = {
    project:{id:'d'.repeat(32),files:[file],main:file},file,revision:3,compiled:3,text,
    busy:false,pending:false,dirty:false,saving:false,cm,preview,selection,sheet,slot,marker,
    window:{VoiceLocate,getSelection:()=>selection,showPane:id=>{ctx.pane=id}},
    $:id=>id==='pages' ? pages : {hidden:true},
    setTimeout(){},clearTimeout(){},
    MutationObserver:class {constructor(cb){ctx.rebuilt=cb} observe(){} disconnect(){}}
  }
  runInNewContext(script,ctx)
  return Object.assign(ctx,ctx.window.MemoryLocation)
}

test('capture preserves only the quote, plain editor offsets and verified physical PDF geometry', () => {
  const c = editor()
  assert.deepEqual(plain(c.capture(active)),{quote:'hello',anchors:[source]})
  const selection = {...active,pdf:true}
  assert.deepEqual(plain(c.capture(selection)),{quote:'hello',anchors:[pdf,source]})
  c.project.files.push('appendix.tex')
  assert.deepEqual(plain(c.capture(selection).anchors),[pdf])
  assert.deepEqual(plain(editor('hello hello').capture(selection).anchors),[pdf])
  assert.deepEqual(plain(editor('% hello').capture({...selection,from:{line:0,ch:2},to:{line:0,ch:7}}).anchors),[pdf])
})

test('a stale or cross-page PDF selection cannot fall back to the open source', () => {
  for (const invalidate of [
    c=>{c.selection.focusNode = {}}, c=>{c.slot.canvas.dataset.documentId = '13'},
    c=>{c.preview.proof = {}}, c=>{c.sheet.dataset.instant = '1'}, c=>{c.preview.etag = null},
    c=>{c.selection.toString = ()=>'new'}, c=>{c.compiled = 2}, c=>{c.dirty = true}
  ]) {
    const c = editor()
    invalidate(c)
    assert.throws(()=>c.capture({...active,pdf:true}),/PDF|选区/)
  }
})

test('source capture checks the live selection and counts Unicode code points, not UTF-16 units', () => {
  const text = '🥥'.repeat(2000), c = editor(text)
  const target = {...active,text,to:{line:0,ch:text.length}}
  c.cm.getCursor = side=>target[side]
  assert.equal(c.capture(target).quote,text)
  assert.throws(()=>c.capture({...target,text:text+'a'}),/2,000/)
  assert.throws(()=>c.capture({...target,revision:2}),/变化/)
  c.cm.getCursor = ()=>target.from
  assert.throws(()=>c.capture(target),/变化/)
})

test('source jumps prefer the exact range, reanchor unique shifted text and never select it for editing', async () => {
  const c = editor('hello hello')
  await c.reveal(record,'source')
  assert.equal(c.marked,'hello')
  assert.deepEqual(plain(c.cursor),source.from)
  c.text = 'title\nA hello'
  assert.match(await c.reveal(record,'source'),/唯一/)
  assert.deepEqual(plain(c.cursor),{line:1,ch:2})
  c.text = 'title\nhello hello'
  await assert.rejects(c.reveal(record,'source'),/多次/)
  c.text = 'changed'
  await assert.rejects(c.reveal(record,'source'),/未找到/)
  assert.equal(c.text,'changed')
})

test('navigation never follows unrelated projects, unlisted files or pending edits across tabs', async () => {
  const c = editor()
  const path = 'chapters/results.tex', other = {...record,anchors:[{...source,file:path}]}
  await assert.rejects(c.reveal({...record,document_id:'other'},'source'),/所属/)
  await assert.rejects(c.reveal(other,'source'),/无效/)
  c.project.files.push(path)
  c.dirty = true
  await assert.rejects(c.reveal(other,'source'),/保存/)
  c.dirty = false
  c.load = async (owner,name,live) => {
    assert.ok(live())
    c.project = {...owner}
    assert.ok(!live())
  }
  await assert.rejects(c.reveal(other,'source'),/变化/)
  assert.equal(c.marked,undefined)
})

test('PDF highlights can be visual only and expire with the PDF generation', async () => {
  const c = editor()
  await c.reveal({...record,quote:'',anchors:[pdf]},'pdf')
  assert.equal(c.pane,'previewPane')
  assert.ok(c.marker.has('memory-target'))
  assert.ok(c.sheet.style['--memory-region'])
  assert.equal(c.scroll[1],260)
  c.rebuilt()
  assert.equal(c.marker.size,0)
  assert.equal(c.sheet.style['--memory-region'],undefined)
})

test('no PDF navigation to an invalid rectangle or an outdated version, including during async load', async () => {
  const c = editor()
  for (const overrides of [{page:2},{box:[0,.8,1,.3]},{edition:'b'.repeat(64)},{box:[0,0,2,1]}])
    await assert.rejects(c.reveal({...record,anchors:[{...pdf,...overrides}]},'pdf'),/PDF/)
  c.preview.doc.getPage = async () => { c.preview.etag = '"'+ 'f'.repeat(64)+'"'; return {} }
  await assert.rejects(c.reveal(record,'pdf'),/PDF/)
  assert.equal(c.scroll,undefined)
  assert.equal(c.marker.size,0)
})
