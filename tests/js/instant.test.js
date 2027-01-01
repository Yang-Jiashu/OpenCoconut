const test = require('node:test')
const assert = require('node:assert/strict')
const {index, edit, locate, wrap, glyphs, excerpt} = require('../../frontend/js/instant.js')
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
  assert.equal(edit(s,s+'\n\nAnother paragraph.'),undefined)
  assert.equal(edit(s,s+'x'.repeat(4097)),undefined)
})

test('a cross-line edit requires a single continuous block in the same PDF column', () => {
  const first = {text:'This paper presents',h:10,w:130,left:10,base:20,font:'body'}
  const next = {...first,base:32,text:'a new series of models.'}
  const change = edit('This paper presents\na new series of models.', 'This paper studies a family of models.')
  const hit = locate(index([first,next]),change)
  assert.deepEqual(hit.rows,[first,next])
  assert.equal(hit.raw.slice(0,hit.from)+change.add+hit.raw.slice(hit.to),'This paper studies a family of models.')
  const entries = index([first,next])
  assert.ok(!locate([...entries,...entries],change))
  assert.ok(!locate([...index([first]),...index([next])],change))
  for (const delta of [{font:'head'},{left:140},{base:75},{w:56}])
    assert.ok(!locate(index([first,{...next,...delta}]),change))
  assert.ok(!locate(index([{...first,text:'This paper presents-'},next]),change))
})

test('an unanchored draft uses only a bounded excerpt of post-edit prose', () => {
  const before = 'A lengthy paragraph. '.repeat(70)+'Obsolete wording.'
  const after = before.replace('Obsolete','Clear')
  const parts = excerpt(after,edit(before,after),350)
  assert.equal(parts[1],'Clear')
  assert.ok(parts.join('').length < 120)
  assert.ok(parts.join('').endsWith('Clear wording.'))
  assert.deepEqual(excerpt('One two.', edit('One plus two.','One two.'),400),['One ','','two.'])
  const paragraph = 'A new paper with a revised introduction. '.repeat(30)
  assert.equal(excerpt(paragraph,edit('Draft.',paragraph),240)[1],paragraph.slice(0,60))
  for (const unsafe of ['% draft', '\\input{draft}', 'unfinished $x^2', '\\cite{draft}'])
    assert.equal(excerpt(unsafe,{start:0,add:'x'},400),undefined)
})

test('wrap preserves every word and rejects overflow', () => {
  const words = [3,3,3,1].map((width,i)=>({width,s:String(i)}))
  const rows = wrap(words,[7,5],1)
  assert.deepEqual(rows.flat(),words)
  assert.deepEqual(rows.map(line=>line.length),[2,2])
  assert.equal(wrap(words,[2,2],1),undefined)
  assert.equal(wrap(words,[7,8],1),undefined)
  assert.deepEqual(wrap(words,[7,8],1,true).flat(),words)
})

test('the glyph map uses embedded font codes and safe fallbacks', () => {
  const f = glyphs({loadedName:'g_d1_f2',name:'LMRoman',toUnicode:{_map:['A','B']},toFontChar:[0xe000,0xe001]})
  assert.equal(f.encode('A文B'),'\ue000文\ue001')
  assert.match(f.face,/serif/)
  assert.equal(glyphs({loadedName:'unsafe"'}),undefined)
})

function pendingPreview() {
  const {runInNewContext} = require('node:vm')
  const {readFileSync} = require('node:fs')
  const window = {}
  const detail = {replaceChildren(...children){ this.children = children; this.firstChild = children[0] }}
  const pane = {querySelector:q=>q==='b'?{}:detail,dataset:{}}
  const document = {getElementById:()=>pane,createElement:()=>({})}
  runInNewContext(readFileSync(require.resolve('../../frontend/js/instant.js'),'utf8'), {window,document})
  const viewer = {root:{clientWidth:500, clientHeight:400, scrollTop:0, addEventListener(){}},
    active:new Map([[{offsetTop:10,offsetHeight:650},{ready:true}]])}
  return {live:new window.InstantPreview(viewer),pane,detail}
}

test('a multiline paste reconstructs both source edges and never paints an invented anchor', () => {
  const {live,pane,detail} = pendingPreview()
  const lines = ['The revised text', 'uses <em>literal</em> words.']
  const cm = {getLine:n=>lines[n]}
  live.change(cm,{from:{line:0,ch:4},text:['revised text','uses <em>literal</em>'],removed:['old sentence']})
  assert.equal(live.session.base,'The old sentence words.')
  assert.equal(live.session.current,lines.join('\n'))
  assert.equal(pane.dataset.kind,'draft')
  assert.equal(detail.children[1].textContent,'revised text\nuses <em>literal</em>')
  assert.ok(!live.waiting && !live.canvas)
  lines[0] = '\\input{chapter}'
  live.change(cm,{from:{line:0,ch:0},text:[lines[0]],removed:['The revised text']})
  assert.ok(pane.hidden)
  assert.ok(!live.session)
})

test('only the latest pending edit can run after PDF text positions arrive', () => {
  const {live,pane,detail} = pendingPreview()
  let current = 'A sample titleX'
  const cm = {getLine:()=>current}
  const input = s => live.change(cm,{from:{line:0,ch:current.length-1},text:[s],removed:['']})
  input('X')
  current += 'Y'
  input('Y')
  assert.equal(pane.dataset.kind,'draft')
  assert.equal(detail.children[1].textContent,'XY')
  assert.ok(!live.canvas)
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
