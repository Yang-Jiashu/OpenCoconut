'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const vm = require('node:vm')
const {join} = require('node:path')
const {readFileSync} = require('node:fs')
const VoiceDocuments = require('../../frontend/js/voice-documents')
const VoiceLocate = require('../../frontend/js/voice-locate')
const VoiceFigures = require('../../frontend/js/voice-figures')
const script = readFileSync(join(__dirname,'../../frontend/js/voice-pdf-selection.js'),'utf8')
const words = '模型结果 were stable.'
const passage = {page:2,text:words,box:[.1,.2,.7,.3]}
const paper = body => '\\documentclass{article}\n\\begin{document}\n'+body+'\n\\end{document}'

function fixture() {
  const disk = {'main.tex':paper('\\input{section}'),'draft.tex':words,
    'section.tex':'% '+words+'\r\n🥥   前言   模型结果\r\n  were   stable. Next.'}
  const reads = [], changes = [], versions = {}, handlers = {}
  const on = (name,callback) => { handlers[name] = callback }
  const rect = {left:20,top:50,width:500,height:800,right:520,bottom:850}
  const sheet = {dataset:{state:'ready',pageNumber:'1'},getBoundingClientRect:()=>rect}
  const word = {parentElement:{closest:()=>sheet}}
  const slot = {ready:true,layer:{contains:n=>n===word},
    canvas:{dataset:{state:'ready',documentId:'7'}}}
  const pages = {dataset:{documentId:'7'},children:[sheet],contains:n=>n===word,
    getBoundingClientRect:()=>({left:5,top:0,right:600,bottom:400}),addEventListener:on}
  const preview = {doc:{numPages:3},sync:'token',active:new Map([[sheet,slot]])}
  const window = {VoiceLocate,VoiceFigures,addEventListener:on,getSelection:()=>ctx.selection,
    sourceMapForBuild:async()=>ctx.map}
  const ctx = {preview,window,file:'main.tex',revision:1,compiled:1,dirty:false,busy:false,pending:false,
    project:{main:'main.tex',files:Object.keys(disk)},map:{'section.tex':[[2,1,70,130],[3,2,40,80]]},
    $:name=>name==='pages' ? pages : {hidden:true},cm:{on,getOption:()=>false},
    document:{addEventListener:on},MutationObserver:class {
      constructor(fn) { handlers.redraw = fn }
      observe(){}
    }}
  const documents = VoiceDocuments.create({
    editor:()=>disk[ctx.file],
    read:async (_,path)=>{ reads.push(path); return disk[path] },
    stamps:async (_,paths)=>Object.fromEntries(paths.map(path=>[path,versions[path] || 'v1']))
  })
  vm.runInNewContext(script,ctx)
  const api = window.VoicePDFSelection.create({documents,changed:value=>changes.push(value)})
  function select(text=words,opts={}) {
    ctx.selection = {rangeCount:1,anchorNode:word,focusNode:word,toString:()=>text,
      getRangeAt:()=>({getBoundingClientRect:()=>({left:70,top:210,right:370,bottom:290})}),...opts}
    handlers.selectionchange()
    return api.get()
  }
  return {ctx,api,slot,preview,rect,sheet,select,handlers,disk,changes,reads,versions}
}

test('keep only a page-relative selection across native collapse and a same-edition repaint',()=>{
  const w = fixture()
  const selected = w.select('  '+words+'  ')
  assert.equal(selected.page,1)
  assert.equal(selected.text,words)
  assert.deepEqual([...selected.box],[.1,.2,.7,.3])
  assert.equal(w.select(),selected)
  w.preview.active.clear()
  w.select('',{isCollapsed:true})
  assert.equal(w.api.get(),selected)
  assert.deepEqual(w.changes,[selected])
  assert.deepEqual(w.reads,[])
  w.handlers.cursorActivity()
  assert.equal(w.api.get(),null)
  assert.deepEqual(w.changes,[selected,null])
})

test('commit the final drag selection without causing a panel update per word',()=>{
  const w = fixture()
  w.handlers.mousedown({button:0})
  w.select('模型')
  w.select('模型结果')
  w.select()
  assert.deepEqual(w.changes,[])
  w.handlers.mouseup()
  assert.equal(w.changes.length,1)
  assert.equal(w.api.get().text,words)
})

test('expire on navigation, edit, build, new gestures, or scrolling the sheet out of view',()=>{
  for (const change of [
    w=>w.handlers.focus(), w=>w.handlers.change(), w=>w.handlers.mousedown({button:0}), w=>w.api.clear(),
    w=>{ w.rect.top=430; w.handlers.scroll(); w.rect.top=50 },
    w=>{ w.rect.top=-.35*w.rect.height; w.handlers.scroll(); w.rect.top=50 },
    w=>{ w.preview.doc={numPages:3}; w.handlers.redraw() }, w=>w.preview.sync='new',
    w=>w.ctx.revision++, w=>w.ctx.project={...w.ctx.project}, w=>w.ctx.file='draft.tex'
  ]) {
    const w = fixture()
    assert.ok(w.select())
    change(w)
    assert.equal(w.api.get(),null)
    assert.equal(w.changes.at(-1),null)
  }
})

test('reject cross-page and multi-range selections, proofs, stale canvases, and oversized text',()=>{
  const w = fixture()
  for (const options of [{focusNode:{}},{rangeCount:2}]) {
    assert.ok(w.select())
    assert.equal(w.select(words,options),null)
  }
  assert.equal(w.select('x'.repeat(6001)),null)
  for (const change of [
    v=>v.slot.canvas.dataset.documentId='6', v=>v.sheet.dataset.state='fallback',
    v=>v.sheet.dataset.instant='', v=>v.preview.proof={}, v=>v.ctx.busy=true, v=>v.ctx.dirty=true
  ]) {
    const v = fixture()
    change(v)
    assert.equal(v.select(),null)
  }
})

test('unique reachable prose maps normalized whitespace back to LF UTF-16 offsets with a deferred check',async()=>{
  const w = fixture()
  w.select()
  const result = await w.api.resolve()
  assert.equal(result.path,'section.tex')
  assert.equal(result.text,w.disk['section.tex'].replace(/\r\n/g,'\n'))
  assert.equal(result.start,result.text.lastIndexOf('模型结果'))
  assert.equal(result.text.slice(result.start,result.end),'模型结果\n  were   stable.')
  assert.deepEqual(w.reads,['section.tex'])
  assert.equal(await result.verify(),true)
  w.versions['section.tex']='v2'
  assert.equal(await result.verify(),false)
})

test('a build without SyncTeX still permits a single exact match in the document body',async()=>{
  const w = fixture()
  w.preview.sync=null
  w.disk['main.tex']=paper('\\begin{abstract}\n'+words+'\n\\end{abstract}')
  w.select()
  const result = await w.api.resolve()
  assert.equal(result.path,'main.tex')
  assert.equal(result.text.slice(result.start,result.end),words)
  assert.deepEqual(w.reads,[])
})

test('require a matching source line when a map exists and recheck the input after reading it',async()=>{
  const w = fixture()
  w.select()
  w.ctx.map['section.tex']=[[1,1,70,130]]
  assert.ok((await w.api.resolve()).error)
  w.ctx.window.sourceMapForBuild=async()=>{
    w.versions['section.tex']='replaced'
    return {'section.tex':[[2,1,70,130]]}
  }
  assert.ok((await w.api.resolve()).error)
})

test('allow an independently located, off-screen passage without changing the interactive selection',async()=>{
  const w = fixture()
  assert.match((await w.api.resolve(undefined,{...passage,whole:true})).error,/边界/)
  assert.equal(w.api.get(),null)
  const result = await w.api.resolve(undefined,passage)
  assert.equal(result.path,'section.tex')
  assert.equal(await result.verify(),true)
  assert.deepEqual(w.changes,[])
  const previous = w.select('other selection')
  assert.equal(await result.verify(),true)
  for (const page of [0,3,4]) assert.ok((await w.api.resolve(undefined,{...passage,page})).error)
  assert.equal(w.api.get(),previous)
  w.preview.doc={numPages:3}
  assert.equal(await result.verify(),false)
})

test('never guess between duplicates, inactive text, commands, math, or incomplete project scans',async()=>{
  for (const body of [
    words+' '+words,'\\emph{'+words+'}','\\newcommand{\\name}{'+words+'}',
    '\\iffalse '+words+'\\fi','% '+words,'\\verb|'+words+'|',
    '\\begin{equation}'+words+'\\end{equation}','$'+words+'$',
    '\\endinput '+words,words.replace(' were','\n\nwere'),words+'\\input{missing}',
    words.replace(' were',' % private note\nwere')
  ]) {
    const w = fixture()
    w.preview.sync=null
    w.disk['main.tex']=paper(body)
    w.select()
    assert.ok((await w.api.resolve()).error,body)
  }
  const w = fixture()
  w.disk['main.tex']=paper(words+' \\input{section}')
  w.select()
  assert.match((await w.api.resolve()).error,/多次/)
})

test('late lookups cannot survive cancellation, a replacement selection, or another build',async()=>{
  for (const viaPassage of [true,false]) {
    for (const change of [w=>w.ctx.revision++, w=>w.preview.sync='other',(_,ctrl)=>ctrl.abort()]) {
      const w = fixture(), ctrl = new AbortController()
      w.select()
      const pending = w.api.resolve(ctrl.signal,viaPassage ? passage : undefined)
      change(w,ctrl)
      assert.ok((await pending).error)
    }
  }
  const w = fixture()
  w.select()
  const hit = await w.api.resolve()
  w.select('other')
  assert.equal(await hit.verify(),false)
})
