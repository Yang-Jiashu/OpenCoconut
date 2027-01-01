const test = require('node:test')
const assert = require('node:assert/strict')
const vm = require('node:vm')
const {join} = require('node:path')
const {readFileSync, existsSync} = require('node:fs')
const window = {}
vm.runInNewContext(readFileSync(join(__dirname, '..', '..', 'frontend', 'js', 'math-preview.js'), 'utf8'), {window})
const {find, render} = window.InstantMath

// Mark the start of the change in the post-edit document, as in CodeMirror 5.
function edit(src, inserted) {
  const before = src.slice(0, src.indexOf('|')).split('\n')
  const lines = src.replace('|', '').split('\n')
  const from = {line:before.length - 1, ch:before.at(-1).length}
  const found = find({getLine:n => lines[n], lineCount:() => lines.length},
    {from, text:(inserted ?? lines[from.line][from.ch] ?? '').split('\n')})
  return found && {...found}
}

test('locates just the edited formula, including adjacent math and freshly typed delimiters', () => {
  assert.deepEqual(edit('甲 $y$ 和 $|x$。'), {tex:'x', display:false})
  assert.deepEqual(edit('$y$$|x$'), {tex:'x', display:false})
  assert.deepEqual(edit('中文 $\\alpha|$'), {tex:'\\alpha', display:false})
  assert.deepEqual(edit('$$|E=mc^2$$'), {tex:'E=mc^2', display:true})
  assert.deepEqual(edit('A \\(x|+y\\) B', ''), {tex:'x+y', display:false})
  assert.deepEqual(edit('\\[\n |x+y\n\\]'), {tex:'x+y', display:true})
  assert.deepEqual(edit('|\\[\nx=y\n\\]', '\\[\nx=y\n\\]'), {tex:'x=y', display:true})
  for (const src of ['$x$|a','|a $x$','无公式 |x','$|x','\\[|x\\)','\\(|\\)']) assert.equal(edit(src), null, src)
})

test('comments, escaped delimiters, literal text and code blocks do not create candidates', () => {
  assert.deepEqual(edit('价钱 \\$20，$a+|b\\%$'), {tex:'a+b\\%', display:false})
  assert.deepEqual(edit('\\\\$|a$'), {tex:'a', display:false})
  assert.deepEqual(edit('\\[x + % \\] $ignored$\n|y\\]'), {tex:'x +\ny', display:true})
  for (const src of ['% $|x$', '\\$|x\\$', '\\verb!$|x$!', '\\[x % |y\n\\]', '\\begin{minted}{tex}\n$|x$\n\\end{minted}']) {
    assert.equal(edit(src), null, src)
  }
})

test('normalizes numbered display environments and suppresses non-visual labels', () => {
  assert.deepEqual(edit('\\begin{equation}\\label{eq:sum}\n|x+y\n\\end{equation}'), {tex:'x+y', display:true})
  assert.deepEqual(edit('\\begin{align*}\nx &= 1 \\\\\n|y &= 2\n\\end{align*}'),
    {tex:'\\begin{aligned}x &= 1 \\\\\ny &= 2\\end{aligned}', display:true})
  assert.deepEqual(edit('\\begin{gather}|x\\end{gather}'), {tex:'\\begin{gathered}x\\end{gathered}', display:true})
  assert.equal(edit('\\begin{equation}|z\\end{align}'), null)
})

test('a small inline change in a long paragraph still uses the local formula', () => {
  const paragraph = 'A long source sentence. '.repeat(240)
  assert.deepEqual(edit(paragraph+'$3.8 \\times 10^{2|6}$ FLOPs.'),{tex:'3.8 \\times 10^{26}',display:false})
  assert.equal(edit(paragraph+'% $|x$'),null)
  assert.equal(edit('\\begin{verbatim}\n'+paragraph+'$|x$\n\\end{verbatim}'),null)
  assert.equal(edit(paragraph.repeat(4)+'$|x$'),null)
})

test('reads a fixed window even in a million-line document and avoids huge changes', () => {
  let reads = 0
  const cm = {lineCount:() => 1e6, getLine:n => { reads++; return n === 500000 ? '$x$' : 'a' }}
  const from = {line:500000, ch:1}
  assert.equal(find(cm, {from, text:['x']}).tex, 'x')
  assert.ok(reads <= 41)
  const count = reads
  assert.equal(find(cm, {from, text:['x'.repeat(1000000)]}), null)
  assert.equal(find(cm, {from, text:['x'], origin:'setValue'}), null)
  assert.equal(reads, count)
  assert.equal(edit('$|' + 'a'.repeat(5000) + '$'), null)
})

test('fails closed without KaTeX, with broken expressions, or with HTML and URL commands', () => {
  const target = {textContent:'old'}
  assert.equal(render(target, {tex:'x'}), false)
  assert.equal(target.textContent, '')
  const calls = []
  window.katex = {render(tex, el, opts) {
    calls.push(opts)
    if (tex === 'a^') { el.textContent = tex; throw Error('unfinished') }
  }}
  for (const cmd of ['href','url','includegraphics','htmlStyle','htmlClass','htmlId','htmlData','def','newcommand']) {
    assert.equal(render(target, {tex:'\\' + cmd + '{x}{y}'}), false)
  }
  assert.equal(calls.length, 0)
  assert.equal(render(target, {tex:'a^'}), false)
  assert.equal(target.textContent, '')
  assert.equal(render(target, {tex:'x', display:true}), true)
  const opts = calls.at(-1)
  assert.ok(opts.displayMode && opts.throwOnError && !opts.trust)
  assert.equal(opts.output, 'html')
  assert.ok(opts.maxSize <= 10 && opts.maxExpand <= 200)
  delete window.katex
})

const path = join(__dirname, '..', '..', 'vendor', 'katex', 'katex.min.js')
test('the installed KaTeX parser accepts real equations and rejects incomplete arguments', {skip:!existsSync(path)}, () => {
  const katex = require(path)
  window.katex = {render(tex, target, options) { target.textContent = katex.renderToString(tex, options) }}
  const target = {}
  for (const src of ['\\begin{align*}x&=|y\\end{align*}', '$\\text{|中文} + x$', '$|中文$']) {
    assert.equal(render(target, edit(src)), true)
    assert.match(target.textContent, /katex-html/)
  }
  assert.equal(render(target, edit('$\\frac{|x}$')), false)
  assert.equal(target.textContent, '')
  delete window.katex
})
