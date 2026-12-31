const test = require('node:test')
const assert = require('node:assert/strict')
const {scanner, analyze, scanCache, resolve, summary, otherFiles} = require('../../frontend/js/writing.js')
const scan = text => {
  const state = scanner()
  const lines = text.split('\n')
  for (let i=0; i<lines.length; i++) if (!state.read(lines[i], i)) break
  return state.finish()
}

test('flags unbalanced braces, formulas and mismatched environments at the original line', () => {
  const result = scan('正文\ntext }\n\\section{heading\n\\begin{align}\n\\end{gather}\n$unfinished')
  assert.deepEqual(result.issues.map(i => i.line), [1,2,4,5])
  assert.equal(result.issues[0].ch, 5)
  assert.match(result.issues[2].message, /align/)
  assert.match(scan('\\[ a + b').issues[0].message, /\\\]/)
  assert.equal(scan('\\begin{document}\n\\begin{itemize}\n\\end{document}').issues.length, 1)
  assert.equal(scan('\\begin{minted}{text}\n$').issues.length, 1)
})

test('ignores comments, escaped symbols, literal code, custom macros and matched multiline math', () => {
  const data = scan([
    '\\newcommand{\\start}{\\begin{foo}}',
    '\\newcommand{\\close}{\\end{foo}}',
    '\\start \\custom{something} \\close',
    '\\% \\{ \\} \\$ % } { $ \\label{in-comment}',
    '\\verb|\\end{bad} } $| \\lstinline!{!',
    '\\begin{verbatim}', '\\label{ignored} { $$', '\\end{verbatim}',
    '$a$$b$ $$c$$ \\(x\\) \\[y\\]',
    '\\begin{equation}', 'x+y=1\\label{eq:first}', '\\end{equation}'
  ].join('\n'))
  assert.deepEqual(data.issues, [])
  assert.deepEqual(data.labels, [{key:'eq:first',line:10}])
  assert.deepEqual(data.blocks, [[5,7]])
})

test('counts mixed prose and headings, excluding preamble, math, keys, metadata and references', () => {
  const data = scan([
    '\\documentclass{article}', '\\input{preamble}', '\\title{skip this}', '\\begin{document}',
    '\\section{中文 Example}', 'Hello, world! 23.4 self-aware \\citep[see]{author,year} % ignored',
    '\\caption{図表} \\label{fig:one} \\ref{fig:one} $bad words$',
    '\\input{sections/body}', '\\includegraphics[width=1cm]{raw-image.png}',
    '\\begin{thebibliography}{99}', 'Reference names', '\\end{thebibliography}', '\\end{document}', 'skip me'
  ].join('\n'))
  assert.deepEqual([data.words, data.glyphs, data.total], [5,4,9])
  assert.deepEqual(data.inputs, ['sections/body'])
  assert.deepEqual(data.issues, [])
})

test('follows reachable files once, honors the unsaved editor and excludes unrelated files', async () => {
  const sources = {
    'main.tex':'Intro \\input{sections/body}\\input{sections/body}\\include{missing}',
    'sections/body.tex':'outdated text',
    'more.tex':'Result \\label{sec:result} \\input{main}',
    'backup.tex':'an older but much longer copy'
  }
  const owner = {main:'main.tex', files:Object.keys(sources)}
  const reads = []
  const active = scan('论文 \\subfile{../more}')
  const {files,analyses} = await otherFiles(owner, 'sections/body.tex', active, async path => {
    reads.push(path)
    return sources[path]
  }, new AbortController().signal)
  assert.ok(!reads.includes('sections/body.tex'))
  assert.ok(!reads.includes('missing'))
  assert.equal(resolve(files, 'main.tex', '/absolute.tex'), undefined)
  assert.equal(resolve(files, 'main.tex', '\\dynamic'), undefined)
  analyses.set('sections/body.tex', active)
  const data = summary('main.tex', files, analyses)
  assert.equal(data.total, 4)
  assert.equal(data.incomplete, true)
  assert.equal(data.rows.length, 3)
  assert.equal(analyses.get('more.tex').labels[0].key, 'sec:result')
})

test('aborted scans and missing files cannot publish stale results', async () => {
  const controller = new AbortController()
  let reads = 0
  const result = await analyze(() => { reads++; controller.abort(); return 'word' }, 1000000, controller.signal)
  assert.equal(result, undefined)
  assert.equal(reads, 1)
  assert.equal(scan('{\n' + 'x'.repeat(65537)).limited, true)
  assert.equal(scan('{\n' + 'x'.repeat(65537)).issues.length, 0)
  assert.ok(scan('}'.repeat(200)).issues.length <= 50)
})

test('editing late in a long source reuses earlier structure and matches a complete scan', async () => {
  const cache = scanCache(), signal = new AbortController().signal
  const lines = Array.from({length:4096},(_,i)=>'Text '+i+' 试验。')
  lines[1] = '\\begin{document}'
  lines[8] = '\\input{intro}\\label{sec:early}'
  lines[120] = '\\begin{verbatim}'
  lines[233] = '\\end{verbatim}'
  lines[3700] = '\\begin{align}'
  lines[3810] = '\\end{align}'
  lines[3900] = '\\textit{open $'
  lines[4095] = '\\end{document}'
  let read
  async function compare() {
    read = 0
    const result = await analyze(n=>{ read++; return lines[n] },lines.length,signal,cache)
    assert.deepEqual(result,scan(lines.join('\n')))
    return result
  }
  assert.ok((await compare()).issues.length)
  cache.invalidate(4077)
  lines[4077] = 'x$} \\label{sec:late}'
  assert.deepEqual((await compare()).issues,[])
  assert.ok(read < 250,read)
  cache.invalidate(225)
  lines.splice(225,12,'\\end{verbatim}','\\section{New}')
  await compare()
  cache.invalidate(0)
  lines.splice(0,lines.length,'\\section{Other}','Another paper.')
  assert.deepEqual((await compare()).labels,[])
})

test('stats batch reachable children, prefer unsaved text and fall back for skipped files',async()=>{
  const files = Array.from({length:40},(_,i)=>'chapter'+i+'.tex')
  const owner = {main:'main.tex',files:['main.tex','orphan.tex',...files]}
  const reads = [], batches = []
  const main = scan(files.map(f=>'\\input{'+f+'}').join('\n'))
  const {analyses} = await otherFiles(owner,owner.main,main,async name=>{
    reads.push(name)
    return 'One more chapter'
  },new AbortController().signal,{reachableOnly:true,batch:async paths=>{
    batches.push(paths)
    return {entries:Object.fromEntries(paths.filter(p=>p !== 'chapter7.tex').map(p=>[p,{text:'Hello'}]))}
  }})
  assert.deepEqual(batches.map(g=>g.length),[32,8])
  assert.deepEqual(reads,['chapter7.tex'])
  assert.equal(analyses.size,40)
  assert.equal(analyses.get('chapter7.tex').total,3)
})
