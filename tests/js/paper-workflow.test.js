'use strict'
const {test} = require('node:test')
const assert = require('node:assert/strict')
const {route,hints,prepare} = require('../../frontend/js/paper-workflow')
const {protocol,dispatch} = require('../../frontend/js/voice-tools')

test('delegate a complete goal only in an authorized microphone protocol', () => {
  const options = {microphone:true,paragraphs:true,confirm:true,paperAgent:true}
  const api = {analyze:goal=>({goal})}
  const tool = (config,args) => dispatch(api,'paper_agent',args,protocol(false,config).tools)
  const task = {goal:'核实方法和实验中的采样数'}
  assert.deepEqual(tool(options,task),task)
  for (const key in options) assert.ok(tool({...options,[key]:false},task).error)
  for (const args of [{...task,mode:'edit'},{...task,id:1},{goal:'a'.repeat(601)},{goal:''},null]) {
    assert.ok(tool(options,args).error)
  }
})

test('preserve conditions and separate questions, native commands and revisions', () => {
  const goal = '请对比方法和实验中的样本数，如果不一致，请以实验为准，分别修改方法和摘要。'
  assert.deepEqual(route(goal),{goal,mode:'edit',related:false})
  assert.equal(route('核对第三章和第五章，若有矛盾就修正方法和摘要，检查引用并编译').mode,'edit')
  for (const text of ['先只对比两章，别修改','只对比，不要替换','对照实验，怎么改写摘要？','核对摘要，需要修改吗？',
      '对比实验，判断摘要有没有修改过','Compare the method and results. Do not edit.']) {
    assert.equal(route(text).mode,'ask',text)
  }
  for (const text of ['确认','回退','请翻到第一页','比较第 15 页的两张图','删除左上角的标志','修复编译报错','结束','定位参考文献第一页']) {
    assert.equal(route(text,{explicit:true,memory:true}),undefined,text)
  }
  assert.equal(route('这两个数字分别来自哪里？'),undefined)
  assert.equal(route('这两个数字分别来自哪里？',{memory:true}).related,true)
  assert.deepEqual(route('第三章和第五章',{clarifying:true}),{goal:'第三章和第五章',mode:'ask',related:true})
  assert.equal(route('按刚才的结果更新摘要',{memory:true}).mode,'edit')
  assert.equal(route('核对摘要和引言',{memory:true}).related,false)
})

test('bounded lookup hints never retain answers, paths, modes or duplicates', () => {
  const first = {kind:'section',query:'3',mode:'edit',path:'paper.tex',answer:'not a hint'}
  const prior = Array.from({length:9},(_,i)=>({kind:'search',query:String(i)}))
  const memory = hints([first,first,{kind:'other',query:'x'},{kind:'section',query:''}],prior)
  assert.deepEqual(memory,[{kind:'section',query:'3'},...prior.slice(0,5)])
})

function reader(files,fresh = true) {
  return Object.assign(async path=>({text:files.get(path)}),{verify:async force=>fresh && force})
}
const paragraph = 'First result. Second result. Third result.'
const path = 's/main.tex'
const section = {path,text:paragraph,start:3,end:paragraph.length+3,editable:true,id:'S1'}
const change = (before,after) => ({source:section,before,after,instruction:'Revise prose'})
const original = () => new Map([[path,'🌍 '+paragraph],['s/source.tex','Controls.']])

test('rebase the next exact span only by confirmed deltas, independent of order and UTF-16 width', async () => {
  const files = original()
  const batch = prepare([change('Second','2'),change('First','Initial'),change('Third','Final')],files)
  const steps = batch.items.map(x=>x.agent)
  await assert.rejects(batch.verify(steps[1],reader(files)))
  for (const step of steps) {
    await batch.verify(step,reader(files))
    const text = files.get(path)
    assert.equal(step.at,text.indexOf(step.before))
    const next = text.replace(step.before,step.after)
    assert.throws(()=>batch.advance(step,next+'!'))
    files.set(path,next)
    batch.advance(step,next)
    await assert.rejects(batch.verify(step,reader(files)))
  }
  assert.equal(files.get(path),'🌍 Initial result. 2 result. Final result.')
})

test('reject changed dependencies, stale file metadata, overlaps and ambiguous edits', async () => {
  const files = original()
  const first = change('First','Begin')
  assert.throws(()=>prepare([first,change('irst result','initial')],files))
  assert.throws(()=>prepare([change('result','replacement')],files))
  assert.throws(()=>prepare([change('absent','replacement')],files))
  const plan = prepare([first],files)
  const step = plan.items[0].agent
  await assert.rejects(plan.verify(step,reader(files,false)))
  files.set('s/source.tex','Different controls.')
  await assert.rejects(plan.verify(step,reader(files)))
  await assert.rejects(plan.verify({...step},reader(original())))
})
