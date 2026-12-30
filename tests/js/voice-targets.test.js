'use strict'
const {test} = require('node:test')
const assert = require('node:assert/strict')
const locate = require('../../frontend/js/voice-locate')
const {paths,scoped,search,isOrdinal} = require('../../frontend/js/voice-targets')
function fixture(source) {
  const data = locate.index(source)
  return q => search(data,q).map(({start,end}) => source.slice(start,end))
}

test('open only listed files, disambiguate basenames, and do not implicitly select an entire file', () => {
  const files = ['main.tex','intro.tex','parts/intro.tex','parts/second.ltx','other.bib','.old/main.tex']
  assert.equal(paths(files,'论文标题'),null)
  assert.deepEqual(paths(files,'main.tex'),[{path:'main.tex',line:null}])
  assert.deepEqual(paths(files,'./intro.tex'),[{path:'intro.tex',line:null}])
  assert.deepEqual(paths(files,'文件 intro.tex 第12行'),[{path:'intro.tex',line:12},{path:'parts/intro.tex',line:12}])
  assert.deepEqual(paths(files,'文件“parts/intro.tex”第十二行。'),[{path:'parts/intro.tex',line:12}])
  assert.deepEqual(paths(files,'parts\\second.ltx:53'),[{path:'parts/second.ltx',line:53}])
  for (const q of ['.old/main.tex','/main.tex','../main.tex','main.tex:0','missing.tex'])
    assert.deepEqual(paths(files,q),[])
})

test('a file and display can be specified in one instruction with no fallback to unrelated files', () => {
  const files = ['equations.tex','parts/equations.tex']
  assert.deepEqual(scoped(files,'equations.tex 的第二个公式'),{files,query:'第二个公式'})
  assert.deepEqual(scoped(files,'parts/equations.tex:公式:eq:p'),{files:files.slice(1),query:'公式:eq:p'})
  assert.deepEqual(scoped(files,'absent.tex 里面的引言'),{files:[],query:'引言'})
  const find = fixture('% $$ignored$$\n$$x^2$$\n\\[y^3\\]')
  assert.deepEqual(find('第一个公式'),['$$x^2$$'])
  assert.deepEqual(find('第二个公式'),['\\[y^3\\]'])
})

test('display ordinals use source order including unnumbered displays, never printed numbers', () => {
  const first = '\\[a+b=1\\]'
  const second = '\\begin{equation*}\nx=2\\tag{1}\n\\end{equation*}'
  const third = '\\begin{align}y&=3\\\\ z&=4\\end{align}'
  const source = ['% \\[ ignored \\]','\\begin{verbatim}\\[ a \\]\\end{verbatim}',
    '\\newcommand{\\fake}{\\[a\\]}','\\verb|\\[b\\]|','\\\\[2pt]',first,second,third].join('\n')
  const find = fixture(source)
  assert.ok(isOrdinal('第二个公式'))
  assert.ok(isOrdinal('当前文件的第2个公式'))
  assert.equal(isOrdinal('公式（2）'),false)
  assert.deepEqual(find('第一个公式'),[first])
  assert.deepEqual(find('第二个公式'),[second])
  assert.deepEqual(find('第3个行间公式'),[third])
  assert.deepEqual(find('公式'),[first,second,third])
  for (const key of ['公式(1)','公式2','公式（2）','第0个公式','第四个公式'])
    assert.deepEqual(find(key),[])
})

test('a formula label or literal selects its complete display, preserving other label targets', () => {
  const first = '\\begin{equation}\n\\label{eq:loss}\nx=\\frac{1}{2}\n\\end{equation}'
  const second = '\\begin{align*}\ny &= x^2 \\label{eq:power} \\\\\nz &= 3 \\label{eq:other}\n\\end{align*}'
  const third = '\\[E = mc^2\\]'
  const find = fixture(['\\section{Loss}\\label{sec:loss}',first,second,third,'See \\eqref{eq:loss}.'].join('\n'))
  for (const q of ['公式:eq:loss','eq:loss','\\label{eq:loss}','\\eqref{eq:loss}','x = \\frac{1}{2}'])
    assert.deepEqual(find(q),[first])
  for (const q of ['公式：eq:power','eq:other','公式:x^2','y &= x^2'])
    assert.deepEqual(find(q),[second])
  for (const q of ['E=mc^2','\\[E = mc^2\\]']) assert.deepEqual(find(q),[third])
  assert.deepEqual(find('sec:loss'),['\\label{sec:loss}'])
  assert.deepEqual(find('公式:sec:loss'),[])
  assert.deepEqual(find('公式:eq:missing'),[])
})

test('paragraph expansion preserves offsets and excludes unrelated markup and masked text', () => {
  const a = 'A line\r\ncontains a keyword.'
  const b = 'Other keyword here.'
  const source = ['\\section{Title}',a,'','% keyword',b,'\\end{document}'].join('\r\n')
  const find = fixture(source)
  assert.deepEqual(find('包含 keyword 的段落'),[a,b])
  assert.deepEqual(find('包含“a line contains”的段落'),[a])
  assert.deepEqual(find('Other 所在的段落'),[b])
  assert.deepEqual(fixture(' entire keyword text\n')('包含 keyword 的段落'),[])
})

test('retain existing title and ordinary keyword behavior and reject unfinished displays', () => {
  const source = '\\title{Demo}\\section{Methods}\nBody example.\\[ a=2\n\\section{Results}\\]'
  const data = locate.index(source)
  for (const q of ['标题定义','论文标题','标题文字','方法','example','\\section{Methods}'])
    assert.deepEqual(search(data,q),locate.search(data,q))
  assert.deepEqual(search(data,'第一个公式'),[])
})
