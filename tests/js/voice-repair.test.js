'use strict'
const {test} = require('node:test')
const assert = require('node:assert/strict')
const {inspect} = require('../../frontend/js/voice-repair')
const undefinedCommand = 'Undefined control sequence'
const math = 'Missing $ inserted'
const locate = (text, message = undefinedCommand, line = 1) => inspect(text,{line,message})

test('preserve an accidental heading pasted in front of the class as comments', () => {
  const head = '\\section{A heading}\nPasted text.'
  const doc = '\\documentclass[review]{article}\n\\begin{document}'
  const fix = locate(head+doc)
  assert.equal(fix.end,head.length)
  assert.equal(fix.replacement,'% \\section{A heading}\n% Pasted text.\n')
  assert.equal(locate(head+'\n'+doc).replacement,fix.replacement)
  for (const unsafe of [head+'\\newcommand{\\foo}{}',head+'% hide',head+'{x}'])
    assert.equal(locate(unsafe+doc).replacement,null)
  assert.equal(locate(head+doc,math).replacement,null)
  assert.equal(locate(head).replacement,null)
})

test('a unique command typo is corrected without replacing comments or line breaks', () => {
  const source = '🥥\r\n  \\textfb{Example}  % outside the selection\r\nlast'
  const fix = locate(source, undefinedCommand, 2)
  assert.equal(source.slice(fix.start,fix.end), '  \\textfb{Example}')
  assert.equal(fix.replacement, '  \\textbf{Example}')
  assert.equal(source.slice(0,fix.start)+fix.replacement+source.slice(fix.end), source.replace('textfb','textbf'))
  assert.match(fix.reason,/textbf/)
  assert.equal(locate('\\sectoin{Next}').replacement,'\\section{Next}')
  for (const line of ['\\textfbX{Test}', '\\textfb{\\oops}', '\\foo{A}', '\\textfb{A} \\textfb{B}', '\\\\textfb{X}']) {
    assert.equal(locate(line).replacement,null)
  }
  assert.equal(locate('\\textfb{Example}',math).replacement,null)
})

test('escape a single bare underscore only in a plain prose identifier', () => {
  assert.equal(locate('Report data_set here.',math).replacement,'Report data\\_set here.')
  assert.equal(locate('\\begin{document}\n版本_2。',math,2).replacement,'版本\\_2。')
  for (const text of ['x_i','https://localhost/data_set','$$\ndata_set','x_y+z','data_set_1','a $data_set$','\\ref{data_set}','data\\_set',
    'data_set $','\\begin{align}\ndata_set','\\[\ndata_set','\\url{\ndata_set','Text $\ndata_set']) {
    assert.equal(locate(text,math,text.split('\n').length).replacement,null,text)
  }
})

test('offer an empty title only with a matching diagnosis and no earlier definition or include', () => {
  const paper = '\\documentclass[dvipsnames]{fairmeta}\n\\begin{document}\n\\maketitle'
  const fix = locate(paper,undefinedCommand,3)
  assert.equal(fix.replacement,'\\title{}\n\\maketitle')
  assert.match(fix.reason,/撤销/)
  const article = paper.replace('fairmeta','article')
  assert.equal(locate(article,undefinedCommand,3).replacement,null)
  assert.equal(locate(article,'LaTeX Error: No \\title given.',3).replacement,fix.replacement)
  for (const line of ['\\title{Exists}', '\\input{preamble}', '\\include{header}']) {
    assert.equal(locate(line+'\n'+paper,undefinedCommand,4).replacement,null)
  }
})

test('repair a simple mismatched environment only when both reported ends match source', () => {
  const msg = 'LaTeX Error: \\begin{itemize} on input line 1 ended by \\end{enumerate}.'
  const source = '\\begin{itemize}\n\\item Progress\n  \\end{enumerate}'
  assert.equal(locate(source,msg,3).replacement,'  \\end{itemize}')
  assert.equal(locate('\\begin{enumerate}\n'+source,msg.replace('1','2'),4).replacement,null)
  assert.equal(locate(source,msg.replace('1','2'),3).replacement,null)
  assert.equal(locate(source.replace('itemize','quote'),msg,3).replacement,null)
  assert.equal(locate(source.replace('enumerate','document'),msg.replace('enumerate','document'),3).replacement,null)
  assert.equal(locate(source.replace('Progress','\\begin{other}'),msg,3).replacement,null)
})

test('ignore invalid coordinates, comments, literals and unbounded context', () => {
  for (const n of [0, -1, 1.2, '1', 2, Number.MAX_SAFE_INTEGER+1])
    assert.equal(locate('text',math,n),null)
  for (const text of ['', ' ', '% \\textfb{Example}', '\\verb|\\textfb{Example}|', 'x'.repeat(6001)])
    assert.equal(locate(text),null)
  assert.equal(locate('\\begin{verbatim}\n\\textfb{X}\n\\end{verbatim}',undefinedCommand,2),null)
  assert.equal(inspect('text',null),null)
  assert.equal(locate(null),null)
})
