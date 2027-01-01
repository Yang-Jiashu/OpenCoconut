'use strict'
const {test} = require('node:test')
const assert = require('node:assert/strict')
const {issueNumber, intent, category, direct, verify} = require('../../frontend/js/voice-agent')
const {dispatch, protocol} = require('../../frontend/js/voice-tools')

test('a selected equation may include a possessive particle', () => {
  assert.equal(direct('x^2','请帮我把选中的公式里的平方改成立方'),'x^3')
})

test('literal title changes require a resolved title argument and plain text', () => {
  const request = '把论文标题改成 “Coastal Drift”'
  assert.equal(direct('Old Title',request,'title-text'),'Coastal Drift')
  assert.equal(direct('Old Title','改为海岸变迁','title-text'),'海岸变迁')
  for (const kind of ['title','section','abstract',undefined])
    assert.equal(direct('Old Title',request,kind),null)
  for (const command of ['不要把标题改成 Demo','标题改成更简洁的','标题改成学术风格','标题改成英文',
      '标题改成短一点','改成 Demo，接着改作者','改成 a}b','改为 A & B'])
    assert.equal(direct('Old Title',command,'title-text'),null)
  assert.equal(direct('Old \\thanks{Team}',request,'title-text'),null)
})

test('one native voice task accepts only a bounded target and instruction', () => {
  const args = {target:' 公式:eq:power ',instruction:' 平方改成立方 '}
  const actions = {task:(...args) => args}
  for (const writer of [true,false]) {
    assert.ok(dispatch(actions,'paper_task',args,protocol(writer).tools).error)
    const live = protocol(writer,{microphone:true})
    const run = data => dispatch(actions,'paper_task',data,live.tools)
    assert.deepEqual(run(args),['公式:eq:power','平方改成立方'])
    assert.equal(new Set(live.tools.map(t => t.name)).size,live.tools.length)
    for (const data of [{...args,target:42},{...args,target:' '},{...args,target:'a\nb'},
      {...args,instruction:null},{...args,confirm:true},{...args,instruction:'a'.repeat(601)},
      {...args,target:'a'.repeat(121)},{...args,instruction:'\0'}]) assert.ok(run(data).error)
  }
})

test('diagnostic requests are bounded and inspection or negation never becomes repair', () => {
  for (const q of ['编译报错','当前错误','修复第一个报错','请帮我解决编译问题','compile error'])
    assert.equal(issueNumber(q),1,q)
  assert.equal(issueNumber('第二条编译错误'),2)
  assert.equal(issueNumber('报错3'),3)
  for (const q of ['问题','第五个报错','错误率','错误的段落','不修复编译报错']) assert.equal(issueNumber(q),0,q)
  for (const q of ['不要修改','请先别改','标题应该怎么改','标题不要改','解释报错','修复吗？','查找问题']) assert.equal(intent(q),'inspect',q)
  assert.equal(intent('修复第一个报错'),'repair')
  assert.equal(intent('定位第一个编译错误，帮我修好。'),'repair')
  assert.equal(intent('帮我修复这个编译错误'),'repair')
  assert.equal(intent('重写整句'),'edit')
  assert.equal(intent('去掉选区！'),'delete')
  assert.equal(category('File /private/file.tex not found'),'找不到引用的文件')
  assert.equal(category('Private draft content'),'TeX 编译错误')
})

test('spoken compile requests retain their issue number and require an explicit repair verb', () => {
  for (const [phrase,number] of [
    ['帮我修一下编译问题',1], ['修复这个报错',1], ['请帮我自动修复当前的报错。',1],
    ['把这个编译错误修一下',1], ['编译失败了，帮我修一下',1], ['麻烦帮我解决第 2 个编译问题',2],
    ['定位第三个编译错误，然后帮我修好。',3], ['fix the compilation error',1],
    ['Please repair the Fourth compile error.',4], ['修一下报错3',3]
  ]) {
    assert.equal(issueNumber(phrase),number,phrase)
    assert.equal(intent(phrase),'repair',phrase)
  }
  for (const phrase of ['当前的报错','编译失败','编译失败的原因','定位第三个错误','the compilation error']) {
    assert.ok(issueNumber(phrase),phrase)
    assert.equal(intent(phrase),'inspect',phrase)
  }
})

test('negation, explanations and explicit document targets never request a diagnostic repair', () => {
  for (const phrase of ['不修复这个报错','先别修编译失败','仅解释当前的报错','解释编译失败的原因',
    '请帮我修一下编译问题？','只需要解释编译问题','先不要修复编译问题','怎么修复报错',
    'Do not fix the compilation error', 'Just explain the compile error']) {
    assert.equal(issueNumber(phrase),0,phrase)
    assert.equal(intent(phrase),'inspect',phrase)
  }
  for (const phrase of ['修复公式里的错误','帮我修一下结果表格','修复第五个报错','修复这个报错并改写正文',
    '修复编译失败率的描述','修正第2段的错误','fix the error bars','fix the fifth compilation error']) {
    assert.equal(issueNumber(phrase),0,phrase)
    assert.equal(intent(phrase),'edit',phrase)
  }
})

test('local change requires a single matching exponent and leaves other tokens alone', () => {
  const change = '把第二个公式里的平方改成立方'
  assert.equal(direct('f(x)=x^{ 2 } \\label{eq:A}',change),'f(x)=x^{ 3 } \\label{eq:A}')
  assert.equal(direct('x^3+y^2','立方改成平方'),'x^2+y^2')
  for (const source of ['x^2+y^2','% x^2','\\verb|x^2|','x^23','x^3','x\\^2','\\label{x^2}'])
    assert.equal(direct(source,change),null)
  assert.equal(direct('x^2','不要把平方改成立方'),null)
})

const job = {
  selection:'  Original.\n',instruction:'改写这句',active:() => true,progress:() => {},
  ask:async () => 'Changed.',check:async () => ({ok:true})
}
const failure = {ok:false,sameFile:true,relativeLine:1,issue:{message:'Undefined control sequence /private'}}

test('when enabled, retry once with the precise failed replacement and sanitized diagnosis', async () => {
  const calls = [], trials = []
  const result = await verify({...job,retry:true,
    ask:async prompt => {
      calls.push(JSON.parse(prompt.split('\n').at(-1)))
      return calls.length === 1 ? '\\misspelled' : 'Fixed.'
    },
    check:async value => {
      trials.push(value)
      return trials.length === 1 ? failure : {ok:true}
    }})
  assert.deepEqual(result,{candidate:'  Fixed.\n',attempts:2})
  assert.deepEqual(trials,['  \\misspelled\n','  Fixed.\n'])
  assert.deepEqual(calls[1].previous,{error:'Undefined control sequence',relativeLine:1,suggestion:trials[0]})
  assert.ok(!JSON.stringify(calls).includes('/private'))
})

test('no retry on opt-out, unrelated errors, expired scope or repeated failure', async () => {
  for (const [retry,result] of [[false,failure],[true,{...failure,sameFile:false}],
    [true,{...failure,relativeLine:0}],[true,{...failure,relativeLine:3}]]) {
    let calls = 0
    await assert.rejects(verify({...job,retry,initial:'bad',ask:async () => ++calls,check:async () => result}),
      error => error.diagnostic.category === 'Undefined control sequence' && !error.message.includes('private'))
    assert.equal(calls,0)
  }
  let calls = 0
  await assert.rejects(verify({...job,retry:true,ask:async () => 'Attempt '+ ++calls,check:async () => failure}),/试编译未通过/)
  assert.equal(calls,2)
  let active = true
  await assert.rejects(verify({...job,retry:true,active:() => active,
    check:async () => {active=false;return failure},ask:async () => 'Attempt '+ ++calls}),/已失效/)
  assert.equal(calls,3)
})

test('late, unchanged, oversized and malformed drafts do not reach compilation', async () => {
  for (const reply of [job.selection,null,'','a'.repeat(12001),'bad\0text','late']) {
    let active = true
    await assert.rejects(verify({...job,active:() => active,ask:async () => {
      active = reply !== 'late'
      return reply
    },check:async () => ({ok:true})}))
  }
})

test('a successful TeX exit alone cannot authorize missing labels or equation wrappers', async () => {
  const selection = '\\begin{equation} x^2 \\label{eq:p} \\end{equation}'
  for (const initial of ['x^3','\\documentclass{article}',selection.replace('\\label{eq:p}','% \\label{eq:p}\n')]) {
    await assert.rejects(verify({...job,selection,initial}),/环境|结构|标签/)
  }
  await assert.rejects(verify({...job,selection:'See \\cite{guide}',initial:'See [1]'}),/引用/)
  const initial = selection.replace('x^2','x^3')
  assert.equal((await verify({...job,selection,initial})).candidate,initial)
})
