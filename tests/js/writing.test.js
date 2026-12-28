const test = require('node:test')
const assert = require('node:assert/strict')
const {scanner, analyze, resolve, summary, otherFiles} = require('../../frontend/js/writing.js')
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
