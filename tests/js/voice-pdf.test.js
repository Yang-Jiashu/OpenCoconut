'use strict'
const {test} = require('node:test')
const assert = require('node:assert/strict')
const {resolve,passage,pageItems} = require('../../frontend/js/voice-pdf')

// Physical PDF coordinates use an upward y-axis. The mock crop starts at a
// nonzero offset so a naive division by the page size gives the wrong crop.
const view = {width:600,height:800,convertToViewportPoint:(x,y) => [x-15,825-y]}
const text = (str,x,y,width = 100,height = 10) =>
  ({str,width,height,transform:[height,0,0,height,15+x,825-y]})
function document(pages) {
  const reads = []
  const doc = {
    reads,numPages:pages.length,
    async getPage(n) {
      reads.push(n)
      return {getViewport:() => view, getTextContent:async () => ({items:pages[n-1]})}
    }
  }
  return doc
}
const find = (doc,target) => resolve({doc,target})

test('explicit screenshots do not require a text layer or a document scan',async () => {
  const doc = document(Array(93).fill([]))
  const snapshot = page => resolve({doc,target:{page,ask:'visual'},pixelsOnly:true})
  assert.deepEqual((await snapshot(93)).box,[0,0,1,1])
  assert.ok((await snapshot(94)).error)
  assert.deepEqual(doc.reads,[])
})

test('two short, equally indented paragraphs remain distinct at normal line spacing',async () => {
  const doc = document([[text('The first test was cold.',148,120,168),text('The next was hot.',148,132,120)]])
  const result = await passage({doc,page:1,paragraph:1})
  assert.deepEqual(result.blocks.map(row=>row.text),['The first test was cold.'])
})

test('ordinal page paragraphs highlight one candidate or abstain on ambiguous columns', async () => {
  const doc = document([[text('Header',50,60),text('First sentence.',50,120),text('Second sentence.',50,175)],
    [text('Left.',40,120),text('Right.',330,120)]])
  const second = await passage({doc,page:1,paragraph:2})
  assert.deepEqual(second.blocks.map(block=>block.text),['Second sentence.'])
  for (const [page,paragraph] of [[1,0],[1,3],[2,1]]) assert.ok((await passage({doc,page,paragraph})).error)
})

test('a physical page lookup reads one page, keeps columns separate and ranks exact terms',async () => {
  const pages = Array.from({length:400},() => [text('Private unrelated text.',50,100)])
  pages[312] = [
    text('Our calibration study measured',45,200,225),text('Another study involved',325,200,220),
    text('37 instruments.',45,212,100),text('137 instruments.',325,212,110),
    text('313',292,780,16)
  ]
  const doc = document(pages)
  const result = await passage({doc,page:313,question:'How many instruments in the calibration study?'})
  assert.equal(result.page,313)
  assert.equal(result.blocks[0].text,'Our calibration study measured 37 instruments.')
  assert.ok(result.blocks[0].box[2]<.5 && result.blocks[0].box[1]<200/800 && result.blocks[0].box[3]>212/800)
  result.blocks[0].box.fill(0)
  const exact = await passage({doc,page:313,question:'37 instruments'})
  assert.equal(exact.blocks.length,1)
  assert.equal(exact.blocks[0].box[0],45/600)
  assert.ok(exact.partial)
  const overview = await passage({doc,page:313,question:'What is this page about?'})
  assert.equal(overview.blocks.length,2)
  assert.equal(overview.partial,false)
  assert.ok(overview.blocks.every(block => !block.text.includes('Private')))
  assert.deepEqual(doc.reads,[313])
})

test('block selection follows headings and Chinese bigrams, bounded summaries cover the page',async () => {
  const doc = document([[
    text('Calibration',55,54,95,15),text('We first cooled the specimens.',55,77,200),
    ...Array.from({length:15},(_,i) => text('We retained sample '+i+'. '+'Other material. '.repeat(28),55,102+i*30,430)),
    text('模型的推理',50,670,90),text('速度提高了三倍。',50,682,120)
  ]])
  const first = await passage({doc,page:1,question:'第 1 页怎么校准？'})
  assert.equal(first.blocks[0].text,'We first cooled the specimens.')
  const topic = await passage({doc,page:1,question:'推理速度如何？'})
  assert.equal(topic.blocks[0].text,'模型的推理速度提高了三倍。')
  const summary = await passage({doc,page:1,question:'这一页主要讲了什么？'})
  for (const question of ['','主要内容','讲了什么？'])
    assert.deepEqual(await passage({doc,page:1,question}),summary)
  assert.ok(summary.partial)
  assert.equal(summary.blocks.length,4)
  assert.ok(summary.blocks.reduce((size,block) => size+block.text.length,0)<=2400)
  assert.match(summary.blocks[0].text,/cooled/)
  assert.match(summary.blocks.at(-1).text,/推理/)
  assert.deepEqual(doc.reads,[1])
})

test('a selected page is never replaced by another page, stale document or invented passage',async () => {
  const doc = document([[],[text('The first document has a proper ending.',40,300)]])
  for (const page of [0,-1,4,1.5,'2',null]) assert.ok((await passage({doc,page})).error)
  assert.deepEqual(doc.reads,[])
  assert.match((await passage({doc,page:1})).error,/没有可提取/)
  assert.match((await passage({doc,page:2,question:'absentkeyword'})).error,/未找到/)
  assert.ok((await passage({doc,page:2,active:() => false})).error)
  const replacement = document([[],[text('The revised document is different.',40,300)]])
  const revised = await passage({doc:replacement,page:2})
  assert.equal(revised.blocks[0].text,'The revised document is different.')
  assert.deepEqual(doc.reads,[1,2])
  assert.deepEqual(replacement.reads,[2])
})

test('a figure scan retains the matching page once and reuses bounded caption locations after eviction',async () => {
  const pages = Array.from({length:220},() => [text('The body of the report.',50,260)])
  pages[22].push(text('Figure 12: An early illustration.',145,400,210))
  const doc = document(pages)
  await passage({doc,page:78})
  const first = await find(doc,{figure:12,ask:'page'})
  assert.equal(first.page,23)
  assert.equal(doc.reads.length,220)
  assert.equal(new Set(doc.reads).size,220)
  await passage({doc,page:78})
  await passage({doc,page:23})
  await find(doc,{figure:12,ask:'caption'})
  assert.equal(doc.reads.length,220)
  for (let page=110;page<125;page++) await passage({doc,page})
  const count = doc.reads.length
  first.box.fill(0)
  first.objectBox.fill(0)
  first.figureBox.fill(0)
  const hit = await find(doc,{figure:12,ask:'caption'})
  assert.equal(hit.caption,'Figure 12: An early illustration.')
  assert.ok(hit.box[3]>0 && hit.objectBox[3]>0 && hit.figureBox[3]>0)
  assert.ok(hit.objectBox[3]<hit.figureBox[3])
  assert.equal(doc.reads.length,count)
  await passage({doc,page:23})
  assert.equal(doc.reads.length,count+1)
})

test('a cancelled passage cannot publish or poison a simultaneous figure lookup on the same page',async () => {
  let active = true, release, reads = 0
  const ready = new Promise(resolve => { release = resolve })
  const doc = {numPages:1,async getPage() {
    return {getViewport:() => view,getTextContent:() => { reads++; return ready }}
  }}
  const old = passage({doc,page:1,active:()=>active})
  const current = find(doc,{figure:1,ask:'page'})
  active = false
  release({items:[text('Figure 1: A shared extraction.',50,140)]})
  assert.ok((await old).error)
  assert.equal((await current).page,1)
  assert.ok((await passage({doc,page:1})).blocks)
  assert.equal(reads,1)
})

test('physical page, printed number and ordinal are distinct, probes are lazy and cached',async () => {
  const doc = document([
    [text('See Figure 1: tests.',55,120),text('Figure 1 shows a trend.',55,160)],
    [text('Fig. 7. First chart.',170,210),text('图 ３：实验结果',205,450)],
    [text('Figure 1: Another experiment.',160,300)]
  ])
  const first = await find(doc,{ordinal:1})
  assert.equal(first.page,2)
  assert.equal(first.figure,7)
  assert.deepEqual(doc.reads,[1,2])
  const second = await find(doc,{ordinal:2,page:2})
  assert.equal(second.figure,3)
  assert.match(second.caption,/实验结果/)
  assert.ok(second.figureBox[1] > first.figureBox[1])
  assert.equal((await find(doc,{figure:1})).page,3)
  assert.match((await find(doc,{figure:1,page:2})).error,/图注/)
  assert.deepEqual(doc.reads,[1,2,3])
})

test('read only an isolated heading and labels in the matching column, stitch captions across font changes',async () => {
  const doc = document([[
    text('Earlier text in an unrelated paragraph',50,100,241),
    text('that ends here.',51,112,145),
    text('Alpha sensors',100,480,100,12),text('Beta sensors',390,480,120,12),
    text('Blue',64,517,24),text('Green',234,517,30),text('Red',441,517,18),
    text('Figure',50,649,29),text('1:',82,649,10),text('Measurements',97,649,130),
    text('in the first room.',50,661,118),text('Figure 2: Room two.',330,649,164)
  ]])
  const left = await find(doc,{ordinal:1})
  assert.equal(left.caption,'Figure 1: Measurements in the first room.')
  assert.equal(left.above,'Alpha sensors')
  assert.deepEqual(left.labels,['Alpha sensors','Blue','Green'])
  assert.deepEqual(left.figureBox,left.box)
  assert.ok(left.estimated && left.box[1]>.4 && left.box[2]<=.5 && left.box[3]>661/800)
  const region = await find(doc,{figure:1,region:'top-right'})
  assert.deepEqual(region.figureBox,left.box)
  assert.ok(region.box[0]>0 && region.box[2]<=.5)
  assert.ok(region.labels.includes('Green') && !region.labels.includes('Blue'))
  const right = await find(doc,{figure:2})
  assert.equal(right.above,'Beta sensors')
  assert.ok(right.box[0]>=.5)
  assert.deepEqual(right.labels,['Beta sensors','Red'])
})

test('a page logo query needs no caption and never infers a brand from other corners',async () => {
  const doc = document([[],[
    text('Other logo',30,42,80),text('Lab mark',485,42,50),text('Private chart',415,700,110)
  ]])
  const result = await find(doc,{page:2,region:'top-right'})
  assert.deepEqual(doc.reads,[2])
  assert.deepEqual(result.labels,['Lab mark'])
  assert.equal(result.figure,undefined)
  assert.equal(result.caption,'')
  assert.ok(result.box[0]>.35 && result.box[3]<.65)
  const empty = await find(doc,{page:1})
  assert.deepEqual(empty.box,[0,0,1,1])
  assert.ok(empty.textMissing)
  assert.deepEqual(empty.labels,[])
})

test('appendix, decimal and cited numbers do not masquerade as matching printed figures',async () => {
  const doc = document([[...['Figure A.1: caption','Figure 1.2: other','Figure 1a: detail',
    'Fig. 1(b) is a subset','图 1 展示了数据','图 1 中的文字','Figure I: image','Fig. 1 points to metadata']
    .map((s,i) => text(s,50,50+i*35))]])
  assert.ok((await find(doc,{figure:1})).error)
  for (const target of [{},{page:0},{page:2},{figure:0},{figure:1,ordinal:1},{page:1,region:'constructor'}])
    assert.ok((await find(doc,target)).error)
})

test('ambiguous figure IDs require a location and document replacements cannot share an index',async () => {
  const pages = [[text('Figure 3: Original',70,230)],[],[text('Figure 3: Supplement',70,120)]]
  const doc = document(pages)
  const ambiguous = await find(doc,{figure:3})
  assert.deepEqual(ambiguous.pages,[1,3])
  assert.ok(ambiguous.error && !ambiguous.box)
  assert.match((await find(doc,{page:3,figure:3})).caption,/Supplement/)
  assert.match((await find(document([[text('Figure 3: Edited',70,120)]]),{figure:3})).caption,/Edited/)
})

test('an interrupted PDF read cannot publish a delayed result or keep scanning',async () => {
  let active = true, release
  const doc = document([[],[]])
  const delayed = new Promise(resolve => { release = resolve })
  doc.getPage = async n => {
    doc.reads.push(n)
    return {getViewport:() => view,getTextContent:() => delayed}
  }
  const result = resolve({doc,target:{figure:2},active:()=>active})
  await Promise.resolve()
  active = false
  release({items:[text('Figure 2: Stale',70,340)]})
  const stale = await result
  assert.ok(stale.error && !stale.caption)
  assert.deepEqual(doc.reads,[1])
})

test('a bounded index reports incomplete scans and supports direct lookups beyond the scan limit',async () => {
  const pages = Array.from({length:400},() => [])
  pages[0] = [text('Figure 1: Early chart',70,220)]
  pages[399] = [text('Figure 5: Late chart',70,220)]
  const doc = document(pages)
  const first = await find(doc,{figure:1})
  assert.ok(first.partial)
  assert.ok(doc.reads.length < pages.length)
  const count = doc.reads.length
  assert.ok((await find(doc,{figure:5})).error)
  assert.equal(doc.reads.length,count)
  assert.equal((await find(doc,{page:400,figure:5})).page,400)
  assert.equal(doc.reads.length,count+1)
})

function mockGraphics(t) {
  const original = globalThis.pdfjsLib
  t.after(() => {
    if (original === undefined) delete globalThis.pdfjsLib
    else globalThis.pdfjsLib = original
  })
  const OPS = {save:1,transform:2,paintImageXObject:3,restore:4,paintFormXObjectBegin:5,paintFormXObjectEnd:6}
  const Util = {
    transform(matrix,offset) { assert.equal(matrix,'view'); return offset },
    getAxialAlignedBoundingBox(rect,matrix) {
      return rect.map((v,i) => v*matrix[i%2]+matrix[2+i%2])
    }
  }
  globalThis.pdfjsLib = {OPS,Util}
  const calls = []
  function withImage(list,items = [text('Chart title',245,388,110),text('Blue',212,420,40),
      text('Green',350,420,40),text('Figure 7: Chart',235,525,130)]) {
    const doc = document([[],items,[]])
    const get = doc.getPage
    doc.getPage = async n => ({
      ...await get(n),getViewport:() => ({...view,transform:'view'}),
      getOperatorList() {
        calls.push(n)
        if (!list) throw Error('evicted')
        return list
      }
    })
    return doc
  }
  const photo = {fnArray:[1,2,3,4],argsArray:[null,[200,100,200,400],null,null]}
  const vector = {fnArray:[5,6],argsArray:[[[1,1,200,400],[0,0,200,100]],null]}
  return {withImage,calls,photo,vector}
}

test('only a chosen figure page requests graphic bounds, with text fallback on eviction or ambiguity',async t => {
  const {withImage,calls,photo,vector} = mockGraphics(t)
  for (const list of [photo,vector]) {
    const doc = withImage(list)
    calls.length = 0
    assert.equal((await find(doc,{figure:7,ask:'page'})).page,2)
    assert.deepEqual(calls,[])
    const right = await find(doc,{figure:7,region:'top-right'})
    assert.equal(right.above,'Chart title')
    assert.equal(right.box[1],.5)
    assert.equal(right.box[2],400/600)
    assert.deepEqual(right.labels,['Green'])
    const left = await find(doc,{figure:7,region:'top-left'})
    assert.deepEqual(left.labels,['Blue'])
    assert.deepEqual(calls,[2])
  }
  const pair = {fnArray:[...photo.fnArray,...vector.fnArray],argsArray:[...photo.argsArray,...vector.argsArray]}
  for (const list of [null,pair]) {
    const result = await find(withImage(list),{figure:7})
    assert.equal(result.box[0],0)
    assert.equal(result.box[2],1)
    assert.equal(result.caption,'Figure 7: Chart')
  }
})

test('the upper right of the page and of its sole figure are different physical regions',async t => {
  const {withImage,calls,photo,vector} = mockGraphics(t)
  for (const list of [photo,vector]) {
    calls.length = 0
    const doc = withImage(list)
    const corner = {page:2,region:'top-right'}
    const page = await find(doc,corner)
    assert.equal(page.basis,'page')
    assert.deepEqual(page.objectBox,[0,0,1,1])
    assert.deepEqual(page.box,[.45,0,1,.55])
    assert.deepEqual(calls,[])
    const hit = await find(doc,{...corner,pageFigure:true})
    assert.equal(hit.figure,7)
    assert.equal(hit.basis,'graphic')
    assert.equal(hit.estimated,false)
    assert.deepEqual(hit.objectBox,[200/600,.5,400/600,.625])
    assert.deepEqual(hit.labels,['Green'])
    assert.ok(hit.box[0]>hit.objectBox[0] && hit.box[3]<hit.objectBox[3])
    assert.deepEqual((await find(doc,{...corner,figure:7})).box,hit.box)
    assert.deepEqual(await find(doc,corner),page)
    assert.deepEqual(calls,[2])
    assert.ok(doc.reads.every(n=>n===2))
  }
})

test('a page figure can be unnumbered without inheriting a page logo, cached box or invented ID',async t => {
  const {withImage,calls,photo} = mockGraphics(t)
  const graphic = {fnArray:photo.fnArray,argsArray:[null,[170,105,65,515],null,null]}
  const mark = {fnArray:photo.fnArray,argsArray:[null,[70,34,460,95],null,null]}
  const both = {fnArray:[...mark.fnArray,...graphic.fnArray],argsArray:[...mark.argsArray,...graphic.argsArray]}
  const doc = withImage(both,[text('Page icon',480,120,40),text('Inside',178,548,36)])
  const pointer = {page:2,pageFigure:true,region:'top-right'}
  const hit = await find(doc,pointer)
  assert.equal(hit.figure,undefined)
  assert.equal(hit.basis,'graphic')
  assert.deepEqual(hit.objectBox,[65/600,515/800,235/600,620/800])
  assert.deepEqual(hit.labels,['Inside'])
  assert.deepEqual((await find(doc,{page:2,region:'top-right'})).labels,['Page icon'])
  hit.objectBox.fill(0)
  hit.figureBox.fill(0)
  hit.box.fill(0)
  const next = await find(doc,pointer)
  assert.deepEqual(next.objectBox,[65/600,515/800,235/600,620/800])
  assert.deepEqual(next.labels,['Inside'])
  assert.deepEqual(calls,[2])
  const scan = {fnArray:photo.fnArray,argsArray:[null,[600,800,0,0],null,null]}
  const pair = {fnArray:[...graphic.fnArray,...photo.fnArray],argsArray:[...graphic.argsArray,...photo.argsArray]}
  for (const list of [mark,scan,pair,null]) {
    const result = await find(withImage(list,[]),pointer)
    assert.ok(result.error && !result.box && !result.objectBox)
  }
  // If operator extraction failed, a lone caption cannot establish that
  // there were no other images on the page.
  assert.ok((await find(withImage(null),pointer)).error)
})

test('ambiguous, absent and incomplete page figures ask for clarification without scanning other pages',async () => {
  const pages = Array.from({length:400},()=>[])
  pages[398] = [text('Figure 2: A',55,300),text('Figure 8: B',55,560)]
  pages[397] = [text('Figure 4: vector chart',55,300)]
  pages[396] = [text('Figure 2: A',55,300),...Array(6000).fill({})]
  const doc = document(pages)
  const target = {pageFigure:true,region:'top-right'}
  for (const invalid of [target,{page:399,pageFigure:'true'},{...target,ordinal:1}])
    assert.ok((await find(doc,invalid)).error)
  assert.deepEqual(doc.reads,[])
  const ambiguous = await find(doc,{...target,page:399})
  assert.deepEqual(ambiguous.figures,[2,8])
  assert.match(ambiguous.error,/图 2.*图 8/)
  assert.equal(ambiguous.box,undefined)
  assert.equal((await find(doc,{page:399,ordinal:2})).figure,8)
  const estimated = await find(doc,{...target,page:398})
  assert.equal(estimated.figure,4)
  assert.equal(estimated.basis,'caption-estimate')
  assert.ok(estimated.estimated && estimated.box[3] < estimated.objectBox[3])
  for (const page of [400,397]) {
    const result = await find(doc,{...target,page})
    assert.ok(result.error && !result.box)
  }
  assert.deepEqual(doc.reads,[399,398,400,397])
})

test('a physical page resolves each requested ordinal independently and never borrows a neighboring image',async () => {
  const pages = Array.from({length:93},()=>[text('Figure 1: Off page.',50,100)])
  pages[12] = [
    text('Component',110,76,52,9),text('Category',276,76,38,9),text('Count',350,76,36,9),
    text('GPU fault',110,93,52),text('GPU',286,93,20),text('148',360,93,16),
    text('Software',110,105,50),text('Runtime',276,105,38),text('54',362,105,13),
    text('Unplanned',276,115,47),text('Host',110,121,34),text('32',362,121,13),
    text('Maintenance',272,127,55),
    text('Table 5',70,151,27,8),text('Unexpected interruptions during training.',103,151,290,8),
    text('About 78% were attributed to hardware issues.',70,162,280,9),
    text('The unexpected interruptions are classified in Table 5.',70,190,390),
    text('Table 6 shows additional data on the next page.',70,210,360)
  ]
  pages[14] = [
    text('Figure 7',70,295,31,8),text('Illustration of our post-training approach.',107,295,223,8),
    text('It involves rejection sam-',336,295,185,9),
    text('pling and direct preference optimization.',70,306,245,9),
    text('The overall process is illustrated in Figure 7.',70,392,370)
  ]
  const doc = document(pages)
  const items = [{kind:'figure',ordinal:1},{kind:'table',ordinal:1},{kind:'table',ordinal:2}]
  const batch = page => pageItems({doc,page,items})
  const {items:[missing,table,later]} = await batch(13)
  assert.equal(missing.kind,'figure')
  assert.ok(missing.error && !missing.box && !missing.number)
  assert.equal(table.page,13)
  assert.equal(table.ordinal,1)
  assert.equal(table.number,5)
  assert.equal(table.caption,'Table 5 Unexpected interruptions during training. About 78% were attributed to hardware issues.')
  assert.equal(table.content,'Component | Category | Count\nGPU fault | GPU | 148\nSoftware | Runtime | 54\nHost | Unplanned Maintenance | 32')
  assert.match(table.context,/classified in Table 5/)
  assert.equal(table.basis,'table-grid')
  assert.ok(table.box[1]<76/800 && table.box[3]>162/800)
  assert.ok(later.error)
  const {items:[figure,absent]} = await batch(15)
  assert.equal(figure.number,7)
  assert.match(figure.caption,/rejection sampling and direct preference optimization\./)
  assert.match(figure.context,/illustrated in Figure 7/)
  assert.ok(absent.error)
  assert.equal((await find(doc,{page:15,ordinal:1})).caption,figure.caption)
  table.labels.length = 0
  table.box.fill(0)
  const repeat = (await batch(13)).items[1]
  assert.ok(repeat.labels.length && repeat.box[3]>0)
  assert.deepEqual(doc.reads,[13,15])
})

test('caption labels without punctuation follow page order, not printed IDs, and skip citations',async () => {
  const doc = document([[
    text('Figure 1 illustrates the following changes.',50,90,320),
    text('Figure 2 reports the estimate.',50,110,250),
    text('For more details, see the process explained in',50,140,350),
    text('Figure 3. We repeated all measurements.',50,152,290),
    text('Figure 20 My first chart',50,290.3,200,8),
    text('Figure 17 My second chart',330,290,200,8),
    text('Table 4.2: Chapter reference',50,320,240),
    text('表 2 中的文字另有说明。',50,350,175),
    text('表 ９ 性能比较',50,410,130),
    text('方法',50,424,32),text('准确率',140,424,35),
    text('A',50,436,10),text('97%',140,436,22)
  ]])
  const items = [{kind:'figure',ordinal:2},{kind:'table',ordinal:1},{kind:'figure',ordinal:1}]
  const result = await pageItems({doc,page:1,items})
  assert.deepEqual(result.items.map(row=>row.number),[17,9,20])
  assert.equal(result.items[1].caption,'表 ９ 性能比较')
  assert.equal(result.items[1].content,'方法 | 准确率\nA | 97%')
  assert.ok(result.items[0].box[0]>=.5 && result.items[2].box[2]<=.5)
  assert.equal((await find(doc,{page:1,ordinal:2})).figure,17)
  assert.deepEqual(doc.reads,[1])
})

test('an ambiguous table grid preserves its own caption without claiming the cells on either side',async () => {
  const doc = document([[
    text('One',50,130),text('Two',200,130),text('Three',50,142),text('Four',200,142),
    text('Table 9: Results',50,165,160),
    text('Five',50,188),text('Six',200,188),text('Seven',50,200),text('Eight',200,200)
  ]])
  const result = await pageItems({doc,page:1,items:[{kind:'table',ordinal:1}]})
  const [table] = result.items
  assert.equal(table.caption,'Table 9: Results')
  assert.equal(table.content,'')
  assert.ok(table.partial && table.box[1]>142/800 && table.box[3]<188/800)
})

test('page-local items are bounded and do not publish stale, partial or malformed lookups',async () => {
  const doc = document([[text('Figure 1: Private.',70,202), ...Array(6000).fill({})], [text('Table 3: Private.',70,190)]])
  const items = [{kind:'figure',ordinal:1}]
  for (const invalid of [[],[null],[{kind:'anything',ordinal:1}],[{kind:'table',ordinal:0}],Array(9).fill(items[0])])
    assert.ok((await pageItems({doc,page:1,items:invalid})).error)
  assert.ok((await pageItems({doc,page:3,items})).error)
  assert.deepEqual(doc.reads,[])
  assert.match((await pageItems({doc,page:1,items})).error,/不完整/)
  assert.match((await find(doc,{page:1,ordinal:1})).error,/不完整/)
  let live = true
  const stale = pageItems({doc,page:2,items,active:()=>live})
  live = false
  const current = pageItems({doc,page:2,items:[{kind:'table',ordinal:1}]})
  assert.ok((await stale).error)
  assert.equal((await current).items[0].number,3)
  assert.deepEqual(doc.reads,[1,2])
})
