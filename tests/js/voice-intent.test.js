'use strict'
const {route,visual,allows,heard,logo,logoParts,logoTerms,resolveQuestion,pageViewRequested,editRequest} = require('../../frontend/js/voice-intent')
const test = require('node:test')
const assert = require('node:assert/strict')

test('polite commands and look-then-edit turns win over page questions without authorizing a write', () => {
  const prior = {page:2,region:'top-left'}
  for (const [input,target,instruction] of [
    ['能帮我把论文标题改成 Coastal Drift 吗？','标题内容','把论文标题改成 Coastal Drift'],
    ['标题改成 New Abstract','标题内容','标题改成 New Abstract'],
    ['能不能改下文章的标题？','标题内容','改下文章的标题'],
    ['请先看一下第一页，再把标题改为 Sea Ice。','标题内容','把标题改为 Sea Ice'],
    ['先定位到标题，然后改成“什么是 AI？”','标题内容','改成“什么是 AI？”'],
    ['把第一个公式里的平方改成立方','第一个公式','把第一个公式里的平方改成立方'],
    ['先找到第二个公式，再把平方改成立方','第二个公式','把平方改成立方'],
    ['能把选中公式里的平方改成立方吗？','选区','把选中公式里的平方改成立方'],
    ['帮我润色一下这段吧','选区','润色一下这段'],
    ['把 PDF 中选中的这段改写一下','PDF选区','把 PDF 中选中的这段改写一下'],
    ['把第二页的第一段缩短一点','第二页第一段','把第二页的第一段缩短一点'],
    ['请调整公式 eq:MixedCase 的格式','eq:MixedCase','调整公式 eq:MixedCase 的格式'],
    ['帮我重写一下摘要','摘要内容','重写一下摘要'],
    ['Could you please polish the selected paragraph?','选区','polish the selected paragraph']
  ]) {
    assert.deepEqual(editRequest(input,'旧选区'),{target,instruction},input)
    const intent = heard(input,'全文',prior)
    assert.equal(intent.kind,'editing',input)
    assert.equal(visual(input,prior),null,input)
    assert.equal(resolveQuestion('当前位置',input,prior,{page:1}),null,input)
    assert.ok(!allows(intent,'review_edit',{phrase:'确认'}))
    assert.ok(!allows(intent,'propose_delete',{}))
  }
})

test('an unaddressed revision may use a supplied hint but explicit addresses do not reuse stale ranges', () => {
  assert.deepEqual(editRequest('再润色一下','chapters/Intro.tex:3'),
    {target:'chapters/Intro.tex:3',instruction:'再润色一下'})
  assert.deepEqual(editRequest('改为 Coastal Drift','论文标题'),{target:'标题内容',instruction:'改为 Coastal Drift'})
  assert.equal(editRequest('精简一点').target,'')
  assert.equal(editRequest('改一下','x'.repeat(121)).target,'')
  for (const input of ['请把第一节的标题改成英文','请修改第一页的图标','先改标题再改摘要',
      '把标题改成 New，再把摘要翻译成中文','标题改为 Green，摘要改为 Blue',
      '把图二的标题改成 Delta','请修改第五页的第一个公式','修改第三页的标题'])
    assert.equal(editRequest(input,'选区').target,'',input)
  assert.deepEqual(editRequest('把论文标题删掉'),{target:'标题内容',instruction:'删除'})
  assert.deepEqual(editRequest('删除标题定义'),{target:'标题定义',instruction:'删除'})
  assert.equal(editRequest('删除标题里的最后一个词').instruction,'删除标题里的最后一个词')
  assert.ok(!allows(route('删除标题里的最后一个词'),'propose_delete',{}))
})

test('advice, negation, capability, inspection and review turns do not become edits', () => {
  for (const input of ['能修改吗？','标题应该怎么改？','你只能讲解，不能修改吗？','你把标题改成什么了？',
      '有没有标题修改建议？','标题改过吗','怎么改第一条公式？','先不要修改标题','不修改论文标题',
      '你别给我把这段改了','我只是想知道怎么修改','把第一段讲清楚','解释标题修改后的含义',
      '第一页提到了优化算法吗？','确认修改','取消修改','撤销修改','放弃修改','回退','重做',
      '去掉第一页左上角的 Meta logo','删除第一页的标志','Do not rewrite the title',
      '请读出“把标题改成演示”','把“删除标题”解释一下','你有编辑功能吗？',
      'Should I edit the title?',null,'','编辑'+ 'x'.repeat(600)]) {
    assert.equal(editRequest(input,'选区'),null,input)
    assert.notEqual(route(input).kind,'editing',input)
  }
})

test('short Mandarin page requests survive local ASR without turning navigation or opt-outs into image grants', () => {
  for (const [text,page] of [['看第一耶。',1],['请帮我看一下第一诶。',1],['幫我把第一頁截個圖。',1],['看第二頁。',2],['刊第2頁。',2]]) {
    const intent = heard(text)
    assert.equal(intent.kind,'visual',text)
    assert.equal(intent.target.page,page)
    assert.equal(pageViewRequested(intent.question),true)
  }
  for (const text of ['翻倒第一耶。','翻到第一页','看第一頁，不要發圖。','看第一章','我读了第一夜']) {
    assert.equal(pageViewRequested(heard(text).question),false,text)
  }
  assert.equal(heard('看第一頁，不要發圖。').noImage,true)
})

test('the parent of a corner survives tool hints and explicit changes of scope', () => {
  const page = {page:1,ask:'visual',region:'top-right'}
  const previous = {page:6,figure:1,region:'bottom-right'}
  for (const q of ['第一页右上角的图标是什么','首页右上角的图片','第一页第一个图标在右上角吗'])
    assert.deepEqual(resolveQuestion('图1',q,previous).target,page,q)
  for (const q of ['第一页图上的右上角','第一页那张图右上角是啥','第一页图像右上角是什么',
    '第一页那个图，它右上角什么颜色','What is in the upper right of the figure on page one?'])
    for (const hint of ['图1','main.tex','本节','第三页左上角'])
      assert.deepEqual(resolveQuestion(hint,q,previous).target,{...page,pageFigure:true},q)
  assert.deepEqual(resolveQuestion('','第一页第二张图的右上角',previous).target,{...page,ordinal:2})
  assert.deepEqual(resolveQuestion('','第一页图2右上角',previous).target,{...page,figure:2})
  assert.deepEqual(resolveQuestion('图1','那它左上角呢？',previous).target,
    {page:6,figure:1,ask:'visual',region:'top-left',followup:true})
  assert.deepEqual(resolveQuestion('图9','那它的图注呢？',previous).target,
    {page:6,figure:1,ask:'caption',followup:true})
  assert.deepEqual(resolveQuestion('图9','图2的右上角呢？',previous).target,
    {figure:2,ask:'visual',region:'top-right'})
  assert.deepEqual(resolveQuestion('第一页','第二张图的右上角',previous).target,{...page,ordinal:2})
  assert.ok(resolveQuestion('','第一页图的左上角和右上角各有什么？').target.error)
  assert.equal(logo('去掉第一页图上右上角的 Meta logo').pageFigure,true)
  assert.equal(logo('去掉第一页右上角的 Meta logo').pageFigure,undefined)
  assert.equal(logo('去掉第一页第二张图右上角的 Meta logo').ordinal,2)
})

test('a pending clarification preserves the page, region and refusal to share pixels', () => {
  const pendingFigure = {ask:'visual',region:'top-right',question:'第二页图的右上角？不要发图',noImage:true}
  const prior = {page:2,pendingFigure}
  for (const [q,choice] of [['第二张',{ordinal:2}],['就是第二张图',{ordinal:2}],['图九',{figure:9}],
    ['the second one',{ordinal:2}],['Figure 9',{figure:9}]]) {
    assert.deepEqual(resolveQuestion('图1',q,prior),{kind:'visual',question:pendingFigure.question,noImage:true,
      target:{page:2,ask:'visual',region:'top-right',...choice}})
  }
  assert.equal(resolveQuestion('','第二张',null)?.target?.page,undefined)
  assert.equal(resolveQuestion('','删除第二张',prior),null)
  assert.deepEqual(resolveQuestion('','第三页右下角呢',prior).target,{page:3,ask:'visual',region:'bottom-right'})
})

test('logo removal is limited to a single explicit corner and never borrows a prior image', () => {
  for (const q of ['去掉第一页左上角的 Meta logo','帮我把首页左上角 Meta 的标志删掉',
      '隐藏第 1 页左上方的 Meta 徽标','Remove the Meta logo in the top left corner of page 1']) {
    assert.deepEqual(logo(q),{page:1,region:'top-left',brand:'meta'})
    assert.deepEqual(heard(q),{kind:'action',name:'propose_delete',args:{query:q}})
  }
  assert.equal(logo('第2页右下角的logo',true).page,2)
  assert.equal(logo('移除本页右上角的标志').region,'top-right')
  assert.equal(logo('第一页左上角的品牌 logo 是什么'),null)
  for (const q of ['删掉那个logo','删除第一页的标志','删除第一页和第二页右下角标志',
      '删第一页左上和右上角的logo','不要删第一页左上角logo','怎么去掉第一页左上角logo？',
      '删除第1页左上角标志，不要发图','删除第1页左上角logo文件']) {
    assert.ok(logo(q,true)?.error,q)
    assert.notEqual(heard(q,'',{page:1,region:'top-left'}).name,'propose_delete')
  }
})

test('a spoken brand and bare corner bind to the visible page only', () => {
  for (const q of ['删掉左下角的麦塔标志','去掉左下角的麦 塔 logo。','帮我把左下角的 Meta 标志删掉']) {
    assert.deepEqual(logo(q),{page:null,region:'bottom-left',brand:'meta'})
    assert.deepEqual(heard(q,'',{page:88}),{kind:'action',name:'propose_delete',args:{query:q}})
  }
  assert.deepEqual(logo('请删除第一页左上角的迈塔标志'),{page:1,region:'top-left',brand:'meta'})
  for (const q of ['删除上一页左下角的麦塔标志','删除下一页左下角的麦塔标志','删除第几页左下角的麦塔标志',
    '删除图中左下角的麦塔标志','不要删左下角的麦塔标志','删除屏幕左上角的麦塔标志',
    '删掉左下角的麦塔标志和标题','删掉左下角的麦塔标志，确认','删除左下角的麦塔标志，不用发图']) {
    assert.ok(logo(q,true)?.error,q)
    assert.notEqual(heard(q).name,'propose_delete')
  }
})

test('a corner correction needs an explicit edit and a matching clarification, never an approval', () => {
  const address = {page:null,region:'top-left',brand:'meta'}
  const resolve = region => region === address.region && address
  const phrase = '对，删掉左上角那个。'
  assert.equal(logo(phrase,false,null,resolve),address)
  assert.equal(logo('左上角那个',true,null,resolve),address)
  assert.equal(logo('左上角那个',false,null,resolve),null)
  assert.ok(logo(phrase)?.error)
  assert.ok(logo('删掉右上角那个',false,null,resolve)?.error)
  for (const text of ['对','确认','左上角','不要删掉左上角那个','删掉左上角那个？','删掉左上角那个，然后确认']) {
    logo(text,false,null,()=>assert.fail(text))
  }
})

test('only an explicit reference to the just-identified logo may request its verified address', () => {
  const mark = {page:1,region:'top-left',brand:'meta'}
  for (const text of ['删掉那个标志','删除那个 logo。','请帮我把刚才那个标志去掉','把这个图标隐藏']) {
    assert.equal(logo(text,false,() => mark),mark,text)
    assert.ok(logo(text,false,() => null).error,text)
  }
  assert.equal(logo('那个标志',true,() => mark),mark)
  for (const text of ['那个标志','别删掉那个标志','删掉那个标志？','删掉那个标志，不发图','删除所有标志',
      '删掉那个标志和标题','删掉标志','删除第一页的标志','删掉那个标志，确认','删掉那个 logo 文件',
      '删掉那个 Meta 标志','帮我删掉图上的标志','隐藏第二页右上角标志'])
    logo(text,false,() => assert.fail(text))
})

test('joined brand and logo retain the brand and the same deletion constraints', () => {
  for (const [name,brand] of [['MetaLogo','meta'],['metalogo','meta'],['Studio7LOGO','studio7'],
      ['Ocean LabLogo','oceanlab'],['ＭｅｔａＬｏｇｏ','meta']]) {
    const q = '删掉第一页左上角的'+name
    assert.deepEqual(logo(q),{page:1,region:'top-left',brand},q)
    assert.deepEqual(heard(q),{kind:'action',name:'propose_delete',args:{query:q}})
  }
  assert.equal(logo('第2页右下角的MetaLogo',true).brand,'meta')
  assert.equal(logo('移除第一页左上角的LogoWorks标志').brand,'logoworks')
  assert.equal(logo('第一页左上角的MetaLogo是什么？'),null)
  for (const q of ['不要删第一页左上角的MetaLogo','删除第一页左上角MetaLogo和OtherLogo',
      '删掉第一页左上角和右上角的MetaLogo','移除第一页左上角的MetaLogo，不要发图']) {
    assert.ok(logo(q,true)?.error,q)
    assert.notEqual(heard(q,'',{page:1,region:'top-left'}).name,'propose_delete')
  }
})

test('spoken questions resolve local scope before the provider can choose a tool', () => {
  for (const [q,target] of [
    ['请问这一节讲了什么？','本节'],['这部分是什么意思？','当前位置'],
    ['这篇论文的这一节讲的是什么？','本节'],['请问文章讲了什么？','全文'],
    ['这篇论文的摘要主要讲了什么？','摘要'],['帮我把这一部分讲清楚','当前位置'],
    ['定位到预训练，然后告诉我这一节讲了什么','预训练'],
    ['explain the Calibration section of this paper','Calibration'],
    ['定位到 Calibration，然后讲讲这里','Calibration'],['介绍一下方法这一节','方法'],
    ['explain the Calibration section','Calibration'],['刚才定位的这里讲什么？','当前位置'],
    ['请帮我概括一下这篇论文的主要内容。','全文'],['这篇文章的主要贡献是什么？','全文'],
    ['解释第二个公式','第二个公式'],['那有什么局限？','全文']
  ]) {
    const turn = route(q,'全文')
    assert.equal(turn.kind,'question',q)
    assert.equal(turn.target,target,q)
    for (const tool of ['propose_edit','propose_delete','history_edit','review_edit','rewrite_selection','paper_task'])
      assert.equal(allows(turn,tool,{}),false)
  }
})

test('narrow controls cannot become arbitrary edits, disclosures or approvals', () => {
  for (const [q,name,args] of [
    ['翻到第十二页','show_page',{page:12}],['请查找 Calibration','locate_source',{query:'Calibration'}],
    ['下一段','share_adjacent_paragraph',{direction:'next'}],['暂停计划','plan_control',{action:'pause'}],
    ['放大','zoom_pdf',{action:'in'}],['编译成功了吗','get_status',{}]
  ]) {
    const turn = route(q)
    assert.deepEqual(turn,{kind:'action',name,args})
    for (const tool of ['share_paragraph','rewrite_selection','propose_edit','review_edit','paper_task'])
      assert.equal(allows(turn,tool,{}),false)
  }
  for (const q of ['别确认','确认？','先不要删除','撤销吗？','',null]) {
    assert.equal(allows(route(q),'review_edit',{phrase:'确认'}),false)
    assert.equal(allows(route(q),'propose_delete',{}),false)
  }
})

test('explicit structure, page prose and graphical regions go to separate readers', () => {
  for (const [q,target] of [
    ['第十二节第二段讲了什么？','第十二节第二段'],
    ['解释第3.2节的内容','第3.2节'],
    ['Explain section 7.1 paragraph 2','section 7.1 paragraph 2'],
    ['解释study.tex第十行','study.tex:10'],
    ['全文哪里提到了 calibration？','全文']
  ]) assert.equal(route(q).target,target,q)
  assert.equal(route('定位到第二节第二段').name,'locate_source')
  assert.equal(route('第 73 页讲了什么？').target.ask,'text')
  assert.equal(route('第 73 页讲了什么？').target.query,'讲了什么?')
  assert.equal(route('第73页第二段讲了什么？').target.paragraph,2)
  assert.equal(route('What does page 84 discuss?').target.ask,'text')
  assert.deepEqual(route('那准确率是多少？','',{page:84,prose:true}).target,
    {ask:'text',page:84,followup:true,query:'准确率是多少?'})
  assert.equal(route('第 73 页有哪些图标？').target.ask,'visual')
  assert.equal(route('图二在第几页？').target.ask,'page')
  assert.equal(route('翻到第十二页').name,'show_page')
})

test('a standalone end command permits only hangup, not questions or sentences about the paper', () => {
  for (const phrase of ['结束','结束。','结束通话','结束对话','挂断']) {
    const intent = heard(phrase)
    assert.equal(intent.kind,'end',phrase)
    assert.ok(allows(intent,'end_call',{phrase}))
    assert.ok(!allows(intent,'review_edit',{phrase:'确认'}))
  }
  for (const phrase of ['结束？','要结束吗','不要结束','结束这一段','结束后再编译','hang up?'])
    assert.ok(!allows(heard(phrase),'end_call',{phrase:'结束'}),phrase)
})

test('local speech and a matching model operation must agree on history and review direction', () => {
  for (const [said,op,yes,no] of [
    ['撤销','history_edit','请撤销','请重做'],['重做','history_edit','重做','撤销'],
    ['确认','review_edit','确认','放弃'],['放弃','review_edit','放弃','确认']
  ]) {
    const turn = route(said)
    assert.ok(allows(turn,op,{phrase:yes}))
    assert.ok(!allows(turn,op,{phrase:no}))
    assert.ok(!allows(turn,'paper_task',{}))
  }
  assert.ok(!allows(route('撤销'),'history_edit',{phrase:'回到上一版'}))
  assert.ok(!allows(route('润色这段'),'paper_task',{instruction:'讲解整篇论文'}))
  assert.ok(allows(route('把平方改成立方'),'paper_task',{instruction:'平方改成立方'}))
})

test('figure numbers, reading order and physical page numbers are different visual requests', () => {
  for (const [q,expected] of [
    ['第一个图',{ordinal:1,ask:'explain'}],
    ['请把第一张图中的图标讲清楚',{ordinal:1}],
    ['第二幅图上面对应的信息是什么？',{ordinal:2,ask:'explain'}],
    ['图二显示了哪些结果？',{figure:2,ask:'explain'}],
    ['图七的图片路径是什么？',{figure:7,ask:'asset'}],
    ['正文哪里引用了图7？',{figure:7,ask:'references'}],
    ['定位到第一张图的源码',{ordinal:1,ask:'source'}],
    ['找到图1的图注定义',{figure:1,ask:'source'}],
    ['图7在哪个 TeX 文件？',{figure:7,ask:'source'}],
    ['图一在哪一页？',{figure:1,ask:'page'}],
    ['图一在哪？',{figure:1,ask:'page'}],
    ['图一的图注有没有提到 Logo？',{figure:1,ask:'caption'}],
    ['图1的图注提到了哪些曲线？',{figure:1,ask:'caption'}],
    ['图一在哪一页，右上角是哪个 logo？',{figure:1,region:'top-right'}],
    ['第一张图上面那行写的什么？',{ordinal:1,ask:'above'}],
    ['这篇论文第十二个图在第几页？',{ordinal:12,ask:'page'}],
    ['跳到图 ６。',{figure:6,ask:'locate'}],
    ['图3的图注写了什么？',{figure:3,ask:'caption'}],
    ['第4页第2张图上方的文字写了什么',{page:4,ordinal:2,ask:'above'}],
    ['第三页左上角是哪个 logo',{page:3,region:'top-left'}],
    ['这篇论文第3页的右下角是什么？',{page:3,region:'bottom-right'}],
    ['图 2(b) 右下角的小图标什么意思',{figure:2,region:'bottom-right'}],
    ['这一页上第一个图标是什么意思？',{currentPage:true}],
    ['这一页第一个图的图例呢？',{currentPage:true,ordinal:1}],
    ['第一百零二页顶部标识是什么？',{page:102,region:'top'}],
    ['第一页中间的箭头指向什么',{page:1,region:'center'}],
    ['Where is Figure 5?',{figure:5,ask:'page'}],
    ['What does the first diagram on page seven depict?',{page:7,ordinal:1,ask:'explain'}],
    ['What is the logo in the top right of Fig. 2?',{figure:2,region:'top-right'}],
    ['Read the paragraph above Figure 3.',{figure:3,ask:'above'}],
    ['What is the caption of the 2nd figure on page 10?',{page:10,ordinal:2,ask:'caption'}]
  ]) {
    const turn = route(q,'全文',{page:9,figure:8,region:'top-right'})
    assert.deepEqual(turn,{kind:'visual',question:q,target:{ask:'visual',...expected}},q)
    assert.deepEqual(turn,visual(q),q)
    for (const tool of ['paper_task','locate_source','propose_edit','review_edit','history_edit','explain_paper'])
      assert.equal(allows(turn,tool,{}),false,q)
  }
})

test('local Whisper variants recover only read-only figure questions', () => {
  for (const [input,target] of [
    ['请问第一张图在哪一夜?',{ordinal:1,ask:'page'}],
    ['請問第一張圖在哪裏?',{ordinal:1,ask:'page'}],
    ['請問第一章譜在哪一夜?',{ordinal:1,ask:'page'}],
    ['突2右上角的图标是什么?',{figure:2,region:'top-right'}],
    ['土二右上角的图标是什么?',{figure:2,region:'top-right'}],
    ['第三頁左上角是哪個標誌?',{page:3,region:'top-left'}],
    ['第一张图的图柱是什么?',{ordinal:1,ask:'caption'}]
  ]) assert.deepEqual(heard(input).target,{ask:'visual',...target})
  for (const input of ['确认','把第一张图的图柱改成红色','删除第三页','哪一夜？','翻到第三頁'])
    assert.deepEqual(heard(input),route(input))
  for (const input of ['途儿3右上角的图标','第六夜右上角的标志','上一张图的图例呢？']) {
    const {target} = heard(input,'',{page:1,figure:1})
    assert.ok(target.error && !target.page && !target.figure, input)
  }
})

test('followups keep the resolved figure and page until a new explicit target is given', () => {
  const prior = Object.freeze({page:8,figure:5,ordinal:2,region:'bottom-left'})
  for (const [q,target] of [
    ['那它右上角呢？',{followup:true,page:8,figure:5,region:'top-right'}],
    ['那它上面对应的信息呢？',{followup:true,page:8,figure:5,region:'bottom-left'}],
    ['这张图主要讲什么？',{followup:true,page:8,figure:5,ask:'explain'}],
    ['那它用的哪个图片文件？',{followup:true,page:8,figure:5,ask:'asset'}],
    ['请问它用的图片文件是哪个？',{followup:true,page:8,figure:5,ask:'asset'}],
    ['麻烦帮我打开它的源代码',{followup:true,page:8,figure:5,ask:'source'}],
    ['请问它的代码在哪一行？',{followup:true,page:8,figure:5,ask:'source'}],
    ['它的标题呢？',{followup:true,page:8,figure:5,ask:'caption'}],
    ['那上面的那段文字呢',{followup:true,page:8,figure:5,ask:'above'}],
    ['它在第几页？',{followup:true,page:8,figure:5,ask:'page'}],
    ['这个图标代表什么？',{followup:true,page:8,figure:5,region:'bottom-left'}],
    ['这个图的图注呢',{followup:true,page:8,figure:5,ask:'caption'}],
    ['这页上的 logo 是什么？',{currentPage:true}],
    ['第二张图呢？',{ordinal:2,ask:'explain'}],
    ['那第二页右边是什么呢？',{page:2,region:'right'}],
    ['What about the upper left corner?',{followup:true,page:8,figure:5,region:'top-left'}]
  ]) assert.deepEqual(route(q,'当前位置',prior).target,{ask:'visual',...target},q)
})

test('unknown visual targets require a clarification instead of using the cursor or the wrong page', () => {
  for (const q of ['第几页上哪个logo','整个图哪一页上面哪个 logo','这个图标代表什么？','这张图讲了什么？',
    '图1和图2的区别是什么','图1.2的图例','图一和二有什么区别','第几张图讲的是什么','第2页和第3页的图标','图0是什么？','第零页左下角有什么？']) {
    const turn = route(q)
    assert.equal(turn.kind,'visual',q)
    assert.ok(turn.target.error,q)
    assert.equal(turn.target.page,undefined,q)
    assert.equal(turn.target.figure,undefined,q)
  }
})

test('an explicit instruction to keep images local survives routing and local transcription', () => {
  for (const q of ['图1右上角的logo是什么？不要发图','图1上方写了什么？不上传图片',
    '图1的图例是什么？不要把图片发出去','图一右上角是什么？不要上传给模型','图2的Logo是什么？不用视觉模型',
    '图1的图例呢？不要发这张图','图一中的图标是什么？只查源码','What is the logo in Fig. 1? Do not send the image.']) {
    assert.equal(route(q).noImage,true,q)
    assert.equal(heard(q).noImage,true,q)
  }
})

test('visual references never take over editor controls, source requests or unrelated questions', () => {
  const prior = {page:2,figure:4}
  for (const [q,kind] of [
    ['第三页','action'],['翻到第一百一十一页','action'],['定位到图注','action'],
    ['定位到 logo.png','action'],['定位到 fig:overview','action'],
    ['把图1的图注改成英文','editing'],['请删除第一张图','editing'],['重写第二张图的说明','editing'],
    ['别删除第三张图','unclear'],['确认','review'],['撤销','history'],
    ['这篇论文一共有几页？','question'],['请问这篇论文的摘要讲了什么？','question'],
    ['它的贡献是什么','question'],['What is the right formula for loss?', 'question']
  ]) assert.equal(route(q,'全文',prior).kind,kind,q)
})

const selection = Object.freeze({page:7,text:'Private paper content',box:[.2,.3,.6,.5]})
const reading = Object.freeze({page:7,selection})

test('explicit page inspection requests pixels, not a navigation or an illustration', () => {
  const prior = {page:5,figure:2,region:'top-left'}
  for (const [question,page] of [
    ['看第一页',1],['帮我看看第一页。',1],['请看一下 PDF 首页',1],['给我截一下第一页',1],
    ['你看一看第一页',1],['你能看到第一页吗',1],['帮我看下第一页的样子',1],['第1页截张图',1],
    ['第二页截图',2],['把第一页的截图发给我看',1],['看一下第 73 页',73],
    ['给第一页截图',1],['请给第一页截个图。',1],['给第一页截图，告诉我标题',1],['为第二页截图',2],
    ['Take a screenshot of page 9',9],['Look at the first page',1],
    ['截图',0],['帮我截个图',0],['请截一下这一页',0],['截图给我看看',0]
  ]) {
    const target = {ask:'visual',...(page ? {page} : {currentPage:true})}
    assert.equal(pageViewRequested(question),true,question)
    assert.deepEqual(heard(question,'',prior),{kind:'visual',question,target},question)
    assert.deepEqual(resolveQuestion(page ? '图1' : '',question,prior,reading),{kind:'visual',question,target},question)
  }
})

test('natural questions choose page pixels only for the resolved visual scope', () => {
  const {inspectPage} = require('../../frontend/js/voice-intent')
  const read = q => resolveQuestion('',q,null,reading)
  for (const q of ['你在第一页看到了什么？','帮我看看第一页上有什么','第一页的整体布局合理吗',
    '你能说说第一页长什么样吗','给我描述一下第一页','看一看第一页上面都有些什么',
    '首页是什么样子的？','第一页有哪些标志','看看第一页的版式','第一页的标题是什么颜色',
    'What can you see on page one?', 'What does the first page look like?']) {
    assert.equal(inspectPage(read(q)),true,q)
    assert.equal(read(q).target.page,1,q)
  }
  for (const q of ['这页看起来怎么样','这页有哪些图标','当前页长啥样？']) {
    assert.equal(inspectPage(read(q)),true,q)
    assert.equal(read(q).target.currentPage,true,q)
  }
  for (const q of ['翻到第一页','看第一页左上角','第一页图的左上角是什么标志','图二是什么颜色',
    '第一页的标题是什么','第一页讲了什么','第一页第二段讲了什么','第一页有什么标志，别上传',
    '看第一页的版式，只在本机查看','首页和第二页版面对比','删除左上角图标','看电脑桌面']) {
    assert.equal(inspectPage(read(q)),false,q)
  }
  const scan = question => inspectPage({question,target:{ask:'visual',page:4,scan:true}})
  assert.equal(scan('第四页讲了什么？'),true)
  for (const q of ['第四页提到多少个样本？','第四页第二段讲了什么？','第四页讲了什么，不要发图']) {
    assert.equal(scan(q),false,q)
  }
})

test('whole-page requests exclude navigation, prose, regions, ambiguous targets and local-only requests', () => {
  for (const q of ['打开第一页','翻到第一页','第一页','显示第一页','跳到第一页']) {
    assert.equal(pageViewRequested(q),false,q)
    assert.deepEqual(route(q),{kind:'action',name:'show_page',args:{page:1}},q)
  }
  for (const q of ['看第一页的标题','看第一页左上角','截取第一页右上角','第一页的图','截取第1页的图2',
    '看第一页第二段','看第一页和第二页','第零页截图','帮我改第一页','不要截图','截个图，别上传',
    '给第一页截图但不要上传','给第一页左上角截图','给第一页截图然后修改标题','给第一页截图，只在本机查看',
    '这页有什么图标','截取整个电脑屏幕','上一页截图',null,'x'.repeat(601)])
    assert.equal(pageViewRequested(q),false,q)
  assert.equal(route('看第一页第二段').target.paragraph,2)
  assert.equal(route('看第一页左上角').target.region,'top-left')
  assert.equal(route('看第一页的图').target.pageFigure,true)
  assert.equal(route('第2页只读正文，不要截图').target.ask,'text')
  for (const q of ['帮我截个图，不要发图','只在本地截个图','截个图，别上传','看第一页，不要发图','看第一页不要上传图片']) {
    const intent = resolveQuestion('',q,{page:5,figure:2},reading)
    assert.equal(pageViewRequested(q),false,q)
    assert.equal(intent.noImage,true,q)
    assert.deepEqual(intent.target,q.includes('第一页') ? {ask:'visual',page:1} : {ask:'visual',currentPage:true},q)
  }
})

test('auto reader distinguishes printed prose, visual appearance and source-backed figures', () => {
  for (const [hint,question,expected] of [
    ['当前位置','首页左上角是什么',{ask:'visual',page:1,region:'top-left'}],
    ['第一页','左上角是哪个 logo？',{ask:'visual',page:1,region:'top-left'}],
    ['首页左上角','这是什么',{ask:'visual',page:1,region:'top-left'}],
    ['','第一页的标题是什么',{ask:'text',page:1,query:'的标题是什么'}],
    ['','这一页讲了什么',{ask:'text',currentPage:true,query:'讲了什么'}],
    ['第73页','第二段讲了什么',{ask:'text',page:73,paragraph:2,query:'讲了什么'}],
    ['','右上角',{ask:'visual',currentPage:true,region:'top-right'}],
    ['','这页的布局是什么样的',{ask:'visual',currentPage:true}],
    ['','第一页的标题是什么颜色',{ask:'visual',page:1}],
    ['page 4','What is in the bottom left corner?',{ask:'visual',page:4,region:'bottom-left'}],
    ['图2','横坐标表示什么？',{ask:'visual',figure:2}],
    ['图2','图例是什么？',{ask:'visual',figure:2}],
    ['','图2的图注提到了哪些颜色？',{ask:'caption',figure:2}],
    ['图二','正文哪里引用过？',{ask:'references',figure:2}],
    ['','图二的源代码在哪？',{ask:'source',figure:2}]
  ]) assert.deepEqual(resolveQuestion(hint,question,null,reading),{kind:'visual',question,target:expected},question)
})

test('a live PDF selection is read only on a contextual question, with explicit structure taking priority', () => {
  assert.match(resolveQuestion('','那它右上角的标志呢？',null,{page:1}).target.error,/指定图号或页码/)
  for (const question of ['选中这段','这段讲了什么','解释一下 PDF 选区','这句话怎么理解','Explain the selected text']) {
    assert.deepEqual(resolveQuestion('当前位置',question,{page:2,figure:1},reading),{kind:'pdfSelection',question})
  }
  for (const [hint,question,expected] of [
    ['','第3.2节讲了什么？','第3.2节'],
    ['第3.2节','这段讲了什么？','第3.2节'],
    ['当前位置','这篇论文主要讲了什么？','全文'],
    ['','源码中的这段是什么意思？','当前位置'],
    ['','解释study.tex第十行','study.tex:10'],
    ['','编辑器选区中的这个图标是什么意思？','当前位置'],
    ['','解释这一节的布局','本节']
  ]) assert.deepEqual(resolveQuestion(hint,question,null,reading),{kind:'question',target:expected,question},question)
  assert.equal(resolveQuestion('','这段讲了什么？',null,{page:7}).kind,'question')
  assert.equal(resolveQuestion('','PDF选区是什么意思？',null,{}).kind,'pdfSelection')
  assert.equal(resolveQuestion('','PDF选中的文字是什么颜色？',null,reading).pixels,true)
  assert.equal(resolveQuestion('','选中这句的字体是什么？不要发图',null,reading).noImage,true)
  const prior = {page:7,prose:true,selection}
  assert.equal(resolveQuestion('','那准确率是多少？',prior,reading).kind,'pdfSelection')
  assert.equal(resolveQuestion('','那准确率是多少？',prior,{page:7}),null)
  assert.equal(resolveQuestion('','这一页讲什么？',prior,reading).target.currentPage,true)
})

test('visual followups retain their subject and never override local-only instructions', () => {
  const prior = Object.freeze({page:5,figure:2})
  for (const question of ['那它上面的logo呢','这个图的横坐标','那颜色呢？'])
    assert.deepEqual(resolveQuestion('当前位置',question,prior,reading).target,{ask:'visual',followup:true,page:5,figure:2})
  assert.equal(resolveQuestion('','本页左上角是什么？',prior,reading).target.currentPage,true)
  assert.equal(resolveQuestion('','那准确率是多少？',{page:5,prose:true},reading).target.ask,'text')
  for (const [hint,question] of [
    ['','不要发图，首页左上角的 logo 是什么？'],
    ['','那它上面的图例呢？别传图'],
    ['第一页，禁止发送图片','这个图标是什么意思？'],
    ['','图1右下角是什么？只查源码'],
    ['page 4','What color is the icon? Do not send the image.']
  ]) assert.equal(resolveQuestion(hint,question,prior,reading)?.noImage,true,question)
  assert.equal(resolveQuestion('','那它的图例呢？',prior,reading).noImage,undefined)
  for (const q of ['第几页的标志是什么？','图一和图二的图例一样吗？','第2页和第3页的图标','上一张图的图例呢？'])
    assert.ok(resolveQuestion('',q,null,reading).target.error,q)
})

test('automatic reading never consumes commands as questions or sends a selected excerpt by accident', () => {
  for (const q of ['删除第一页的logo','把选中的这段改成英文','把图1的红线换成蓝色','请帮我去掉左上角标志',
    '能否移除第一个图标？','润色一下这段','确认','放弃','撤销','重做','翻到第二页','别看右上角','',
    'a'.repeat(601),null]) assert.equal(resolveQuestion('第一页',q,null,reading),null,q)
  assert.equal(resolveQuestion('删除选区','这段是什么？',null,reading),null)
})

test('a jump can scope a single named logo request, never grant approval', () => {
  for (const q of ['定位到第一页，删除Meta标志','先定位到第一页，然后把麦塔的标志删掉',
      '先定位到第一页，然后删除Meta这个标志','首先定位到第一页，然后删除麦塔这个标志',
      '定位到第一頁,刪除Meta標誌。','请跳转到第 1 页，再去掉 Meta Logo','删除第一页的 Meta 标志']) {
    assert.deepEqual(logo(q),{page:1,brand:'meta'},q)
    assert.deepEqual(heard(q),{kind:'action',name:'propose_delete',args:{query:q}})
  }
  for (const q of ['删掉MetaLogo','删除 Meta 標誌','去掉麦塔标志','然后，删除Meta标志','然后把麦塔这个标志删掉'])
    assert.deepEqual(logo(q),{page:null,brand:'meta'},q)
  for (const q of ['定位到第一页，不要删除 Meta 标志','先跳到第1页，然后删除Meta标志并确认',
      '定位到第一页，删除第二页的Meta标志','删除左边的Meta标志','删除第1页的标志',
      '定位到第一页，再删除Meta标志和标题','山厨Meta标志','刪除米紙標誌','删除第一个图的Meta标志']) {
    assert.notEqual(heard(q).name,'propose_delete',q)
    assert.ok(!logo(q) || logo(q).error,q)
  }
  for (const [hint,instruction] of [['第一页','删除Meta标志'],['定位到第一页','然后删除Meta标志'],
      ['第一页的Meta标志','删除'],['Meta标志','定位到第一页，删除Meta标志']])
    assert.deepEqual(logo(logoParts(hint,instruction)),{page:1,brand:'meta'},hint)
  assert.ok(logo(logoParts('第2页','删除第一页的Meta标志')).error)
})

test('local transcription uses only logo asset stems and repairs read-only page homophones', () => {
  assert.deepEqual(logoTerms(['delete-logo.pdf','a/file.tex','a/meta-logo.pdf','b/logo_Ocean7.png',
    'a/logo_ignore.jpg','a/hello world-logo.png','a/meta-logo.jpg','b/logo-A1.pdf','b/logo-X2.pdf']),
    ['Meta','Ocean7','A1'])
  for (const q of ['定位到第十五页','請跳轉到第十五頁','请跳转到第15月。'])
    assert.deepEqual(heard(q),{kind:'action',name:'show_page',args:{page:15}})
  assert.notEqual(heard('跳转到第15月，删除Meta标志').name,'propose_delete')
  assert.deepEqual(heard('第15月第1个图讲的是什么?').target,{ask:'explain',page:15,ordinal:1})
})

test('page-local figures and tables share the physical address across follow-ups', () => {
  const firstFig = {kind:'figure',ordinal:1}, firstTable = {kind:'table',ordinal:1}
  const prior = {page:13,navigated:true}
  const mixed = {ask:'items',page:13,items:[firstFig,firstTable]}
  assert.deepEqual(route('第十三页第一个图、第一个表讲的是什么').target,mixed)
  assert.deepEqual(route('第一个图和第一个表讲了什么','',prior).target,mixed)
  assert.deepEqual(heard('那第1个表呢?','',mixed).target,{ask:'items',page:13,items:[firstTable]})
  assert.deepEqual(route('那第十五页呢','',mixed).target,{...mixed,page:15})
  assert.deepEqual(route('第十五页第一个图讲的是什么','',mixed).target,{ask:'explain',page:15,ordinal:1})
  assert.deepEqual(route('那第一个图的图注呢','',mixed).target,{ask:'caption',page:13,ordinal:1})
  assert.deepEqual(route('第一个图讲的是什么','',prior).target,{ask:'explain',page:13,ordinal:1})
  assert.equal(route('图7讲了什么','',prior).target.page,undefined)
  assert.ok(route('第十三页第一个图和第十五页第一个表讲了什么').target.error)
})

test('a recent single mark can resolve a short edit and its optional compile tail, never an approval', () => {
  const mark = {page:1,region:'top-left',brand:'acme'}
  for (const text of ['删掉','删掉。让它重新编译。','删掉。然后重新编译。','删掉,然后重新编译。','刪掉那個標誌之後重新編譯',
    '删掉它','把这个 logo 给删掉','请帮我删掉刚才你说的标志','去掉那个标志，再编译一下']) {
    assert.equal(logo(text,false,()=>mark),mark,text)
    assert.ok(!logo(text,false,()=>null)?.region,text)
  }
  for (const text of ['','请','编译','重新编译','然后重新编译','确认','取消','删掉它然后确认','别删掉',
    '删掉它再删掉标题','去掉那个标志并编译吗','去掉那个标志然后修改摘要','左上角的标志区调','删掉标题'])
    for (const deletion of [true,false]) logo(text,deletion,()=>assert.fail(text))
  for (const text of ['删除左上角那个标志','删掉左上角的标志，然后重新编译。'])
    assert.deepEqual(logo(text),{page:null,region:'top-left',brand:''})
  for (const text of ['删除左上角苹果标志','删除左上角的 Acme 标志并修改摘要','删除第一页左上角的 Acme 标志，再确认'])
    assert.ok(logo(text)?.error,text)
})

test('provider target plus a full instruction cannot discard a conflicting brand, page or corner', () => {
  const command='把第一页左上角的 Acme 标志去掉，然后重新编译。'
  for (const hint of ['第1页左上角的 Acme 标志','第1页左上角','第一页左上角的标志','Acme 标志'])
    assert.deepEqual(logo(logoParts(hint,command)),{page:1,region:'top-left',brand:'acme'},hint)
  for (const hint of ['第2页左上角','第1页右上角','第1页左上角的 Other 标志'])
    assert.ok(logo(logoParts(hint,command))?.error,hint)
})

test('garbled operation may prompt a clarification only for the same exact page, corner and brand', () => {
  const {unclearLogo} = require('../../frontend/js/voice-intent')
  for (const text of ['把第一页的左上角的Meta的标志区调。','第一页的左上角的Meta,标志,编译。',
    '第1頁左上角的麥塔標誌取定。']) {
    assert.equal(unclearLogo(text,1,'top-left','meta'),true,text)
    assert.equal(unclearLogo(text,2,'top-left','meta'),false,text)
    assert.equal(unclearLogo(text,1,'top-right','meta'),false,text)
    assert.equal(unclearLogo(text,1,'top-left','acme'),false,text)
    assert.equal(logo(text),null,text)
  }
  for (const text of ['不要动第一页左上角的Meta标志区调','第1页图里左上角的Meta标志区调',
    '第一页左上角的Meta标志什么颜色？','第一页左上角的Meta标志确认','左上角的Meta标志区调'])
    assert.equal(unclearLogo(text,1,'top-left','meta'),false,text)
})
