'use strict'
const {route,allows} = require('../../frontend/js/voice-intent')
const test = require('node:test')
const assert = require('node:assert/strict')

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
