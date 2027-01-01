'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const Harness = require('../../frontend/js/voice-harness')
const intent = require('../../frontend/js/voice-intent')
const ask = page=>intent.heard('定位第'+page+'页的 Website 链接')
function session() {
  const frame={id:10,project:{},pdf:{},revision:4,edition:'d',page:1,live:true}
  const events=[]
  const actor=Harness.create({snapshot:()=>({...frame}),notify:s=>events.push(s)})
  actor.begin(frame.id,{page:1})
  return {actor,frame,events}
}
test('a late local read corrects even a successful provider hit, once, without recording its payload', async()=>{
  for (const success of [true,false]) {
    const {actor,frame,events}=session()
    const pages=[]
    const read = task=>{
      pages.push(task.target.page)
      if (!success && task.target.page===2) return {error:'miss'}
      frame.page=task.target.page
      return {page:frame.page,status:'verified'}
    }
    await actor.run([ask(2)],'provider',read)
    assert.equal((await actor.run([ask(1)],'local',read)).page,1)
    assert.equal((await actor.receipt('show_page',10)).page,1)
    assert.equal((await actor.run([ask(2)],'provider',read)).page,1)
    assert.deepEqual(pages,[2,1])
    assert.equal(actor.receipt('review_edit',10),undefined)
    assert.equal(actor.receipt('locate_source',11),undefined)
    assert.equal(actor.status().stage,'verified')
    assert.doesNotMatch(JSON.stringify([actor.status(),events]),/Website|链接|miss/)
  }
})
test('a new turn, interrupt, PDF reload or revision invalidate pending evidence',async()=>{
  for (const invalidate of [
    (a,f)=>a.begin(++f.id), a=>a.interrupt(), (a,f)=>f.revision++, (a,f)=>f.pdf={},
    (a,f)=>f.edition='new', (a,f)=>f.live=false, (a,f)=>f.project={}
  ]) {
    const {actor,frame}=session()
    let finish
    const lookup=actor.run([ask(1)],'provider',()=>new Promise(resolve=>{finish=resolve}))
    invalidate(actor,frame)
    finish({page:1})
    assert.ok((await lookup).error)
    assert.notEqual(actor.status().stage,'verified')
  }
})
test('out-of-order tool completion cannot replace a newer transcript or start the next step',async()=>{
  const {actor}=session()
  let finish,late=0
  const slow=actor.run([ask(2),ask(1)],'provider',()=>{
    late++
    return new Promise(resolve=>{finish=resolve})
  })
  await actor.run([ask(1)],'local',()=>({page:1}))
  finish({page:2})
  assert.ok((await slow).error)
  assert.equal(late,1)
  assert.equal(actor.status().page,1)
})
test('do not advance past a missing, ambiguous or unpainted result',async()=>{
  const steps=Harness.plan('定位第一页的 Website 链接，然后跳到参考文献的第一页')
  assert.equal(steps.length,2)
  for (const response of [{error:'miss'},{error:'ambiguous',candidates:2},{page:2},{status:'done'}]) {
    const {actor}=session()
    let count=0
    const result=await actor.run(steps,'typed',()=>{count++;return response})
    assert.equal(count,1)
    assert.ok(result.error)
    assert.notEqual(actor.status().stage,'verified')
  }
  for (const text of ['定位第一页，然后确认','跳到第一页，然后删除标志','定位第一页的 Website 链接，然后回退'])
    assert.equal(Harness.plan(text),undefined)
  assert.equal(Harness.plan('先翻到第二页，然后找 Website 链接')[0].target.page,2)
})
test('a read plan cannot borrow an edit tool, a rejected review or an arbitrary model instruction',()=>{
  for (const name of ['propose_edit','propose_delete','review_edit','history_edit','end_call','show_page'])
    assert.equal(Harness.toolIntent(name,{query:'定位第一页的链接'}),undefined)
  assert.equal(Harness.toolIntent('paper_task',{target:'第一页',instruction:'删除链接'}),undefined)
  assert.equal(Harness.toolIntent('explain_paper',{target:'第二页',question:'Website 链接在哪里'}).target.page,2)
  const {actor}=session()
  actor.onExecution({id:2,stage:'verified',operation:'edit',pdfVerified:true})
  assert.equal(actor.status(),undefined)
  actor.onExecution({id:2,stage:'verified',operation:'edit',pdfVerified:true,sourceVerified:true})
  assert.equal(actor.status().stage,'verified')
})
test('resumed approvals own the trace, late build completions do not replace a new read',async()=>{
  const {actor,frame}=session()
  const emit = (id,stage,operation='edit')=>actor.onExecution({id,stage,operation,sourceVerified:true,pdfVerified:true})
  emit(1,'review')
  emit(2,'preparing','compile')
  emit(2,'verified','compile')
  actor.begin(++frame.id)
  emit(1,'applying')
  emit(1,'building')
  assert.equal(actor.status().stage,'building')
  actor.begin(++frame.id)
  await actor.run([ask(1)],'local',()=>({page:1}))
  emit(1,'verified')
  assert.equal(actor.status().task,'document')
})
test('an old result is unavailable even if its correction stays on the same page',async()=>{
  const {actor}=session()
  await actor.run([ask(1)],'provider',()=>({page:1}))
  const pending=actor.receipt('show_page',10)
  const second=intent.heard('定位第一页的日期')
  await actor.run([second],'local',()=>({page:1}))
  assert.ok((await pending).error)
  assert.equal((await actor.receipt('show_page',10)).page,1)
})
test('page scope propagates to citation markers, contradictory anchors cannot override it',()=>{
  const steps=Harness.plan('先跳到第七页，然后找正文第一处引用')
  assert.equal(steps[0].target.document.page,7)
  assert.equal(steps[0].target.document.kind,'citation')
  for (const text of ['先到第三页，然后定位第五页的链接','跳到第二页，然后跳到第四页，然后找链接'])
    assert.equal(Harness.plan(text),undefined)
})
test('a dependent read rebinds to the actual hit or stops when its handle is absent',async()=>{
  const Objects=require('../../frontend/js/document-objects')
  const plan=Harness.plan('定位第二页的 Website 链接，然后找下一个')
  assert.equal(plan.length,2)
  const {frame}=session()
  for (const present of [true,false]) {
    const graph=Objects.create()
    let last
    const actor=Harness.create({snapshot:()=>({...frame}),context:()=>last})
    actor.begin(frame.id)
    const visited=[]
    const reply=await actor.run(plan,'local',step=>{
      const {target}=step
      visited.push(target.document.ordinal)
      if (present) last=graph.remember('d',target,{page:2,location:{
        edition:'d',page:2,scope:'link',index:5,box:[.1,.2,.3,.4]}})
      frame.page=2
      return {page:2}
    })
    assert.deepEqual(visited,present ? [undefined,6] : [undefined])
    assert.equal(!!reply.error,!present)
  }
})
test('only the same foreground speech waits for its own build, never another turn or controller',()=>{
  const {actor,frame}=session()
  const build={id:4,operation:'compile',stage:'building'}
  actor.onExecution({...build,stage:'preparing'})
  actor.onExecution(build)
  assert.equal(actor.verifying(build),true)
  assert.equal(actor.verifying({...build,id:5}),false)
  assert.equal(actor.verifying({...build,stage:'applied'}),false)
  actor.begin(++frame.id)
  assert.equal(actor.verifying(build),false)
  actor.interrupt()
  assert.equal(actor.verifying(build),false)
})
test('independent local evidence can veto, never authorize, a misheard approval',()=>{
  for (const s of ['先不要确认','确认？','别改','取消修改','之前我说确认了吗','撤销','翻到第三页','先确认然后回退','do not confirm'])
    assert.equal(Harness.contradictsApproval(s),true,s)
  for (const s of ['确认','确认并编译','confirm','却人。',''])
    assert.equal(Harness.contradictsApproval(s),false,s)
})
