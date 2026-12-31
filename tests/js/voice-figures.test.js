'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const {collect} = require('../../frontend/js/voice-figures')
const tex = String.raw
const float = (caption,label) => tex`\begin{figure}\caption{`+caption+'}'+(label ? '\\label{'+label+'}' : '')+'\\end{figure}'

function fixture(files,main='main.tex') {
  const entries = Object.fromEntries(Object.entries(files).map(([path,text])=>[path,{text}]))
  const paths = []
  const get = path => {
    paths.push(path)
    return entries[path]
  }
  const read = extra => collect({main,files:Object.keys(files),get,...extra})
  return {paths,entries,read,get}
}

test('TeX order, long captions, literal assets, original offsets and cross-file references', async () => {
  const files = {
    'doc/main.tex':tex`\documentclass{article}\newif\ifcamera
\input{preamble}
\begin{document}
\section{Introduction}
See Figure~\ref{fig:plot} for the large model.
\input{./study}
\include{more/results.ltx}
\end{document}\input{unused}`,
    'doc/study.tex':tex`🥥 Intro.
\begin{figure*}[t]
\begin{subfigure}{.4\linewidth}
\includegraphics[width={.5\linewidth}]{figures/first.pdf}
\caption{Individual}\label{fig:part}
\end{subfigure}
\includegraphics*{second}
\caption[Short {]}] % a comment }
 {Result of \textbf{nested \emph{tests}} at 42\%.\label{fig:plot}}
\end{figure*} % end
\input{nested}`,
    'doc/nested.tex':float('Nested float.','fig:two'),
    'doc/more/results.ltx':float('Third.', 'fig:three')+
      '\nThis confirms \\cref{fig:plot,fig:two} for the pilot only.\n\nExtra notes.',
    'doc/unused.tex':'private','doc/preamble.tex':'private'
  }
  const {read,paths} = fixture(files,'doc/main.tex')
  const {figures,partial} = await read()
  assert.equal(partial,false)
  assert.deepEqual(paths,['doc/main.tex','doc/study.tex','doc/nested.tex','doc/more/results.ltx'])
  assert.deepEqual(figures.map(f=>f.caption),['Result of nested tests at 42%.','Nested float.','Third.'])
  const [f,g,h] = figures
  assert.equal(f.label,'fig:plot')
  assert.equal(f.shortCaption,'Short ]')
  assert.equal(f.path,'doc/study.tex')
  assert.deepEqual([f.line,f.captionLine,f.endLine],[2,8,10])
  assert.match(files[f.path].slice(f.at,f.end),/^\\begin\{figure\*\}.*\\end\{figure\*\}$/s)
  assert.deepEqual(f.assets,['figures/first.pdf','second'])
  assert.deepEqual(f.refs.map(r=>[r.path,r.line]),[['doc/main.tex',5],['doc/more/results.ltx',2]])
  assert.equal(g.refs.length,1)
  assert.equal(f.refs[0].single,true)
  assert.equal(f.refs[1].single,false)
  assert.equal(h.refs.length,0)
  assert.match(files[f.refs[0].path].slice(f.refs[0].at,f.refs[0].end).trim(),/^See Figure.*model\.$/)
  assert.match(f.refs[1].text,/pilot only/)
  assert.doesNotMatch(f.refs[1].text,/Extra notes/)
})

test('skip inactive, unrelated and private content, including macro replacement text and captions', async () => {
  const hidden = '\\input{other}'+float('Hidden','fig:hidden')
  const main = [
    '% '+hidden,'\\verb|'+hidden+'|','\\begin{verbatim}',hidden,'\\end{verbatim}',
    '\\iffalse\\iftrue'+hidden+'\\fi\\fi', '\\newcommand{\\foo}[1]{'+hidden+'}',
    '\\def\\foo#1{'+hidden+'}', '\\NewDocumentCommand\\foo{m}{'+hidden+'}',
    '\\newenvironment{foo}{'+hidden+'}{'+hidden+'}',
    '\\title{Private \\ref{fig:ok}}',
    '\\begin{table}\\caption{Private \\ref{fig:ok}}\\end{table}',
    '\\begin{figure}\\caption{Shown \\iffalse Private\\fi \\includegraphics[width={2cm}]{secret.jpg}}\\label{fig:ok}\\end{figure}',
    '\\includegraphics[width=.5\\linewidth]{secret.pdf} See \\autoref{fig:ok} for results. % hidden'
  ].join('\n')
  const {read,paths} = fixture({'main.tex':main, 'other.tex':'private'})
  const {figures,partial} = await read()
  assert.deepEqual(paths,['main.tex'])
  assert.equal(partial,false)
  assert.equal(figures.length,1)
  assert.equal(figures[0].caption,'Shown')
  assert.equal(figures[0].refs.length,1)
  assert.match(figures[0].refs[0].text,/results/)
  assert.doesNotMatch(JSON.stringify(figures[0].refs),/hidden|fig:ok|[Pp]rivate|secret/)
})

test('reject incomplete paths and dynamic includes, stop at cycles and duplicate labels', async () => {
  const {paths,read} = fixture({
    'main.tex':tex`\input{.secret}\input{../bad}\input{a.md}\input{\file}\input{/absolute}\input{child}`+
      float('Second','fig:same')+'See \\ref{fig:same}.',
    'child.tex':float('First','fig:same')+'\\input{child}',
    'a.md':'private','.secret.tex':'private','../bad.tex':'private','/absolute.tex':'private'
  })
  const result = await read()
  assert.deepEqual(paths,['main.tex','child.tex'])
  assert.equal(result.partial,true)
  assert.equal(result.figures.length,2)
  for (const f of result.figures) { assert.equal(f.label,''); assert.deepEqual(f.refs,[]) }
})

test('incomplete or unsupported figure structures do not yield confident source ordinals',async () => {
  for (const text of ['\\begin{figure}\\caption{Unfinished','\\begin{figure}\\caption{No end}',
    '\\begin{figure}\\caption*{Unnumbered}\\end{figure}', '\\captionof{figure}{Other}',
    '\\begin{figure}\\caption{First}\\caption{Second}\\end{figure}', '\\iffalse'+float('Inactive')]) {
    const {partial} = await fixture({'main.tex':text}).read()
    assert.equal(partial,true,text)
  }
})

test('a missing document body, filtered includes or dynamic conditions cannot expose unrelated files',async () => {
  for (const text of ['\\documentclass{article}\\input{other}',
    '\\documentclass{article}\\includeonly{a}\\begin{document}\\include{other}',
    '\\ifthenelse{\\equal{a}{b}}{\\input{other}}{\\input{a}}',
    '\\ifdefined\\flag\\input{other}\\fi']) {
    const {paths,read} = fixture({'main.tex':text,'other.tex':float('Private'),'a.tex':'Alternative.'})
    const {figures,partial} = await read()
    assert.equal(partial,true,text)
    assert.deepEqual(paths,['main.tex'])
    assert.deepEqual(figures,[])
  }
})

test('reuse parsed files while the parent changes, reject canceled and stale reads', async () => {
  const {get,read,entries,paths} = fixture({
    'main.tex':'\\input{a}\\input{b}',
    'a.tex':float('One.','f:a'),'b.tex':float('Two.','f:b')
  })
  assert.deepEqual((await read()).figures.map(f=>f.label),['f:a','f:b'])
  const parsed = entries['a.tex'].figureIndex
  assert.ok(parsed)
  entries['main.tex'] = {text:'\\input{b}\\input{a}'}
  assert.deepEqual((await read()).figures.map(f=>f.label),['f:b','f:a'])
  assert.equal(entries['a.tex'].figureIndex,parsed)
  get.verify = async () => false
  assert.deepEqual((await read()).figures,[])
  const ctrl = new AbortController()
  paths.length = 0
  const canceled = await read({signal:ctrl.signal,get:path=>{
    if (path === 'b.tex') ctrl.abort()
    return get(path)
  }})
  assert.ok(canceled.error)
  assert.deepEqual(canceled.figures,[])
  assert.deepEqual(paths,['main.tex','b.tex'])
})

test('cap source fan-out, per-label references, and file sizes', async () => {
  const children = Object.fromEntries(Array.from({length:100},(_,i)=>[i+'.tex',float('Chart','f:'+i)]))
  const main = 'See \\ref{f:0}.\n\n'.repeat(20)+Object.keys(children).map(p=>'\\input{'+p+'}').join('')
  const {read,paths} = fixture({'main.tex':main,...children})
  const {figures,partial} = await read()
  assert.equal(partial,true)
  assert.equal(paths.length,96)
  assert.equal(figures[0].refs.length,4)
  const huge = await fixture({'main.tex':'x'.repeat(1250001)+float('Too large.')}).read()
  assert.equal(huge.partial,true)
  assert.deepEqual(huge.figures,[])
})
