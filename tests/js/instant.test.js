const test = require('node:test')
const assert = require('node:assert/strict')
const {index, edit, locate, wrap, glyphs} = require('../../frontend/js/instant.js')
const find = (texts, before, after) => {
  const change = edit(before,after)
  const hit = locate(index(texts.map(text=>({text,h:10}))), change)
  if (hit) return hit.row.text.slice(0,hit.from) + change.add + hit.row.text.slice(hit.to)
}

test('reuses title glyphs, matches body runs and respects section numbers', () => {
  const title = 'The Llama 3 Herd of Models'
  assert.equal(find([title], '\\title{'+title+'}', '\\title{Fast '+title+'}'), 'Fast '+title)
  assert.equal(find(['3.2. Algorithmic Acceleration'], '\\subsection{Algorithmic Acceleration}',
    '\\subsection{Fast Algorithmic Acceleration}'), '3.2. Fast Algorithmic Acceleration')
  const s = 'This paper presents a new set of results.'
  for (const next of [s.replace('presents','shows'),s.replace('paper ',''),
    s.replace('a new','a very new'),s.replace('results','measurements'),s+' More']) {
    assert.equal(find([s], s, next), next)
  }
  assert.equal(find(['The new results','can be found here.'], 'The new results can be found here.',
    'The new results can be read here.'), 'can be read here.')
  const zh = '我们在三种不同的数据集上进行了实验。'
  assert.equal(find([zh], zh, zh.replace('三种','四种')), zh.replace('三种','四种'))
})

test('skips ambiguous, short, unsupported and non-visible content', () => {
  const s = 'A sample repeated sentence'
  assert.equal(find([s,s],s,s+'!'), undefined)
  assert.equal(find(['other unconnected words'],s,s+'!'),undefined)
  assert.equal(find([],s,s+'!'),undefined)
  assert.equal(find(['it'],'it','item'),undefined)
  for (const src of ['\\input{other-chapter}', '\\ref{experiment-name}', '% a comment', '\\cite{smith2020}']) {
    assert.equal(edit(src,src.slice(0,-1)+'x'+src.at(-1)),undefined)
  }
  assert.equal(edit(s,s),undefined)
  assert.equal(edit(s,s+'$x$'),undefined)
  assert.equal(edit(s,s+'\\end{document}'),undefined)
})

test('wrap preserves every word and rejects overflow', () => {
  const words = [3,3,3,1].map((width,i)=>({width,s:String(i)}))
  const rows = wrap(words,[7,5],1)
  assert.deepEqual(rows.flat(),words)
  assert.deepEqual(rows.map(line=>line.length),[2,2])
  assert.equal(wrap(words,[2,2],1),undefined)
})

test('the glyph map uses embedded font codes and safe fallbacks', () => {
  const f = glyphs({loadedName:'g_d1_f2',name:'LMRoman',toUnicode:{_map:['A','B']},toFontChar:[0xe000,0xe001]})
  assert.equal(f.encode('A文B'),'\ue000文\ue001')
  assert.match(f.face,/serif/)
  assert.equal(glyphs({loadedName:'unsafe"'}),undefined)
})

test('only the latest pending edit can run after PDF text positions arrive', () => {
  const {runInNewContext} = require('node:vm')
  const {readFileSync} = require('node:fs')
  const window = {}
  const pane = {querySelector:()=>({}),dataset:{}}
  const document = {getElementById:()=>pane}
  runInNewContext(readFileSync(require.resolve('../../frontend/js/instant.js'),'utf8'), {window,document})
  const viewer = {root:{clientWidth:500, clientHeight:400, scrollTop:0, addEventListener(){}},
    active:new Map([[{offsetTop:10,offsetHeight:650},{ready:true}]])}
  const live = new window.InstantPreview(viewer)
  let current = 'A sample titleX'
  const cm = {getLine:()=>current}
  const input = s => live.change(cm,{from:{line:0,ch:current.length-1},text:[s],removed:['']})
  input('X')
  current += 'Y'
  input('Y')
  assert.equal(live.waiting.base, 'A sample title')
  assert.equal(live.waiting.current,current)
  const calls = []
  live.update = (_,__,last) => { calls.push(last.current) }
  live.textReady()
  live.textReady()
  live.clear()
  live.textReady()
  assert.deepEqual(calls,['A sample titleXY'])
})
