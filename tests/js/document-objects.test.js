'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const {create,follow,accepts} = require('../../frontend/js/document-objects')
const {resolve} = require('../../frontend/js/voice-pdf-index')
const {bind,describe} = require('../../frontend/js/document-address')
const {parse} = require('../../frontend/js/voice-document-query')
const edition = 'pdf-a'
const box = [.2,.23,.55,.28]
const target = document=>({ask:'document',document,page:document.page})
const request = (context,q)=>follow(q,context)?.target.document
const item = (kind,ordinal,number)=>({kind,ordinal,page:15,number,box})
function pdf() {
  return {numPages:3,async getPage(page) {
    return {
      getViewport:()=>({width:600,height:800,convertToViewportPoint:(x,y)=>[x,800-y]}),
      getTextContent:async()=>({items:page===1 ? [
        {str:'Source',transform:[10,0,0,10,60,700],height:10,width:60},
        {str:'Website',transform:[10,0,0,10,60,680],height:10,width:60},
        {str:'Source [1].',transform:[10,0,0,10,60,600],height:10,width:60}
      ] : page===3 ? [{str:'Doe et al.',transform:[10,0,0,10,60,420],height:10,width:60}] : []}),
      getAnnotations:async()=>page===1 ? [
        {subtype:'Link',rect:[60,700,120,710],url:'https://example.org/source'},
        {subtype:'Link',rect:[60,680,120,690],url:'https://example.org/secret'},
        {subtype:'Link',rect:[100,600,110,610],dest:'cite.one'}
      ] : []
    }
  },async getDestination(name){return name==='cite.one' ? [2,{name:'XYZ'},60,430,null] : null}}
}

test('an address must come from the same PDF, query, ordinal and verified sheet', async()=>{
  const doc = pdf()
  const query = parse('第一页里边的 Website 链接')
  const hit = await resolve({doc,target:query})
  assert.ok(accepts(target(query),hit,doc))
  assert.equal(accepts(target(query),hit,pdf()),false)
  for (const change of [{query:'code'},{ordinal:2},{kind:'text'},{page:3}])
    assert.equal(accepts(target({...query,...change}),hit,doc),false)
  assert.equal(accepts(target(query),{...hit},doc),false)
  assert.equal(accepts(target(query),{page:1,basis:'page',box:[0,0,1,1]},doc),false)
  hit.box[0] += .01
  assert.equal(accepts(target(query),hit,doc),false)
  assert.ok((await resolve({doc,target:parse('定位第二页的研究背景')})).error)
})

test('ambiguous choices are resolved in their original edition, then the chosen link is addressable', async()=>{
  const graph = create(), doc = pdf()
  const query = parse('定位第一页的链接')
  const pending = graph.remember(edition,target(query),await resolve({doc,target:query}))
  assert.ok(pending)
  const choice = request(pending,'第二个')
  assert.deepEqual(choice,{kind:'link',page:1,query:'',ordinal:2})
  const hit = await resolve({doc,target:choice})
  const location = bind(edition,target(choice),hit)
  assert.ok(accepts(target(choice),hit,doc))
  const selected = graph.remember(edition,target(choice),{page:1,location,detail:hit.url})
  for (const phrase of ['刚才那个链接是什么','这个网址是什么','它在哪一页','那个链接呢','它是什么'])
    assert.deepEqual(request(selected,phrase),choice,phrase)
  assert.equal(request(selected,'上一个链接').ordinal,1)
  assert.equal(request(selected,'第一个').ordinal,1)
  assert.doesNotMatch(JSON.stringify(selected),/secret|example|http/)
  assert.equal(follow('第二个',{...pending}),null)
  graph.clear()
  assert.equal(follow('第二个',pending),null)
  assert.equal(follow('那个链接呢',selected),null)
})

test('named link and field follow-ups retain the filter and physical page after a current-page request', async()=>{
  const graph = create(),doc = pdf(), selector = parse('本页Website链接')
  const current = {...target(selector),page:1,currentPage:true}
  const hit = await resolve({doc,target:{...selector,page:1}})
  const location = bind(edition,current,hit)
  const prior = graph.remember(edition,current,{page:1,location})
  assert.deepEqual(request(prior,'刚才那个链接是什么'),{kind:'link',page:1,query:'website'})
  assert.deepEqual(request(prior,'上一个链接'),{kind:'link',page:1,query:'',ordinal:1})
  const field = parse('定位第三页日期')
  const date = graph.remember(edition,target(field),{page:3,location:bind(edition,target(field),{page:3,basis:'text',box})})
  assert.deepEqual(request(date,'刚才的日期是什么'),field)
  assert.equal(follow('刚才的日期是什么',prior),null)
})

test('relative bibliography pages keep the collection while explicit PDF navigation wins', ()=>{
  const graph = create(), b = parse('跳到引用的第一页')
  const prior = graph.remember(edition,target(b),{page:76,location:bind(edition,target(b),{page:76,basis:'heading',box})})
  for (const phrase of ['那第二页呢','下一页','第二页呢','what about the second page?'])
    assert.deepEqual(request(prior,phrase),{kind:'bibliography',ordinal:2},phrase)
  assert.ok(follow('上一页',prior).target.error)
  for (const phrase of ['另一个链接','跳到第一页','定位到第二页','翻到 PDF 第二页','第一页','删掉它','不要翻页','确认','回退'])
    assert.equal(follow(phrase,prior),null,phrase)
})

test('a citation entry retains a verifiable edge to its marker, without copying the target URL', async()=>{
  const graph = create(), doc = pdf(), d = parse('第一页第一个引用')
  const marker = await resolve({doc,target:d})
  const prior = graph.remember(edition,target(d),{page:1,location:bind(edition,target(d),marker)})
  const entry = request(prior,'跳到它对应的文末条目')
  assert.deepEqual(entry,{kind:'citationEntry',page:1,ordinal:1})
  const hit = await resolve({doc,target:entry})
  assert.equal(hit.page,3)
  assert.ok(accepts(target(entry),hit,doc))
  const location = bind(edition,target(entry),hit)
  assert.equal(location.origin.page,1)
  assert.match(describe(location),/PDF 第 3 页.*第 1 页/)
  assert.equal(bind(edition,target(entry),{...hit,origin:{...hit.origin,page:2}}),null)
  const back = graph.remember(edition,target(entry),{page:3,location})
  assert.deepEqual(request(back,'回到正文引用处'),d)
  assert.equal(follow('删除它',back),null)
})

test('page-local figures and tables share one read-only ordinal context', ()=>{
  const graph = create()
  const t = {ask:'items',page:15,items:[{kind:'figure',ordinal:1}]}
  const prior = graph.remember(edition,t,{page:15,items:[item('figure',1,7)]})
  for (const [q,kind,ordinal] of [['那第一个表呢','table',1],['刚才那张图讲了什么','figure',1],
    ['下一张图','figure',2],['第二个','figure',2],['它讲了什么','figure',1]]) {
    assert.deepEqual(follow(q,prior)?.target,{ask:'items',page:15,items:[{kind,ordinal}]},q)
  }
  assert.ok(follow('这个表呢',prior).target.error)
  assert.equal(follow('图7源码在哪里',prior),null)
  assert.equal(follow('删除这个图',prior),null)
  assert.equal(graph.remember(edition,t,{page:15,items:[item('table',1,7)]}),null)
})

test('source links are edition-specific and never contain text or unverified editing permissions', ()=>{
  const graph = create()
  const t = {ask:'visual',figure:3,page:1}
  const location = bind(edition,t,{page:1,box,objectBox:box,figure:3,basis:'graphic'})
  const prior = graph.remember(edition,t,{location,page:1})
  assert.equal(prior.figure,3)
  assert.equal(graph.associate(location,{path:'../etc/main.tex',line:7}),false)
  assert.ok(graph.associate(location,{path:'section/fig.tex',line:7,text:'private',canEdit:true}))
  assert.deepEqual(graph.source(location),{path:'section/fig.tex',line:7})
  assert.equal(graph.source({...location,edition:'pdf-b'}),null)
  assert.equal(graph.remember('pdf-b',t,{location,page:1}),null)
  assert.equal(graph.source(location),null)
})

test('the speech, text and tool routers replay a verified selector, preserving ambiguity across an interruption', async()=>{
  const intent = require('../../frontend/js/voice-intent')
  const graph = create(), doc = pdf()
  const initial = intent.heard('定位第一页的链接')
  const pending = graph.remember(edition,initial.target,await resolve({doc,target:initial.target.document}))
  const selected = intent.heard('第二个','',pending)
  const hit = await resolve({doc,target:selected.target.document})
  const verified = graph.remember(edition,selected.target,{page:1,location:bind(edition,selected.target,hit)})
  // A provider guess may reuse the same rectangle with another selector
  // before the complete transcript reaches the local reader.
  const alternate = intent.heard('第一页的 Website 链接')
  const alternateHit = await resolve({doc,target:alternate.target.document})
  assert.ok(accepts(alternate.target,alternateHit,doc))
  assert.deepEqual(alternateHit.box,hit.box)
  assert.ok(graph.remember(edition,alternate.target,{page:1,location:bind(edition,alternate.target,alternateHit)}))
  for (const q of ['刚才那个链接是什么','这个网址是什么','What was that link?']) {
    assert.deepEqual(intent.heard(q,'',verified).target.document,selected.target.document,q)
    assert.deepEqual(intent.resolveQuestion('当前位置',q,verified).target.document,selected.target.document,q)
  }
  for (const q of ['先不要删除它','直接删掉它','不要找了','把那个链接改成abc','别打开网站','确认','回退','下一处并撤销'])
    assert.equal(follow(q,verified),null,q)
  graph.clear()
  graph.remember(edition,selected.target,{page:1,location:bind(edition,selected.target,hit)})
  assert.equal(follow('刚才那个链接是什么',verified),null)
})

test('a partial mixed result never renumbers candidates or fabricates a source link',()=>{
  const graph = create(), f = item('figure',1,8), t = item('table',1,5)
  const prior = graph.remember(edition,{ask:'items',page:15,items:[f,t]},{page:15,items:[t]})
  assert.deepEqual(follow('第二个',prior).target.items,[{kind:'table',ordinal:1}])
  assert.deepEqual(follow('第一个',prior).target.items,[{kind:'figure',ordinal:1}])
  const fromSource = graph.remember(edition,{ask:'source',page:15,figure:8},
    {page:15,box,figure:8,source:{path:'vision/fig.tex',line:20,text:'private'}})
  assert.deepEqual(graph.source(fromSource),{path:'vision/fig.tex',line:20})
  assert.doesNotMatch(JSON.stringify(fromSource),/private|vision/)
  graph.clear()
  assert.equal(graph.source(fromSource),null)
})
