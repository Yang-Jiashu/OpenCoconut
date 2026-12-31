'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const {collect,check} = require('../../frontend/js/voice-evidence')
const {intent,explanation} = require('../../frontend/js/voice-agent')
const read = (files,opts={}) => collect({scope:'paper',files:Object.keys(files),main:'main.tex',
  path:'main.tex',read:name => files[name],...opts})
const body = result => result.sources.map(x => x.excerpt.text).join('\n')

test('explain and summarize are read-only even when routed as editing tasks', () => {
  for (const q of ['讲讲这个部分','这一块讲的是什么','概括一下这篇文章','请帮我讲解这段','总结本文','Explain this','summarize this']) {
    assert.equal(explanation(q),true,q)
    assert.equal(intent(q),'inspect',q)
  }
  assert.equal(explanation('把正文改成摘要'),false)
})

test('section includes nested inputs, not peers, private comments or hidden drafts', async () => {
  const files = {
    'main.tex':['\\section{Older}','Old data.','\\section{Experiment}','\\label{sec:e}',
      '\\input{study}','\\section{Results}','Peer text.'].join('\n'),
    'study.tex':['% ignore this','Measured 47\\% (n=20).','\\subsection{Protocol}',
      '\\iffalse Hidden \\iftrue Skip \\fi \\fi', '\\input{details.tex}'].join('\n'),
    'details.tex':'We used paired measurements.'
  }
  const start = files['main.tex'].indexOf('\\section{Experiment}')
  for (const scope of ['passage','section']) {
    const result = await read(files,{scope,start})
    assert.equal(result.scope,'section')
    assert.equal(result.sources[0].line,2)
    assert.equal(result.sources[0].path,'study.tex')
    assert.match(body(result),/47\\%/)
    assert.match(body(result),/paired measurements/)
    assert.doesNotMatch(body(result),/Hidden|Skip|ignore this|Peer|Old data/)
  }
})

test('a keyword receives its paragraph, a selection stays inside its exact boundaries', async () => {
  const source = 'Alpha and beta.\n\nRisk fell by 11 points, only in the pilot.\n\nNew private draft.'
  const start = source.indexOf('Risk'), end = start+4
  const files = {'main.tex':source}
  assert.equal(body(await read(files,{scope:'passage',start,end})),'Risk fell by 11 points, only in the pilot.')
  assert.equal(body(await read(files,{scope:'selection',start,end})),'Risk')
  assert.equal(body(await read(files,{scope:'passage',start:0,end:5})),'Alpha and beta.')
})

test('failed matches, empty headings, non-TeX and title-only manuscripts have no evidence', async () => {
  for (const [scope,source] of [['section','\\section{Title}\n% hidden\n\\section{Peer} Peer.'],
    ['selection','\\section{Title}'],['paper','\\title{Plausible title}\\begin{document}\\maketitle\\end{document}'],
    ['section','Unknown section'],['passage','\\documentclass{article}\n\\begin{document}Something']]) {
    const result = await read({'main.tex':source},{scope,end:source.length})
    assert.ok(result.error,source)
  }
  assert.ok((await read({'secret.txt':'Hidden text'},{main:'secret.txt'})).error)
})

test('whole paper follows only bounded literal TeX dependencies from the project root', async () => {
  const files = {
    'doc/paper.tex':['\\documentclass{report}','\\title{Pilot}','\\author{Identity}',
      '\\abstract{We test a new hypothesis.}','\\begin{document}',
      '\\newcommand{\\discard}{\\input{other}}','% \\input{other}',
      '\\begin{verbatim}\\input{other}\\end{verbatim}','\\iffalse\\input{other}\\fi',
      '\\input{../bad}','\\input{.secret}','\\input{/tmp/x}','\\input{bad.txt}',
      '\\includegraphics{secret.png}','\\include{intro}','\\input{conclusion.tex}',
      '\\end{document}','\\input{other}'].join('\n'),
    'doc/intro.tex':'\\section{Introduction}Our research question.\\input{intro}',
    'doc/conclusion.tex':'\\section{Conclusion}Reported 23\\% improvement on pilot data.',
    'doc/other.tex':'Other paper','doc/.secret.tex':'Hidden','doc/bad.txt':'Bad','draft.tex':'Unrelated'
  }
  const paths = []
  const result = await read(files,{main:'doc/paper.tex',read:path => { paths.push(path); return files[path] }})
  assert.deepEqual(paths,['doc/paper.tex','doc/intro.tex','doc/conclusion.tex'])
  assert.equal(result.partial,true)
  assert.deepEqual(result.sources.map(s => s.excerpt.role),['标题','摘要','引言','结论'])
  assert.doesNotMatch(body(result),/Bad|Unrelated|Other paper|Identity|secret|Hidden/)
})

test('long papers keep coverage and relevant details within the excerpt budget', async () => {
  const text = ['\\title{Test}','\\begin{document}','\\begin{abstract}Short abstract.\\end{abstract}',
    '\\section{Introduction}','Background. '.repeat(4000),
    '\\section{Methods}','We did the experiment. '.repeat(2500),'Special keyword zebrafish.',
    '\\section{Results}','Findings. '.repeat(2500),'\\section{Conclusion}','The effect was limited.','\\end{document}'].join('\n')
  const result = await read({'main.tex':text},{question:'怎么处理 zebrafish？'})
  assert.equal(result.partial,true)
  assert.ok(result.sources.length<=7)
  assert.ok(result.sources.reduce((n,s) => n+s.excerpt.text.length+(s.excerpt.heading || '').length,0)<=6000)
  assert.match(body(result),/zebrafish/)
  assert.doesNotMatch(body(result),/Short abstract|limited/)
  const overview = await read({'main.tex':text},{question:'概括全文'})
  assert.match(body(overview),/limited/)
  assert.match(body(overview),/Short abstract/)
})

test('a separate abstract file supplies actual findings, never an input command as evidence', async () => {
  const files = {'main.tex':'\\begin{document}\\begin{abstract}\\input{summary}\\end{abstract}\\end{document}',
    'summary.tex':'Tested on 32 samples.'}
  for (const scope of ['paper','passage']) {
    const result = await read(files,{scope,start:files['main.tex'].indexOf('abstract')})
    assert.equal(body(result),'Tested on 32 samples.')
    assert.equal(result.sources[0].excerpt.role,'摘要')
  }
  assert.ok((await read({'main.tex':'\\abstract{\\input{\\path}}'})).error)
})

test('stop before next include when canceled and never expose a half-read answer', async () => {
  const a = new AbortController(), paths = []
  const files = {'main.tex':'First.\\input{child}\\input{other}','child.tex':'Child','other.tex':'Other'}
  const result = await read(files,{signal:a.signal,read:async path => {
    paths.push(path)
    if (path === 'child.tex') a.abort()
    return files[path]
  }})
  assert.ok(result.error)
  assert.equal(result.sources,undefined)
  assert.deepEqual(paths,['main.tex','child.tex'])
})

test('the shipped plan demo preserves the cross-file equation and its caveat, excluding references', async () => {
  const fs = require('node:fs')
  const sample = name => fs.readFileSync(__dirname+'/../../tools/demo/plan/'+name,'utf8')
  const files = {'main.tex':sample('main.tex'),'equations.tex':sample('equations.tex')}
  const start = files['main.tex'].indexOf('simple cost model')
  const section = await read(files,{scope:'section',start})
  assert.ok(section.sources.some(s => s.path === 'equations.tex' &&
    s.excerpt.text.includes('\\begin{equation} f(x) = x^2 \\end{equation}')))
  assert.doesNotMatch(body(section),/not experimental/)
  const overview = body(await read(files))
  assert.match(overview,/not experimental/)
  assert.doesNotMatch(overview,/Fictional reference/)
})

test('mismatched numbers and source ids are explicit warnings, not hidden corrections', () => {
  const cited = [{id:'S1',text:'Sensitivity was 89.5\\% on 37 sensors.'}]
  assert.equal(check('S1 提到 37 个传感器，灵敏度为 89.5%。',cited),'')
  assert.match(check('S1 说用了 99 个传感器。',cited),/99/)
  assert.match(check('见 S9。',cited),/S9/)
})

test('fixed sections and paragraphs respect source order and skip later dependencies',async () => {
  const files = {
    'main.tex':'\\section*{Front} Overview.\n\\section{A} A.\n\\input{b}\n\\input{later}',
    'b.tex':'\\section{Second}\nFirst.\n\nExact text.\n\nThird.\n\\subsection{Details} Detail.\n\\section{New} Next.',
    'later.tex':'Unwanted.'
  }
  const paths = []
  for (const [parts,paragraph,expected] of [[[2],2,'Exact text.'],[[2,1],undefined,'Detail.']]) {
    const result = await read(files,{scope:'section',coordinate:{parts,paragraph},
      read:path=>{ paths.push(path); return files[path] }})
    assert.equal(body(result),expected)
    const [s] = result.sources
    assert.equal(s.path,'b.tex')
    assert.equal(files[s.path].slice(s.at,s.end).trim(),expected)
    if (paragraph) assert.equal(s.line,4)
  }
  assert.ok(!paths.includes('later.tex'))
  for (const paragraph of [0,4,90])
    assert.ok((await read(files,{scope:'section',coordinate:{parts:[2],paragraph}})).error)
})

test('line anchors use unmasked source even after a multi-line verbatim block',async () => {
  const text = '\\begin{verbatim}\na\nb\n\\end{verbatim}\n\\section{Method}\nA sentinel appears.'
  const hit = await read({'main.tex':text},{question:'sentinel'})
  assert.equal(hit.sources[0].line,6)
  assert.equal(hit.sources[0].at,text.indexOf('A sentinel'))
})

test('a heading can retrieve a child block that omits the name from its body',async () => {
  const files = {'main.tex':'\\section{Optimizer}\\input{training}\\section{Results} Control.',
    'training.tex':'We used AdamW.'}
  const result = await read(files,{question:'全文使用了什么优化器？'})
  assert.equal(body(result),'We used AdamW.')
  assert.equal(result.sources[0].path,'training.tex')
})

test('local search includes literal appendices but never expands the reader or follows end-of-document inputs',async () => {
  const files = {
    'main.tex':'\\begin{document}A control group.\\bibliography{refs}\\appendix\\input{details}\\end{document}\\input{draft}',
    'details.tex':'\\section{Extra} A sentinel cohort.\n\nDifferent measurements.',
    'draft.tex':'Another sentinel cohort.'
  }
  const options = {question:'sentinel'}
  assert.ok((await read(files,options)).error)
  const result = await read(files,{...options,search:true})
  assert.deepEqual(result.sources.map(s=>s.path),['details.tex'])
  assert.equal(body(result),'A sentinel cohort.')
})

test('the local match list can find a title, a common heading and an acronym without unrelated neighbours',async () => {
  const files = {'main.tex':'\\title{Deep dive}\\begin{document}\\section{Introduction}One cohort.'+
    '\\section{Results}We measured X.\n\nControl group.\\end{document}'}
  const matches = async question=>body(await read(files,{search:true,question}))
  assert.equal(await matches('deep dive'),'Deep dive')
  assert.equal(await matches('Results'),'We measured X.\nControl group.')
  assert.equal(await matches('X'),'We measured X.')
  assert.equal(await matches('neverhere'),'')
})

test('a targeted question beats role quotas and followups cannot cross a changed anchor', async () => {
  const files = {'main.tex':String.raw`\title{Pilot}
\abstract{A short abstract.}\begin{document}
\section{Introduction} Background.
\section{Method} Earlier method.
\section{Results} One result.
\section{Limitations} Limit only the other result.
\section{Conclusion} Unrelated final remark.
\section{Checks} The sentinel cohort used ice water.

However, only 37 samples were available.
\section{Control} Only 99 were excluded.
\end{document}`}
  const hit = await read(files,{question:'全文哪里提到了 sentinel？'})
  assert.match(hit.sources[0].excerpt.text,/sentinel/)
  assert.doesNotMatch(body(hit),/Unrelated|Background|99/)
  const next = await read(files,{question:'那有多少样本？',follow:hit.anchor})
  assert.match(body(next),/37/)
  assert.doesNotMatch(body(next),/99/)
  files['main.tex'] = files['main.tex'].replace('sentinel','updated')
  assert.ok((await read(files,{question:'那有多少？',follow:hit.anchor})).error)
  assert.ok((await read(files,{question:'全文的 xenograft 是什么？'})).error)
})
