'use strict'
const {test} = require('node:test')
const assert = require('node:assert/strict')
const {run} = require('../../frontend/js/paper-reasoner')

const methods = {kind:'section',query:'3'}, results = {kind:'search',query:'validation cohort'}
const lookup = (...queries) => ({action:'lookup',queries})
const clarify = {action:'clarify',question:'需要核对哪个实验？'}
const row = (text,path = 'private/method.tex',start = 4,heading = 'Methods') =>
  ({text,path,start,end:start+text.length,heading,line:2,editable:true})
const example = row('The validation cohort included 37 cases.')
const citation = (id = 'S1',quote = example.text) => ({id,quote})
const step = (before = '37',after = '42',id = 'S1') => ({id,before,after,instruction:'统一数字'})
const finish = (steps = [],answer = '本段有原文依据[S1]。',citations = [citation()]) => ({action:'finish',answer,citations,steps})

function scenario(replies, options = {}) {
  const prompts = [], calls = [], progress = []
  const task = run({
    mode:'edit',goal:'核对两节的样本数，若有不同请修改方法。',progress:s => progress.push(s),
    ask:async prompt => {
      prompts.push(JSON.parse(prompt.split('\n').at(-1)))
      return JSON.stringify(replies[prompts.length-1])
    },
    lookup:q => { calls.push(q); return [example] }, ...options
  })
  return {task,prompts,calls,progress}
}

test('follow-up retrieves fresh evidence, compares multiple chapters and proposes only a cited span',async () => {
  const validation = row('The validation cohort included 42 cases.','private/results.tex',5,'Results')
  const {task,prompts,progress} = scenario([
    lookup(methods),lookup(results),finish([step()],'方法有37例[S1]，实验有42例[S2]。',[citation(),citation('S2',validation.text)])
  ],{memory:[methods,{...results,path:'private'}],lookup:q => [q.kind === 'section' ? example : validation]})
  const result = await task
  assert.deepEqual(prompts[0].memory,[methods])
  assert.deepEqual(prompts[0].sources,[])
  assert.equal(prompts.length,3)
  assert.deepEqual(prompts[1].sources,[{id:'S1',text:example.text,heading:example.heading,editable:true}])
  assert.equal(prompts[2].sources[1].id,'S2')
  assert.doesNotMatch(JSON.stringify(prompts),/private/)
  assert.equal(result.steps[0].source,result.sources[0])
  assert.equal(result.steps[0].source.start,4)
  assert.equal(result.steps[0].source.path,example.path)
  assert.equal(result.steps[0].after,'42')
  assert.deepEqual(result.queries,[methods,results])
  assert.ok(progress.length >= prompts.length && progress.every(s => typeof s === 'string' && s.length < 40))
})

test('an unmet condition, an ambiguous request and read-only mode never mutate the manuscript',async () => {
  for (const mode of ['ask','edit']) {
    const {task} = scenario([lookup(methods),finish([],'方法有37例[S1]。')],{mode})
    assert.deepEqual((await task).steps,[])
    assert.deepEqual(await scenario([clarify],{mode}).task,{answer:clarify.question,steps:[],sources:[],queries:[]})
  }
  await assert.rejects(scenario([lookup(methods),finish([step()])],{mode:'ask'}).task,/问答/)
})

test('answers must substantiate every ID, number and direct quote from current evidence',async () => {
  await assert.rejects(scenario([finish()],{memory:[methods]}).task,/原文/)
  for (const response of [
    finish([],'方法中有37例'),finish([],'方法[S1]，结论[S2]'),finish([],'方法[S2]'),
    finish([],'方法中有73例[S1]'),finish([],'方法中有37%[S1]'),finish([],'原文写着“另一个样本”[S1]'),
    finish([],'方法[S1]',[citation('S1','The cohort included')]),finish([],'方法[S1]',[citation('S1','37')]),
    finish([],'方法[S1]',[citation(),citation()])
  ]) await assert.rejects(scenario([lookup(methods),response]).task,/原文/)
})

test('arbitrary tools, extra arguments, invalid batches and repeated queries cannot run',async () => {
  for (const reply of [
    {action:'exec',command:'secret'},lookup({...methods,kind:'read'}),lookup(methods,{...results,path:'secret'}),
    lookup(methods,{...results,query:'\n'}),lookup(methods,methods),lookup(...Array(7).fill(methods)),
    {...lookup(methods),steps:[step()]},null
  ]) {
    const {task,calls} = scenario([reply])
    await assert.rejects(task,error => !error.message.includes('secret'))
    assert.equal(calls.length,0)
  }
  const {task,calls} = scenario([lookup(methods),lookup(methods)])
  await assert.rejects(task,/重复/)
  assert.equal(calls.length,1)
})

test('four model calls and six local queries maximum, balanced first hits and no clipped source',async () => {
  const batch = n => lookup({kind:'search',query:String(n)},{kind:'search',query:String(n+1)})
  const {task,calls,prompts} = scenario([batch(1),batch(3),batch(5),batch(7)],{
    lookup:q => {
      calls.push(q)
      return Array.from({length:6},(_,i) => row(q.query.repeat(1000),q.query+'.tex',i*1200))
    }
  })
  await assert.rejects(task,/上限/)
  assert.equal(calls.length,6)
  assert.equal(prompts.length,4)
  assert.deepEqual(prompts[1].sources.slice(0,2).map(s => s.text[0]),['1','2'])
  assert.ok(prompts.every(p => p.sources.reduce((sum,s) => sum+s.text.length,0) <= 6000))
  assert.equal(prompts[3].remaining.calls,0)
})

test('stop after interruption at either async boundary, even if the result is valid',async () => {
  for (const method of ['ask','lookup']) {
    let active = true, count = 0
    const {task} = scenario([lookup(methods),finish()],{
      active:() => active,
      [method]:async () => { count++; active = false; return method === 'ask' ? JSON.stringify(clarify) : [example] }
    })
    await assert.rejects(task,/中断/)
    assert.equal(count,1)
  }
})

test('model failures, raw replies and local errors do not leak into UI error text',async () => {
  const fail = () => { throw Error('secret raw content') }
  for (const options of [{ask:fail},{lookup:fail},{ask:() => 'secret'},{ask:() => 'x'.repeat(32001)}]) {
    await assert.rejects(scenario([lookup(methods)],options).task,error => /[\u3400-\u9fff]/.test(error.message) && !error.message.includes('secret'))
  }
})

test('reject ambiguous or non-editable spans, no-ops, overlaps and more than eight proposals',async () => {
  for (const [steps,source] of [
    [[step()],{...example,editable:false}],[[step()],row(example.text.repeat(2))],[[step('absent')]],
    [[step('37','')]],[[step('37','37')]],[[step(),step('37 cases','42 cases')]],
    [[{...step(),path:'evil'}]],[[step('37','42','S2')]], [Array(9).fill(step())]
  ]) await assert.rejects(scenario([lookup(methods),finish(steps)],{lookup:() => [source || example]}).task)
})

test('reject overlaps even if two different source IDs refer to the same offset',async () => {
  const subset = row('37 cases.',example.path,example.start+example.text.indexOf('37'))
  const reply = finish([step(),step('37','99','S2')],'方法[S1][S2]',[citation(),citation('S2',subset.text)])
  await assert.rejects(scenario([lookup(methods),reply],{lookup:() => [example,subset]}).task,/重叠/)
})

test('allow plain edits and formula changes, freeze citation and label arguments, reject injected commands',async () => {
  const text = 'We use $x^2$ with \\citep[page 1]{prior} and \\ref{eq:val}. \\label{here}'
  const propose = steps => scenario([lookup(methods),finish(steps,'见原文[S1]。',[citation('S1',text)])],{lookup:() => [row(text)]}).task
  assert.equal((await propose([step('use','report'),step('x^2','x^3')])).steps.length,2)
  for (const before of ['prior','eq:val','here','page 1','citep']) await assert.rejects(propose([step(before,'changed')]),/LaTeX/)
  for (const after of ['\\input{foo}','\\emph{sample}','extra % comment','extra }','$$insert$$','```','^'+'^5c','\\write18{foo}']) {
    await assert.rejects(propose([step('use',after)]))
  }
})

test('numbers are checked against the adjacent evidence, even when another source contains them',async () => {
  const result = row('The experiment used 42 cases.','results.tex')
  const compare = answer => scenario([lookup(methods),finish([],answer,[citation(),citation('S2',result.text)])],
    {lookup:() => [example,result]}).task
  await assert.rejects(compare('方法有42例[S1]，实验有37例[S2]。'),/原文/)
  assert.equal((await compare('方法和实验分别为37例和42例。[S1][S2]')).sources.length,2)
})

test('multiple changes cannot manufacture a TeX escape or Markdown fence at their boundary',async () => {
  await assert.rejects(scenario([lookup(methods),finish([step('37','``'),step(' cases','`cases')])]).task,/LaTeX/)
})

test('a protected nested argument is immutable but fraction values can change',async () => {
  const source = row('We estimate $\\frac{1}{2}$ from \\cite[see {Fig. {A}}]{key}.')
  const propose = before => scenario([lookup(methods),finish([step(before,'3')],'见原文[S1]。',[citation('S1',source.text)])],
    {lookup:() => [source]}).task
  await assert.rejects(propose('Fig.'),/LaTeX/)
  assert.equal((await propose('2')).steps[0].after,'3')
})

test('model prose cannot announce an edit, save or build in an answer, clarification or proposal',async () => {
  for (const message of [
    '已修改方法', '我已经把方法改为与实验一致', '我已为你写入摘要', '已自动保存', '已**编 译**', '编译通过', '应用成功', '已\u200b回退',
    'I have already updated your paper', 'The changes have been applied', 'The PDF compiled successfully'
  ]) {
    const response = finish([],message+'[S1]。')
    await assert.rejects(scenario([lookup(methods),response]).task,/未经验证的操作/)
  }
  await assert.rejects(scenario([{...clarify,question:'已提交修改，继续吗？'}]).task,/未经验证的操作/)
  const suggestion = finish([{...step(),instruction:'已更新并保存'}])
  await assert.rejects(scenario([lookup(methods),suggestion]).task,/未经验证的操作/)
  const answer = '方法有37例[S1]，建议修改，尚未写入。'
  assert.equal((await scenario([lookup(methods),finish([],answer)]).task).answer,answer)
})

test('a request remembered for clarification grants no edit permission',async () => {
  const priorGoal = '核对方法和实验，有矛盾就修改摘要'
  const {task,prompts} = scenario([lookup(methods),finish([step()])],
    {mode:'ask',goal:'第三章和第五章',priorGoal})
  await assert.rejects(task,/本次为问答/)
  assert.equal(prompts[0].priorGoal,priorGoal)
  assert.equal(prompts[0].mode,'ask')
})
