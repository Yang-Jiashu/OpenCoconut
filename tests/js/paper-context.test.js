'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const {create} = require('../../frontend/js/paper-context')
const tex = String.raw

function sample(source,opt = {}) {
  const read = [], checks = []
  const project = {files:Object.keys(source),main:opt.main || 'main.tex'}
  const get = async path => {
    read.push(path)
    assert.ok(Object.hasOwn(source,path))
    return {text:source[path]}
  }
  get.verify = async force => { checks.push(force); return opt.verify?.() ?? true }
  const ctx = create({project,file:opt.file || project.main,get,active:opt.active || (()=>true)})
  return {read,checks,project,...ctx,query:(kind,query)=>ctx.lookup({kind,query})}
}
const content = rows => rows.map(r=>r.text).join(' ')

test('chapter and keyword lookup follows the include order, also when a draft is open', async () => {
  const files = {
    'main.tex':tex`\documentclass{article}
\abstract{Research involves 37 samples.}
\keywords{measurement, training}
\begin{document}
\section*{Unnumbered}No number.
\section{Introduction}Introduction body.
\section{Related Work}Earlier work.
\input{sections/train}
\section{Experiments}Experiments body.
\include{end.ltx}
\end{document}`,
    'sections/train.tex':tex`\section{Pre-training}
The training data.
\subsection{Baseline}We measured precision.
\subsection{Optimizer}
😀 We used 42 samples and SGD.`,
    'end.ltx':tex`\section{Conclusion}
优化器可以加速训练。`,
    'draft.tex':'Private optimizer.'
  }
  const {query,read} = sample(files,{file:'draft.tex'})
  const third = await query('section','3')
  assert.equal(content(third),'The training data. We measured precision. 😀 We used 42 samples and SGD.')
  for (const q of ['第三节','Section 3','预训练','Pre-training']) assert.deepEqual(await query('section',q),third)
  const [hit] = await query('section','3.2')
  assert.deepEqual(hit,{path:'sections/train.tex',line:5,heading:'Optimizer',editable:true,
    text:'😀 We used 42 samples and SGD.',start:files['sections/train.tex'].indexOf('😀'),end:files['sections/train.tex'].length})
  assert.deepEqual(await query('section','第3.2节'),[hit])
  assert.match(content(await query('section','5')),/优化器/)
  assert.match(content(await query('section','摘要')),/37 samples/)
  assert.match(content(await query('section','keywords')),/training/)
  assert.match(content(await query('search','精确率')),/precision/)
  assert.match(content(await query('search','SGD')),/SGD/)
  assert.match(content(await query('overview')),/37 samples.*优化器/)
  for (const kind of ['section','search','references']) assert.deepEqual(await query(kind,'zeromatches'),[])
  assert.deepEqual(read,['main.tex','sections/train.tex','end.ltx'])
})

test('no comments, masked source, private paths or unrelated includes escape from a passage', async () => {
  const files = {
    'doc/main.tex':tex`\documentclass{article}
\author{private}
\includeonly{allowed}
\input{draft}
\newcommand{\mock}[1]{\abstract{private}\begin{document}\input{draft}}
\begin{document}
\section{Public% private
 heading}
Before. % private \input{draft}
After.
\iffalse private \iftrue \input{draft} \fi \fi
\begin{verbatim}private \input{draft}\end{verbatim}
\verb|private \input{draft}|
\newcommand{\other}[1][x]{private {#1} \input{draft}}
\def\old#1{private \input{draft}}
\NewDocumentCommand{\fn}{m}{private \input{draft}}
\newenvironment{env}{private \input{draft}}{private}
\includegraphics[width=4cm]{private}
\include{draft}\include{allowed}
\input{../draft}\input{.secret}\input{hidden.md}
\end{document}
private \input{draft}`,
    'doc/allowed.tex':tex`Allowed.\endinput private`,
    'doc/draft.tex':'private', 'doc/hidden.md':'private', 'doc/.secret.tex':'private', 'draft.tex':'private'
  }
  const {query,read} = sample(files,{main:'doc/main.tex'})
  const rows = await query('section','Public heading')
  assert.equal(content(rows),'Before. After. Allowed.')
  assert.deepEqual(read,['doc/main.tex','doc/allowed.tex'])
  assert.deepEqual(await query('search','private'),[])
  assert.doesNotMatch(JSON.stringify(await query('overview')),/private/)
  for (const r of rows) {
    assert.equal(files[r.path].slice(r.start,r.end),r.text)
    assert.equal(files[r.path].slice(0,r.start).split('\n').length,r.line)
  }
})

test('reference evidence retains label and cite arguments but is read-only', async () => {
  const {query} = sample({'main.tex':tex`\section{Methods}\label{sec:method}
The sample size was 37.

See \ref{sec:method}, \citep[see][p. 10]{a,b} and \parencite{paper2020}.

An inline result $x^2$.`})
  const refs = await query('references','sec:method')
  assert.equal(refs.length,2)
  assert.match(refs[0].text,/label/)
  assert.match(refs[1].text,/ref/)
  assert.ok(refs.every(r=>!r.editable))
  assert.equal((await query('references','paper2020')).length,1)
  assert.equal((await query('references','\\ref{sec:method}')).length,2)
  assert.equal((await query('references')).length,2)
  assert.deepEqual((await query('section','Methods')).map(r=>r.editable),[true,false,true])
})

test('comments and blank lines cannot make an argument or environment editable', async () => {
  const {query,read} = sample({
    'main.tex':[
      '\\includeonly{}','\\abstract{Plain abstract.}','\\begin{document}',
      '\\include{unused}','\\section{Methods}','Narrative.',
      '\\cite{key,% hidden','privatekey% hidden','}',
      '\\begin{figure}','', 'Figure text.', '', '\\input{caption}', '\\end{figure}',
      '','Final paragraph.','\\end{document}'
    ].join('\n'),
    'caption.tex':'Included caption.',
    'unused.tex':'Draft.'
  })
  assert.equal((await query('section','摘要'))[0].editable,true)
  for (const phrase of ['privatekey','Figure text','Included caption']) {
    const [hit] = await query('search',phrase)
    assert.ok(hit.text.includes(phrase))
    assert.equal(hit.editable,false)
  }
  assert.equal((await query('search','Final paragraph'))[0].editable,true)
  assert.deepEqual(read,['main.tex','caption.tex'])
})

test('limits protect Unicode boundaries, long passages, nested abstract files and stale coordinates', async () => {
  const source = {
    'main.tex':tex`\begin{document}
\begin{abstract}\input{summary}\end{abstract}
\section{Test}\input{body}
\end{document}`,
    'summary.tex':'A short abstract.',
    'body.tex':'x'.repeat(1199)+'😀'+'x'.repeat(4000)+'\n\nExample 1.\n\nExample 2.'
  }
  let valid = true
  const {query,verify,checks} = sample(source,{verify:()=>valid})
  assert.equal(content(await query('section','abstract')),source['summary.tex'])
  const rows = await query('section','1')
  assert.equal(rows.length,5)
  for (const row of rows) {
    assert.ok(row.text.length <= 1200 && !row.editable)
    assert.doesNotMatch(row.text,/^[\udc00-\udfff]|[\ud800-\udbff]$/)
    assert.equal(source[row.path].slice(row.start,row.end),row.text)
  }
  assert.equal(await verify(),true)
  assert.ok(checks.every(check=>check === true))
  valid = false
  await assert.rejects(verify,/变化/)
  await assert.rejects(query('overview'),/变化/)
})

test('cancellation or a different root invalidates cached sources before delivery', async () => {
  let active = true
  const {query,project,verify} = sample({'main.tex':'Visible.'},{active:()=>active,verify:()=>{active=false;return true}})
  await assert.rejects(query('overview'),/变化/)
  active = true
  project.main = 'other.tex'
  await assert.rejects(verify,/变化/)
})
