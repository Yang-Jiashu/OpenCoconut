'use strict'
const {test} = require('node:test')
const assert = require('node:assert/strict')
const {tools, capture, matches, dispatch, pageImage, protocol} = require('../../frontend/js/voice-tools')

function editor(text) {
  return {text, getOption:() => false, listSelections:() => [{}],
    getCursor(end) { return {line:0,ch:end === 'from' ? 0 : this.text.length} },
    indexFromPos:p => p.ch, getRange(a,b) { return this.text.slice(a.ch,b.ch) }}
}

test('bind edits to project, file, revision and exact selected bytes', () => {
  const project = {id:1}, cm = editor('论文')
  const target = capture(cm,project,'main.tex',8)
  const check = () => matches(target,cm,project,'main.tex',8)
  assert.ok(check())
  assert.ok(!matches(target,cm,{...project},'main.tex',8))
  assert.ok(!matches(target,cm,project,'other.tex',8))
  assert.ok(!matches(target,cm,project,'main.tex',9))
  cm.text = '报告'
  assert.ok(!check())
  cm.text = '论文'
  cm.getOption = () => true
  assert.ok(!check())
})

test('limit shared ranges, support insertion and never collect surrounding text', () => {
  const cm = editor('')
  assert.equal(capture(cm,{},'m.tex',1).text, '')
  cm.text = 'private'
  cm.getCursor = () => ({line:0,ch:1})
  assert.equal(capture(cm,{},'m.tex',1).text,'')
  assert.throws(() => capture(cm,{},'run.py',1))
  assert.throws(() => capture(editor('x'.repeat(6001)),{},'m.tex',1))
  cm.listSelections = () => [{},{}]
  assert.throws(() => capture(cm,{},'m.tex',1))
})

test('shared tool schemas exclude approvals, sharing and desktop actions', () => {
  const names = tools.map(t => t.name)
  const actions = new Proxy({}, {get() { throw Error('reached a restricted action') }})
  for (const name of ['apply','send_page','click','run','__proto__','toString','open_file','share','delete']) {
    assert.ok(!names.includes(name))
    assert.ok(dispatch(actions,name,{}).error)
  }
  for (const [name,args] of [['compile',{force:true}],['propose_edit',{}],['propose_edit',{replacement:' '}],
    ['propose_edit',{replacement:'a'.repeat(12001)}],['propose_edit',{replacement:'x',from:0,to:10}],
    ['show_page',{page:'8'}],['go_to_line',{line:1.5}],['show_page',{page:0}],['zoom_pdf',{action:'toString'}],
    ['read_selection',{file:'secret.tex'}],['compile',null]]) {
    assert.ok(dispatch(actions,name,args).error)
  }
})

test('only native microphone sessions can request scoped actions with exact words', () => {
  const actions = {review:(id, yes) => [id, yes], shareParagraph:(...args) => args, endCall:() => 'closed'}
  const options = {confirm:true, paragraphs:true}
  const enabled = protocol(true, {...options, microphone:true})
  const direct = (name, args) => dispatch(actions, name, args, enabled.tools)
  const review = (phrase, id = 7) => direct('review_edit', {proposal_id:id,phrase})
  for (const unscoped of [tools, protocol(false).tools, protocol(true, options).tools]) {
    assert.ok(dispatch(actions,'review_edit',{proposal_id:7,phrase:'确认'},unscoped).error)
    assert.ok(dispatch(actions,'share_paragraph',{line:1},unscoped).error)
    assert.ok(dispatch(actions,'end_call',{phrase:'结束通话'},unscoped).error)
    assert.ok(dispatch(actions,'end_call',{phrase:'结束'},unscoped).error)
  }
  for (const phrase of ['确认','确认应用！',' 确认并编译。','CONFIRM.']) assert.deepEqual(review(phrase),[7,true])
  for (const phrase of ['放弃','取消修改','discard']) assert.deepEqual(review(phrase),[7,false])
  for (const phrase of ['确认吗','不要确认','确认？','先等等','如果我说确认','确认，再改','好',null,{},['确认']])
    assert.ok(review(phrase).error)
  for (const bad of ['7',0,-1,2.5,2**53]) assert.ok(review('确认',bad).error)
  assert.ok(direct('review_edit',{proposal_id:7,phrase:'确认',replacement:'other'}).error)
  assert.ok(direct('share_paragraph',{line:-1}).error)
  assert.deepEqual(direct('share_paragraph',{line:0}),[0])
  assert.deepEqual(direct('share_adjacent_paragraph',{direction:'next'}),[0,'next'])
  assert.ok(direct('share_adjacent_paragraph',{direction:'all'}).error)
  for (const phrase of ['不要结束通话','不要结束','结束？','结束这一段','结束后再编译'])
    assert.ok(direct('end_call',{phrase}).error,phrase)
  for (const phrase of ['结束','结束。','结束通话','结束对话','挂断'])
    assert.equal(direct('end_call',{phrase}),'closed',phrase)
})

test('microphone repair starts one fixed diagnostic task without sharing or granting review', () => {
  const name = 'fix_compile_error'
  const events = []
  const actions = {task:(...args) => events.push(args)}
  assert.ok(dispatch(actions,name,{}).error)
  for (const delegate of [true,false]) {
    for (let bits = 0; bits < 8; bits++) {
      const options = {microphone:!!(bits&1), confirm:!!(bits&2), paragraphs:!!(bits&4)}
      const live = protocol(delegate,options)
      const run = args => dispatch(actions,name,args,live.tools)
      if (!options.microphone) {
        assert.ok(run({}).error)
        assert.ok(!live.instructions.includes(name))
        continue
      }
      const spec = live.tools.find(t => t.name === name)
      assert.deepEqual(spec.parameters, {type:'object',properties:{},required:[],additionalProperties:false})
      assert.ok(live.instructions.includes(name))
      assert.equal(live.tools.some(t => t.name === 'review_edit'),options.confirm)
      assert.equal(live.tools.some(t => t.name === 'share_paragraph'),options.paragraphs)
      for (const input of [null,undefined,[],'{}',{target:'选区'},{instruction:'改标题'},{confirm:true}])
        assert.ok(run(input).error)
      run({})
      assert.deepEqual(events.splice(0),[['编译报错','修复编译报错']])
    }
  }
})

test('report_visual is opt-in for microphone sessions and never an ordinary editor action', () => {
  const name = 'report_visual'
  const args = {request:'v1',certain:true,observation:'右上角有圆形标志',evidence:'蓝色圆环'}
  const actions = new Proxy({}, {get() { assert.fail('visual reports cannot invoke editor actions') }})
  assert.ok(dispatch(actions,name,args).error)
  for (const writer of [false,true]) for (const microphone of [false,true]) for (const vision of [false,true]) {
    const live = protocol(writer,{microphone,vision,confirm:true,paragraphs:true})
    const spec = live.tools.find(t => t.name === name)
    assert.equal(!!spec,microphone && vision)
    assert.equal(live.instructions.includes(name),microphone && vision)
    assert.ok(dispatch(actions,name,args,live.tools).error)
    if (spec) assert.deepEqual(spec.parameters,{
      type:'object',additionalProperties:false,required:['request','certain','observation','evidence'],
      properties:{
        request:{type:'string',maxLength:24},certain:{type:'boolean'},
        observation:{type:'string',maxLength:240},evidence:{type:'string',maxLength:160}
      }
    })
  }
})

test('visual questions request evidence directly while navigation has no image permission', () => {
  for (const vision of [false,true]) {
    const live = protocol(false,{microphone:true,vision})
    const description = name => live.tools.find(t => t.name === name).description
    assert.match(live.instructions,/看第一页.*排版.*左上角.*logo.*直接调用一次 explain_paper.*等本轮依据/)
    assert.match(live.instructions,/不要求用户另说“截图”.*未授权.*不发图/)
    assert.match(live.instructions,/仅翻页用 show_page，不能代替看图/)
    assert.match(description('show_page'),/仅翻页.*不读取或发送画面/)
    assert.match(description('explain_paper'),/页.*图.*版面.*完整原话.*不共享/)
    const actions = {explain:(target,question) => ({target,question})}
    for (const request of [
      {target:'第一页',question:'看第一页'},
      {target:'这页',question:'这页排版怎么样？'},
      {target:'第一页图上的右上角',question:'第一页图上的右上角是什么 logo？不要发图'}
    ]) assert.deepEqual(dispatch(actions,'explain_paper',request,live.tools),request)
  }
})

test('only the microphone can request a fresh, read-only paper explanation', () => {
  const name = 'explain_paper'
  const args = {target:' 当前位置 ',question:' 这里讲什么？ '}
  const response = {scope:'section',evidence:[{id:'S1',text:'准确率为 85%。'}]}
  const events = []
  const actions = {explain(...fields) { events.push(fields); return response }}
  assert.ok(dispatch(actions,name,args).error)
  for (const writer of [false,true]) {
    const ordinary = protocol(writer,{confirm:true,paragraphs:true})
    assert.ok(dispatch(actions,name,args,ordinary.tools).error)
    assert.doesNotMatch(ordinary.instructions,/explain_paper/)
    const live = protocol(writer,{microphone:true})
    assert.match(live.instructions,/explain_paper/)
    assert.match(live.instructions,/evidence.*S1/)
    const spec = live.tools.find(t => t.name === name).parameters
    assert.deepEqual(spec.required,['target','question'])
    assert.equal(spec.additionalProperties,false)
    assert.equal(dispatch(actions,name,args,live.tools),response)
    assert.deepEqual(events.splice(0),[['当前位置','这里讲什么？']])
  }
})

test('explanation targets and questions are bounded and cannot add permissions or edits', () => {
  const live = protocol(true,{microphone:true,confirm:true,paragraphs:true})
  const args = {target:'全文',question:'总结这篇论文'}
  const run = input => dispatch({explain:(...fields) => fields},'explain_paper',input,live.tools)
  for (const bad of [null,[],{}, {target:'全文'},{question:'讲讲这段'},{...args,share:true},{...args,replacement:'x'},
    {...args,target:'x'.repeat(121)},{...args,question:'x'.repeat(601)}]) assert.ok(run(bad).error)
  for (const key of ['target','question']) {
    for (const value of [0,null,{},['摘要'],'','　 ','x\ny','\t字','\0x','x\x7f','x\x80'])
      assert.ok(run({...args,[key]:value}).error)
  }
  for (const target of ['全文','本节','选区','公式:eq:power','文'.repeat(120)]) {
    const question = '问'.repeat(600)
    assert.deepEqual(run({target,question}),[target,question])
  }
})

test('valid calls pass only explicit primitive arguments to each action', () => {
  const events = []
  const actions = new Proxy({}, {get:(_,key) => (...args) => events.push([key,...args])})
  dispatch(actions,'propose_edit',{replacement:'$x^2$\r\nText'})
  dispatch(actions,'show_page',{page:3})
  dispatch(actions,'go_to_line',{line:2})
  dispatch(actions,'zoom_pdf',{action:'in'})
  dispatch(actions,'compile',{})
  dispatch(actions,'get_status',{})
  dispatch(actions,'select_paragraph',{})
  dispatch(actions,'read_selection',{})
  assert.deepEqual(events,[['propose','$x^2$\nText'],['page',3],['line',2],['zoom','in'],['build'],['status'],['paragraph'],['read']])
})

test('one tool compiles and navigates, and delegation requires a scoped tool set', () => {
  const actions = {build:page => ({page}), rewrite:instruction => ({instruction}), cancelRewrite:() => 'stopped'}
  assert.deepEqual(dispatch(actions, 'compile_and_show', {page:6}), {page:6})
  for (const page of [0, -1, 1.1, '2', 2**53]) assert.ok(dispatch(actions,'compile_and_show',{page}).error)
  const args = {instruction:'精简'}
  assert.ok(dispatch(actions, 'rewrite_selection', args).error)
  assert.ok(dispatch(actions, 'cancel_rewrite', {}, protocol(false).tools).error)
  const enabled = protocol(true).tools
  for (const bad of [{...args, text:'secret'}, {}, {instruction:' '}, {instruction:'x'.repeat(601)}])
    assert.ok(dispatch(actions,'rewrite_selection',bad,enabled).error)
  assert.deepEqual(dispatch(actions, 'rewrite_selection', args, enabled), args)
  assert.equal(dispatch(actions, 'cancel_rewrite', {}, enabled), 'stopped')
  assert.ok(!protocol(false).tools.some(t => t.name === 'rewrite_selection'))
})

test('page sharing respects the channel budget and clears temporary pixels', () => {
  const source = {width:3000, height:4000}
  const canvas = {
    getContext:() => ({fillRect(){},drawImage(input){ assert.equal(input, source) }}),
    toDataURL() { return 'data:image/jpeg;base64,' + 'a'.repeat(this.height * 10) }
  }
  global.document = {createElement:() => canvas}
  try {
    assert.equal(pageImage(source,5000),undefined)
    assert.ok(pageImage(source,10000).length < 10000)
    assert.equal(canvas.height,0)
    assert.equal(canvas.width,0)
  } finally { delete global.document }
})

test('only opted-in live calls can use the editor history, only explicit commands are valid', () => {
  const actions = {history:direction => direction, locate:(query,remove) => [query,remove]}
  const ordinary = protocol(false,{microphone:true}).tools
  const live = protocol(false,{microphone:true,confirm:true}).tools
  for (const toolset of [tools,ordinary,protocol(true,{confirm:true}).tools])
    assert.ok(dispatch(actions,'history_edit',{phrase:'撤销'},toolset).error)
  const run = phrase => dispatch(actions,'history_edit',{phrase},live)
  for (const phrase of ['回退','请回退到上一步。','撤销','回撤','撤回一下','undo'])
    assert.equal(run(phrase),'undo')
  for (const phrase of ['重做','重做一下','REDO!']) assert.equal(run(phrase),'redo')
  for (const phrase of ['不要撤销','回退吗','回退？','我要说撤销','取消','确定','重做三次','撤销，改标题',{},false])
    assert.ok(run(phrase).error)
  for (const name of ['locate_source','propose_delete']) {
    assert.ok(dispatch(actions,name,{query:'标题定义'}).error)
    assert.deepEqual(dispatch(actions,name,{query:' 标题定义 '},ordinary),['标题定义',name==='propose_delete'])
    for (const q of ['',null,{},'a'.repeat(121),'a\nb']) assert.ok(dispatch(actions,name,{query:q},ordinary).error)
    assert.ok(dispatch(actions,name,{query:'标题',file:'other.tex'},live).error)
  }
  assert.ok(dispatch(actions,'propose_edit',{replacement:''},live).error)
})

test('multi-target plans and controls need microphone, voice review and paragraph sharing together', () => {
  const step = {target:'摘要',instruction:'保持数字不变并精简两句'}
  const actions = {plan:steps => steps,control:action => action}
  for (const writer of [true,false]) {
    for (let bits = 0; bits < 8; bits++) {
      const live = protocol(writer, {microphone:!!(bits&1),confirm:!!(bits&2),paragraphs:!!(bits&4)})
      const run = (name,args) => dispatch(actions,name,args,live.tools)
      assert.equal(new Set(live.tools.map(t => t.name)).size, live.tools.length)
      if (bits !== 7) {
        assert.ok(run('paper_plan',{steps:[step,step]}).error)
        assert.ok(run('plan_control',{action:'pause'}).error)
        assert.doesNotMatch(live.instructions,/paper_plan|plan_control/)
        continue
      }
      assert.match(live.instructions,/paper_plan/)
      assert.match(live.instructions,/plan_control/)
      for (const action of ['pause','resume','cancel','retry'])
        assert.equal(run('plan_control',{action}),action)
      for (const input of [{action:'confirm'},{action:'skip'},{action:'resume',apply:true},{action:['pause']},{}])
        assert.ok(run('plan_control',input).error)
    }
  }
  assert.ok(dispatch(actions,'paper_plan',{steps:[step,step]}).error)
  assert.ok(dispatch(actions,'plan_control',{action:'cancel'}).error)
})

test('a bad step rejects the entire plan before dispatch, with no partial edits or extra fields', () => {
  const enabled = protocol(false,{microphone:true,confirm:true,paragraphs:true}).tools
  const run = args => dispatch({plan:() => assert.fail('Invalid plan started')},'paper_plan',args,enabled)
  const step = {target:'公式:eq:power',instruction:'平方改成立方'}
  for (const steps of [undefined,null,'[]',{},[],[step],Array(9).fill(step),Array(2)])
    assert.ok(run({steps}).error)
  assert.ok(run({steps:[step,step],confirm:true}).error)
  for (const bad of [null,[],{},'摘要',{target:'摘要'},{...step,apply:true},{...step,proposal_id:1},
    {...step,target:''},{...step,target:'x'.repeat(121)},{...step,instruction:'x'.repeat(601)}])
    assert.ok(run({steps:[step,bad]}).error)
  for (const key of ['target','instruction']) {
    for (const value of [null,0,{},['x'],'　 ','x\ny','x\t','\0x','x\x7f','x\x80'])
      assert.ok(run({steps:[step,{...step,[key]:value}]}).error)
  }
})

test('MiniCPM v5 preserves nested two- to eight-step calls and ordered, trimmed arguments', () => {
  const {SemanticV5Codec} = require('../../third_party/cpmo/duplex')
  const codec = new SemanticV5Codec()
  const live = protocol(true,{microphone:true,confirm:true,paragraphs:true})
  const spec = live.tools.find(t => t.name === 'paper_plan').parameters.properties.steps
  assert.deepEqual([spec.minItems,spec.maxItems,spec.items.additionalProperties],[2,8,false])
  assert.deepEqual(spec.items.required,['target','instruction'])
  const actions = {plan:steps => steps}
  const items = [{target:'公式:eq:power',instruction:'平方改成立方'},
    {target:'摘要',instruction:'精简两句，保留数字'}]
  for (const length of [2,8]) {
    const expected = items.concat(Array(length-2).fill({target:'文'.repeat(120),instruction:'改'.repeat(600)}))
    const args = {steps:[{target:' 公式:eq:power ',instruction:' 平方改成立方 '},...expected.slice(1)]}
    const {events:[event]} = codec.decode({type:'response.tool_call.done',tool_call_id:String(length),
      call:{name:'paper_plan',arguments:length === 2 ? args : JSON.stringify(args)}})
    assert.deepEqual(dispatch(actions,event.name,JSON.parse(event.args_raw),live.tools),expected)
  }
})
