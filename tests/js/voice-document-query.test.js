'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const {parse,parseParts} = require('../../frontend/js/voice-document-query')

test('links keep the physical page, label and a page-local ordinal', () => {
  for (const text of ['定位第一页里边的website那个链接','订位到第一页里边的Website那个链接。',
    '在第一页里面的那个 Website 链接你给我定位一下','帮我定位PDF第一页那一个website的链接',
    '在第一页帮我把Website的链接找出来','定位到第一页，帮我找它的官网链接','第一页的官网链接是什么？',
    '定位到第一页，然后找一下 Website 的那个超链接。','请帮我找一下首页上的官方网站',
    '首頁裡面的 Website 那個連結在哪裡？','第一业里面的 Web Site 连接在哪里',
    'Find the Website link on the first page','Where is the website on page 1?'])
    assert.deepEqual(parse(text),{kind:'link',page:1,query:'website'},text)
  assert.deepEqual(parse('第3页第二个链接'),{kind:'link',page:3,query:'',ordinal:2})
  assert.deepEqual(parse('Locate the second link on page one'),{kind:'link',page:1,query:'',ordinal:2})
  assert.deepEqual(parse('第十五页上面的 GitHub 链接'),{kind:'link',page:15,query:'GitHub'})
  assert.deepEqual(parse('这页的链接地址是什么？'),{kind:'link',currentPage:true,query:''})
  for (const current of [null,6])
    assert.deepEqual(parse('这一页的 Website 链接呢',current),{kind:'link',currentPage:true,query:'website'})
})

test('the bibliography is section-relative and independent of the first in-text citation', () => {
  for (const text of ['跳转到那个引用的第一页','跳到引用的第一页去','你把我跳转到参考文献的第一页','找到跳转到那个引用的第一页','跳转到引用的第一页',
    '引用的第一页','参考文献','引用','跳到文末的参考文献部分','参考文献的第一页在哪？',
    '参考文献从第几页开始？','Go to the first page of references','where is the bibliography?'])
    assert.deepEqual(parse(text),{kind:'bibliography',ordinal:1},text)
  for (const text of ['找一下引用的第二页','参考文献第 2 页','参考文献的第二页',
    'go to page two of the bibliography','second page of the references'])
    assert.deepEqual(parse(text),{kind:'bibliography',ordinal:2},text)
  for (const text of ['正文第一次引用文献的地方','跳到正文第一处引用','第一次正文引用',
    '论文正文里第一次出现的文献引用','Where is the first in-text citation?'])
    assert.deepEqual(parse(text),{kind:'citation'},text)
  for (const text of ['跳到正文第一处引用所指向的文末条目','跳转到证文第一次引用对应的文现条目。','正文首次引用对应哪篇参考文献','第一处引用对应的参考文献','第一次正文引用的文献条目',
      'Find the bibliography entry for the first citation'])
    assert.deepEqual(parse(text),{kind:'citationEntry'},text)
})

test('literal phrase queries preserve spelling and isolate page-like text in quotation marks', () => {
  assert.deepEqual(parse('在第一页找到“第七页”'),{kind:'text',page:1,query:'第七页'})
  assert.deepEqual(parse('请定位本页 “Scale, Data & AI”'),{kind:'text',currentPage:true,query:'Scale, Data & AI'})
  assert.deepEqual(parse('Find Llama Team on page 1'),{kind:'text',page:1,query:'Llama Team'})
  assert.deepEqual(parse('定位第 2 页的发布日期'),{kind:'text',page:2,query:'发布日期',field:true})
  assert.deepEqual(parse('第一页的 日期'),{kind:'text',page:1,query:'日期',field:true})
  assert.deepEqual(parse('找到第一页作者名'),{kind:'text',page:1,query:'作者名',field:true})
})

test('split provider arguments preserve the spoken target across repeated calls', () => {
  for (const q of ['第一页','跳到第一页','定位到第一页'])
    assert.deepEqual(parseParts('参考文献',q),{kind:'bibliography',ordinal:1})
  for (const [hint,question] of [['第一页','Website 链接在哪里'],['第一页的 Website 链接','在哪里'],
    ['第 2 页','第一页的 Website 链接在哪里'],['当前位置','第一页里边的website那个链接']])
    assert.deepEqual(parseParts(hint,question),{kind:'link',page:1,query:'website'})
  assert.deepEqual(parseParts('第一页','这页的链接呢'),{kind:'link',currentPage:true,query:''})
  assert.equal(parseParts('第一页','翻到第二页'),null)
  assert.equal(parseParts('参考文献','修改引用格式'),null)
  assert.equal(parseParts('第一页的Website链接','讲解这段'),null)
})

test('unresolved addresses, unrelated reading and editing do not turn into a jump', () => {
  for (const text of ['第一页和第二页的链接','第1到3页的链接','第零页的链接','参考文献第0页',
    '第一页第几个链接','第1页的引用','第一页的第一个和第二个链接'])
    assert.ok(parse(text)?.error,text)
  for (const text of ['定位第一页','跳到第三页','翻到第一页，看左上角的 Meta logo','第一页的标题是什么',
    '第一页第一个图和第一个表有什么内容','请定位第一页公式','正文哪里引用过图 7？','第一条参考文献',
    '修改第二页的链接','不要跳转到参考文献','定位到第一页，删除Website链接','查找参考文献然后编译',
    '把第一页的链接放大','删除第一页的官网链接并确认','在第一页插入链接','查找 Website.tex','',
    'where does the paper cite Figure 2?','Delete the Website link on page 1',null,'a'.repeat(601)])
    assert.equal(parse(text),null,text)
})

test('local ASR errors stay confined to read-only address routing', () => {
  const {heard,resolveQuestion} = require('../../frontend/js/voice-intent')
  for (const [text,expected] of [
    ['请订为到第一业的Web site 链接。',{kind:'link',page:1,query:'website'}],
    ['跳转到参考文现的第一页',{kind:'bibliography',ordinal:1}],
    ['參考文縣第二頁。',{kind:'bibliography',ordinal:2}],
    ['跳转到证文第一次引用对应的文现条目。',{kind:'citationEntry'}]
  ]) {
    assert.deepEqual(heard(text).target.document,expected,text)
    assert.deepEqual(resolveQuestion('',text).target.document,expected,text)
  }
  assert.equal(parse('删除第一页的 Website 链接'),null)
  assert.equal(parse('定位第一页的“文现条目”').query,'文现条目')
})

test('page-local phrases keep Chinese nouns without requiring dictated quotes', () => {
  const {heard} = require('../../frontend/js/voice-intent')
  for (const [q,query] of [
    ['帮我定位第一页的研究背景','研究背景'],
    ['在第一页找到数据预处理','数据预处理'],
    ['跳到第1页的多模态实验','多模态实验'],
    ['搜索第一页里面的模型 A 的性能','模型A的性能'],
    ['在第一页高亮“第三页”','第三页'],
    ['找下第1页的中文文本','中文文本'],
    ['在第1页查找上海大学','上海大学'],
    ['请在第一页中查找内容理解','内容理解']
  ]) {
    const target = {kind:'text',page:1,query}
    assert.deepEqual(parse(q),target,q)
    assert.deepEqual(heard(q)?.target.document,target,q)
  }
  for (const q of ['定位第一页','第一页的实验讲了什么','定位到第一页然后解释这页','定位第一页的左上角',
    '跳到第一页看看图表','翻到第二页删除链接','定位第3页的公式','定位第一页第三段','定位第一页的图一',
    '定位到第7页，再确认修改','在本页查找 main.tex','请定位第2页的选中内容','跳转到第一页的右下角标志',
    '打开第一页','看一下第一页','定位第一页，然后结束','跳到第一页，再回退']) assert.equal(parse(q),null,q)
})

test('physical-page and body-relative citation addresses do not imply a bibliography page', () => {
  for (const q of ['跳到第一页的第一个引用','定位第一页的第一处文献引用','第1页第一条引文','First citation on page 1'])
    assert.deepEqual(parse(q),{kind:'citation',page:1,ordinal:1},q)
  assert.deepEqual(parse('正文第二次引用'),{kind:'citation',ordinal:2})
  assert.deepEqual(parse('定位本页第三处引文'),{kind:'citation',currentPage:true,ordinal:3})
  assert.deepEqual(parse('定位第二页的第三处引用对应的文末条目'),{kind:'citationEntry',page:2,ordinal:3})
  assert.deepEqual(parseParts('第十二页','第一处引用'),{kind:'citation',page:12,ordinal:1})
  assert.equal(parse('第一条参考文献'),null)
  assert.ok(parse('定位第3页和第4页第一处引用').error)
})
