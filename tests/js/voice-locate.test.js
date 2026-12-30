'use strict'
const {test} = require('node:test')
const assert = require('node:assert/strict')
const {index,search} = require('../../frontend/js/voice-locate')

test('prefer an exact section and distinguish hiding a title from deleting the command', () => {
  const {deletionQuery} = require('../../frontend/js/voice-locate')
  for (const q of ['技术报告的主标题', '论文标题', 'Title', '整个标题。'])
    assert.equal(deletionQuery(q),'标题内容')
  for (const q of ['标题定义','标题命令','title definition','\\title','标题内容','标题的定义'])
    assert.equal(deletionQuery(q),q)
  const text = '\\section{Speech Results}\n\\section{Results}\n\\section{Inference}'
  const hits = search(index(text),'结果')
  assert.ok(hits[0].score > hits[1].score)
  assert.equal(text.slice(hits[0].start,hits[0].end),'\\section{Results}')
  assert.deepEqual(fixture(text)('推理'),['\\section{Inference}'])
})

function fixture(text) {
  const data = index(text)
  return query => search(data,query).map(({start,end}) => text.slice(start,end))
}

test('spoken title and title text refer to different, exact source ranges', () => {
  const command = '\\title [Short {]} title] % comment }\r\n  {A \\textbf{long}\r\n  title with \\{braces\\} \\%}'
  const find = fixture('🥥 中文\r\n  ' + command + '  % trailing\r\n\\maketitle\n\\section{Title}\n')
  for (const query of ['论文标题','主标题','标题定义','标题','标题的定义','整个标题定义','技术报告的标题',
    '\\title','\\title 的定义','title definition'])
    assert.deepEqual(find(query),[command],query)
  for (const query of ['论文标题文字','主标题的内容','标题文本','title text'])
    assert.deepEqual(find(query),['A \\textbf{long}\r\n  title with \\{braces\\} \\%'],query)
  assert.deepEqual(find('A long title with {braces} %'),[command])
  assert.deepEqual(find('章节标题'),['\\section{Title}'])
  assert.deepEqual(fixture('\\title{}')('标题内容'),[''])
})

test('ignore comments, literal commands, examples and replacement bodies', () => {
  const lines = [
    '% \\title{comment}', '\\\\title{escaped}', '\\\\% \\title{not visible}',
    '\\verb|\\title{literal}|', '\\verb*+\\title{ignored}+',
    '\\lstinline[language=TeX]!\\title{fake}!', '\\newcommand{\\example}[1]{\\title{demo}}',
    '\\titleformat{\\section}{\\large}{}{0pt}{}', '\\maketitle'
  ]
  for (const env of ['verbatim','verbatim*','Verbatim','lstlisting','minted','comment','filecontents*'])
    lines.push('\\begin{'+env+'}', '\\title{InsideBlock}', '\\end{'+env+'}')
  lines.push('\\% \\title{Actual} % \\title{not visible}', '\\begin{verbatim}', '\\title{remaining}')
  const find = fixture(lines.join('\n'))
  assert.deepEqual(find('title'),['\\title{Actual}'])
  for (const query of ['InsideBlock','not visible','remaining','literal','fake']) assert.deepEqual(find(query),[])
})

test('incomplete structures never select the remaining paper or fall back to a similar command', () => {
  for (const text of ['\\titleformat{...}', '\\maketitle', '\\title[unfinished{Title}', '\\title{unfinished',
    '\\title{broken\n\\begin{document}\nContents}', '\\title{bad\n\\author{Name}}',
    '\\title{\n\\section{Methods}}', '\\title{escaped\\}'])
    assert.deepEqual(search(index(text),'论文标题'),[],text)
  const find = fixture('\\title{unfinished\n\\section{Next}\n\\begin{abstract}More\n\\end{document}')
  assert.deepEqual(find('Next'),['\\section{Next}'])
  assert.deepEqual(find('摘要'),[])
})

test('a technical report can be addressed by heading, macro, label or abstract body', () => {
  const abstract = '\\begin{abstract}\n  A model.\\par Next paragraph.\n\\end{abstract}'
  const find = fixture([
    '\\def\\formula{x^2}', '\\title{Model~3 Technical Report}', abstract, '\\begin{document}',
    '\\maketitle', '\\section*{Introduction}', '\\section[Net]{Model Architecture}',
    '\\label{sec:architecture}', 'See \\ref{sec:architecture} and \\formula.', '\\end{document}'
  ].join('\n'))
  assert.deepEqual(find('model 3 technical report'),['\\title{Model~3 Technical Report}'])
  assert.deepEqual(find('论文摘要'),[abstract])
  assert.deepEqual(find('\\begin{abstract}'),[abstract])
  assert.deepEqual(find('摘要内容'),['A model.\\par Next paragraph.'])
  assert.deepEqual(find('引言'),['\\section*{Introduction}'])
  assert.deepEqual(find('模型架构'),['\\section[Net]{Model Architecture}'])
  assert.deepEqual(find('section'),['\\section*{Introduction}','\\section[Net]{Model Architecture}'])
  assert.deepEqual(find('sec:architecture'),['\\label{sec:architecture}'])
  assert.deepEqual(find('\\label{sec:architecture}'),['\\label{sec:architecture}'])
  assert.deepEqual(find('formula 的定义'),['\\def\\formula{x^2}'])
})

test('definitions preserve optional arguments, nesting and multiple candidates', () => {
  const commands = [
    '\\newcommand*{\\foo}[2][{a]}]{\\textbf{#1} #2}',
    '\\renewcommand\\foo[1]{A #1}',
    '\\def\\foo#1#2{(#1 + #2)}'
  ]
  const env = '\\begin{definition}[A name]\n\\begin{equation} x=1 \\end{equation}\n\\end{definition}'
  const find = fixture([...commands,env,'\\foo{abc}'].join('\n'))
  assert.deepEqual(find('\\foo'),commands)
  assert.deepEqual(find('定义'),[...commands,env])
  assert.deepEqual(find('定义环境'),[env])
  assert.deepEqual(find('equation'),['\\begin{equation} x=1 \\end{equation}'])
  assert.deepEqual(find('x=1'),['x=1'])
  assert.deepEqual(fixture('\\def\\foo{A name}\n\\title{\\foo}')('\\foo'),['\\def\\foo{A name}'])
  assert.deepEqual(fixture('\\newcommand{\\PaperTitle}{Nested {title}}')('标题定义'),['\\newcommand{\\PaperTitle}{Nested {title}}'])
})

test('ambiguous targets stay separate, sorted and isolated across repeated searches', () => {
  const source = '\\section{Local Memory}\nMemory A. Memory B.\n\\section{Global Memory}\n\\section{Results}'
  const data = index(source)
  const found = search(data,'memory')
  assert.deepEqual(found.map(h => h.kind), ['section','section','text','text'])
  assert.deepEqual(found.map(h => source.slice(h.start,h.end)),
    ['\\section{Local Memory}','\\section{Global Memory}','Memory','Memory'])
  assert.ok(found[0].score === found[1].score && found[0].score > found[2].score)
  found[0].start = -1
  assert.equal(search(data,'memory')[0].start,0)
  assert.equal(search(data,'results')[0].kind,'section')
  assert.deepEqual(search(data,'\\missing'),[])
})

test('literal fallback is bounded, ordered and uses source offsets with Unicode', () => {
  const text = '🥥 Token[3]  \\% token[3]\n% Token[3]\nToken[3]\n\\verb+Token[3]+'
  assert.deepEqual(fixture(text)('TOKEN[3]'),['Token[3]','token[3]','Token[3]'])
  assert.deepEqual(fixture('key~phrase key\nphrase')('key phrase'),['key~phrase','key\nphrase'])
  const repeated = index('term '.repeat(10000))
  assert.equal(search(repeated,'term').length,100)
  for (const input of [null,{},false,'  ','\0','.*','absent']) assert.deepEqual(search(repeated,input),[])
})

test('reject accidental placeholder insertions above the document class or in the preamble', () => {
  const {misplacedInsertion} = require('../../frontend/js/voice-locate')
  const tex = '% \\documentclass{fake}\n\\documentclass{article}\n\\begin{document}\nBody'
  const pos = tex.indexOf('\\begin{document}')
  assert.equal(misplacedInsertion(tex,0,'\\section{Your Section Title}\nYour section text here.'),true)
  assert.equal(misplacedInsertion(tex,0,'placeholder'),true)
  assert.equal(misplacedInsertion(tex,pos,'\\section{Test}'),true)
  assert.equal(misplacedInsertion(tex,pos,'\\title{Test}'),false)
  assert.equal(misplacedInsertion(tex,0,'% comment\n'),false)
  assert.equal(misplacedInsertion(tex,tex.length,'\\section{Test}'),false)
  assert.equal(misplacedInsertion('Child',0,'\\section{Test}'),false)
})
