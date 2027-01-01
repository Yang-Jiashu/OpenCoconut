'use strict'
const {test} = require('node:test')
const assert = require('node:assert/strict')
const {resolve} = require('../../frontend/js/voice-pdf-index')
const {passage} = require('../../frontend/js/voice-pdf')

const view = {width:600,height:800,convertToViewportPoint:(x,y)=>[x-10,825-y]}
const run = (str,x,y,width=120) => ({str,width,height:10,transform:[10,0,0,10,10+x,825-y]})
const note = (x,y,value) => ({subtype:'Link',rect:[x+10,825-y,x+70,835-y],...value})
function document(pages) {
  const reads = [], annotations = []
  return {numPages:pages.length,reads,annotations,async getPage(n) {
    const {items=[],links=[]} = pages[n-1]
    return {getViewport:()=>view,async getTextContent() {reads.push(n); return {items}},
      async getAnnotations() {annotations.push(n); return links}}
  }}
}
const find = (doc,target) => resolve({doc,target})

test('labels select the external link rectangle on the requested page, preserving viewport offsets',async()=>{
  const doc = document([{items:[run('Website: https://old.example/',50,170,240)]},{
    items:[run('Code',70,80),run('Website:',70,170,48),run('https://lab.example/',123,170)],
    links:[note(123,170,{url:'https://lab.example/'}),note(70,80,{url:'https://code.example/'}),
      note(70,100,{dest:'section.1'})]}])
  const target = {kind:'link',page:2,query:'website'}
  const hit = await find(doc,target)
  assert.equal(hit.url,'https://lab.example/')
  assert.deepEqual(hit.box,[123/600,160/800,183/600,170/800])
  hit.box.fill(0)
  assert.equal((await find(doc,target)).box[0],123/600)
  assert.ok((await find(doc,{...target,query:''})).error)
  assert.equal((await find(doc,{kind:'link',page:2,ordinal:1})).url,'https://code.example/')
  assert.ok((await find(doc,{...target,query:'missing'})).error)
  await passage({doc,page:2})
  assert.deepEqual(doc.reads,[2])
  assert.deepEqual(doc.annotations,[2])
})

test('literal website addresses are usable without annotations, and actions or unsafe URLs are excluded',async()=>{
  const links = ['javascript:open()','file:///tmp/local','data:text/plain,x','https://a:b@some.example/',
    '//example.org','http://test.example/\nxx'].map((url,i)=>note(50,20+i*20,{url}))
  links.push(note(50,220,{unsafeUrl:'https://unsafe.example/'}))
  const doc = document([{items:[run('Website: https://docs.example/path',80,350,210)],links},{links}])
  const hit = await find(doc,{kind:'link',query:'website',page:1})
  assert.equal(hit.basis,'text')
  assert.equal(hit.url,'https://docs.example/path')
  assert.ok((await find(doc,{kind:'link',page:2})).error)
})

test('a text anchor stays on its page, uses one layout and requires a unique line or ordinal',async()=>{
  const doc = document([{items:[run('Date:',70,110,32),run('Jan 8, 2025',106,110),
    run('The model size',70,155),run('The model comparison',70,310)]},{}])
  const target = {kind:'text',page:1,query:'The MODEL'}
  assert.match((await find(doc,{...target,field:true,query:'日期'})).text,/Jan 8/)
  assert.ok((await find(doc,target)).error)
  assert.equal((await find(doc,{...target,ordinal:2})).text,'The model comparison')
  assert.ok((await find(doc,{...target,ordinal:3})).error)
  assert.ok((await find(doc,{...target,field:true,query:'作者'})).error)
  assert.deepEqual(doc.reads,[1])
  assert.deepEqual(doc.annotations,[])
  assert.ok((await find(doc,{...target,page:2})).error)
})

test('bibliography deduplicates named destinations and verifies the first heading without scanning body pages',async()=>{
  const pages = Array.from({length:93},()=>({}))
  pages[0].items = [run('Contents',30,30),run('References',30,80)]
  pages[75].items = [run('References',30,90),run('First reference',30,120)]
  pages[76].items = [run('Other reference',30,100)]
  const doc = document(pages)
  const lookups = []
  doc.getPageIndex = async ({num})=>{lookups.push(num);return num===7?76:75}
  doc.getDestinations = async ()=>({
    'cite.alpha':[{num:7}],'cite.beta':[{num:7}],'cite.zeta':[{num:68}],'table.caption.1':[0]
  })
  const target = {kind:'bibliography'}
  const first = await find(doc,target)
  assert.equal(first.page,76)
  assert.equal(first.basis,'heading')
  first.box[0]=1
  assert.equal((await find(doc,target)).box[0],30/600)
  assert.equal((await find(doc,{...target,ordinal:2})).page,77)
  assert.ok((await find(doc,{...target,ordinal:3})).error)
  assert.deepEqual(lookups,[7,68])
  assert.deepEqual(doc.reads,[76,77])
  assert.deepEqual(doc.annotations,[])
})

test('read the bookmark if present, otherwise reject prose and table-of-contents lookalikes',async()=>{
  const doc = document([{items:[run('Contents',50,100),run('References',50,240)]},
    {items:[run('References are discussed below.',50,130)]},{items:[run('8 参考文献',75,150)]}])
  const target = {kind:'bibliography'}
  assert.equal((await find(doc,target)).page,3)
  const outline = document([{}, {items:[run('Works Cited',40,90)]}])
  outline.getOutline = async ()=>[{title:'Works cited',dest:'section.12'}]
  outline.getDestination = async name=>name==='section.12'?[1]:null
  assert.equal((await find(outline,target)).page,2)
  assert.deepEqual(outline.reads,[2])
  assert.ok((await find(document([{items:[run('See the references.',45,88)]}]),target)).error)
})

test('first body citation is independent of bibliography start and the cited entry',async()=>{
  const doc = document([{items:[run('See Table 1',70,170),run('Research (Doe et al., 2022).',80,210,230)],
    links:[note(120,170,{dest:'table.caption.1'}),note(149,210,{dest:'cite.doe'})]},
    {items:[run('References',50,100)]},{items:[run('Previous entry.',65,90),run('Doe, J. A title.',65,115)]}])
  doc.getDestination = async key=>key==='cite.doe'?[2,{name:'XYZ'},60,720,null]:null
  const body = await find(doc,{kind:'citation'})
  assert.equal(body.page,1)
  assert.match(body.text,/Doe/)
  assert.equal(body.box[0],149/600)
  assert.equal(body.dest,undefined)
  assert.deepEqual(doc.reads,[1])
  const cited = await find(doc,{kind:'citationEntry'})
  assert.equal(cited.page,3)
  assert.match(cited.text,/^Doe/)
  assert.deepEqual(doc.reads,[1,3])
  const plain = document([{items:[run('As shown in [12].',65,90)]}])
  assert.equal((await find(plain,{kind:'citation'})).page,1)
  assert.ok((await find(plain,{kind:'citationEntry'})).error)
  const none = document([{items:[run('References',65,80),run('[1] Doe et al. 2023',65,130)]}])
  assert.ok((await find(none,{kind:'citation'})).error)
})

test('invalid addresses and interrupted scans never jump to a substitute page or poison the next query',async()=>{
  const doc = document([{}, {}, {items:[run('Bibliography',60,88)]}])
  for (const page of [0,4,-1,1.2,'2',undefined]) assert.ok((await find(doc,{kind:'link',page})).error)
  assert.deepEqual(doc.reads,[])
  const target = {kind:'bibliography'}
  const dead = await resolve({doc,target,active:()=>!doc.reads.length})
  assert.ok(dead.error)
  assert.deepEqual(doc.reads,[1])
  assert.equal((await find(doc,target)).page,3)
})

test('publication dates and code are not plain citations, and a PDF title must occur on the requested page',async()=>{
  const doc = document([{items:[run('July, 2024',50,75),run('x[1] = 2',50,110),run('My Paper',50,140)]},
    {items:[run('According to Smith (2020),',50,95)]}])
  doc.getMetadata = async ()=>({info:{Title:'My Paper',Author:'Someone Else'}})
  assert.equal((await find(doc,{kind:'citation'})).page,2)
  const field = {kind:'text',page:1,field:true}
  assert.equal((await find(doc,{...field,query:'标题'})).text,'My Paper')
  assert.ok((await find(doc,{...field,query:'作者'})).error)
  assert.ok((await find(doc,{...field,query:'标题',page:2})).error)
})

test('ambiguous hits expose a bounded read-only choice count and preserve the selector', async()=>{
  const doc = document([{items:[run('A',50,130),run('B',50,250)],links:[
    note(50,130,{url:'https://first.example/'}),note(50,250,{url:'https://second.example/'})]}])
  const target = {kind:'link',page:1}
  const choices = await find(doc,target)
  assert.equal(choices.candidates,2)
  assert.equal(JSON.stringify(choices).includes('https:'),false)
  const second = await find(doc,{...target,ordinal:2})
  assert.equal(second.url,'https://second.example/')
  assert.equal(second.ordinal,2)
  assert.deepEqual(doc.reads,[1])
})

test('physical citations query only that sheet, trace a destination and retain the correct origin',async()=>{
  const doc = document([{items:[run('Prior [1].',40,80)],links:[note(50,80,{dest:'cite.above'})]},
    {items:[run('Later [2].',40,90),run('Other [3].',40,130)],links:[note(50,90,{dest:'cite.later'}),
      note(50,130,{dest:'cite.other'}),note(50,130,{dest:'cite.other'})]},
    {items:[run('References',40,60),run('Doe et al, 2023.',60,115)]}])
  doc.getDestination = async key=>key==='cite.other'?[2,{name:'XYZ'},60,720,null]:null
  const address = {page:2,ordinal:2}
  const marker = await find(doc,{kind:'citation',...address})
  assert.equal(marker.page,2)
  assert.deepEqual(doc.reads,[2])
  assert.match(marker.text,/Other/)
  assert.ok((await find(doc,{kind:'citation',...address,ordinal:3})).error)
  const entry = await find(doc,{kind:'citationEntry',...address})
  assert.equal(entry.page,3)
  assert.equal(entry.origin.page,2)
  assert.deepEqual(entry.origin.box,marker.box)
  assert.match(entry.text,/Doe/)
  assert.deepEqual(doc.reads,[2,3])
  assert.equal((await find(doc,{kind:'citation',ordinal:3})).page,2)
  assert.ok((await find(doc,{kind:'citation',page:3})).error)
  assert.ok((await find(doc,{kind:'citation',page:4})).error)
})

test('literal phrase lookup tolerates split Chinese glyphs and rejects unsupported terms',async()=>{
  const doc = document([{items:[run('研 究 背 景',50,110,70),run('方法与结果',50,135)]}])
  const target = {kind:'text',page:1,query:'研究背景'}
  assert.equal((await find(doc,target)).page,1)
  assert.ok((await find(doc,{...target,query:'模型架构'})).error)
})

test('a numbered bibliography continuation is not the first in-text citation on a page',async()=>{
  const doc = document([{}, {items:[run('References',60,70)]}, {items:[run('[1] Doe J. Example.',60,70)]}])
  doc.getDestinations = async ()=>({'cite.alpha':[1],'cite.beta':[2]})
  const result = await find(doc,{kind:'citation',page:3,ordinal:1})
  assert.ok(result.error)
  assert.deepEqual(doc.reads,[3])
})
