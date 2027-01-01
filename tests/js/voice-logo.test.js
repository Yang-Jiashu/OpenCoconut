const test = require('node:test')
const assert = require('node:assert/strict')
const {webcrypto} = require('node:crypto')
const {readFileSync} = require('node:fs')
const {join} = require('node:path')
const vm = require('node:vm')
const {logo} = require('../../frontend/js/voice-intent')
const script = readFileSync(join(__dirname,'../../frontend/js/voice-logo.js'),'utf8')

function editor() {
  const hit = {path:'template.cls',asset:'assets/meta-logo.pdf',start:0,end:4,original:'mark',replacement:'hidden'}
  const index = {stamp:'initial',candidates:[hit]}
  const state = {page:1,trials:0,frames:0,now:0,edition:'42',evidence:'Meta'}
  const window = {
    DocumentAddress:require('../../frontend/js/document-address'),
    VoicePDF:{resolve:async()=>({page:1,figure:1,basis:'graphic',
      box:[.06,.06,.29,.29],objectBox:[.06,.06,.48,.48]})},
    VoiceVisual:{
      valid:v=>v?.certain,
      raster:async(_,crop)=>{ state.crop=crop; state.duringRender?.(); return 'crop' },
      focus:crop=>{ state.focus=crop }
    },
    VoiceLogoProof:{verify:async({page,box,locate})=>{
      state.proof = {page,box:Array.from(box),locate}
      return state.difference || {ok:true,page:1,box:[.1,.12,.18,.14]}
    }}
  }
  const file = hit.path
  const card = {voiceLogoCard:{hidden:true},voiceLogoImage:{},voiceLogoSource:{}}
  const context = {window,file,index,project:{id:'paper',files:[file]},revision:5,compiled:5,busy:false,dirty:false,
    client:'test',preview:{doc:{numPages:93},proofPage:()=>state.page},
    crypto:webcrypto,performance:{now:()=>state.now},clearTimeout,setTimeout,
    $:id=>card[id] || {hidden:true,dataset:{documentId:state.edition}},
    cm:{getOption:()=>false,getValue:()=>hit.original,posFromIndex:n=>n},
    api:async op=>{
      if (op==='voiceLogoCandidates') return index
      if (op==='read') return hit.original
      if (op==='voiceLogoTrial') { state.trials++; return new Blob(['trial']) }
      assert.fail(op)
    }}
  vm.runInNewContext(script,context)
  let job
  const session = {lastAudioId:0,pageBudget:()=>200000,sendVisual:async(url,prompt)=>{
    state.frames++
    assert.equal(url,'crop')
    assert.doesNotMatch(prompt,/meta|template\.cls|assets|includegraphics/i)
    if (state.unsent) return false
    job.receive({request:prompt.match(/request=([a-f0-9]+)/)[1],certain:true,observation:'Logo',evidence:state.evidence})
    return true
  }}
  async function request(text) {
    job = {session,speechId:++session.lastAudioId,controller:new AbortController()}
    const target = typeof text === 'string' ? logo(text,false,null,r=>window.VoiceLogo.correction(session,r,false)) : text
    if (!target || target.error) throw Error('missing correction')
    return window.VoiceLogo.prepare(job,target,()=>true,()=>{})
  }
  return {request,index,state,session,card,show:window.VoiceLogo.show,
    referenceBrand:window.VoiceLogo.referenceBrand,clarification:()=>job.clarification}
}

const wrong = '删掉左下角的麦塔标志'
const retry = '对，删掉左上角那个'

test('a corrected spoken corner keeps the named brand and still requires fresh visual evidence',async()=>{
  for (const evidence of ['Meta','Other']) {
    const {request,state} = editor()
    await assert.rejects(request(wrong),/左下角.*左上角/)
    assert.equal(state.frames,0)
    state.evidence = evidence
    if (evidence==='Meta') {
      const proposal = await request(retry)
      assert.equal(proposal.hit.asset,'assets/meta-logo.pdf')
      assert.equal(proposal.where,'第 1 页左上角')
    } else await assert.rejects(request(retry),/未能从局部图确认/)
    assert.equal(state.trials,1)
    assert.equal(state.frames,1)
    await assert.rejects(request(retry),/missing correction/)
  }
})

test('stale, intervening, wrong-side or wrong-page corrections never send an image',async()=>{
  for (const change of [e=>e.index.stamp='different',e=>e.state.edition='43',e=>e.state.page=2,
      e=>e.state.now=30001,e=>e.session.lastAudioId++]) {
    const e = editor()
    await assert.rejects(e.request(wrong),/左下角.*左上角/)
    change(e)
    await assert.rejects(e.request(retry),/missing correction|已变化/)
    assert.equal(e.state.frames,0)
  }
  const e = editor()
  await assert.rejects(e.request(wrong),/左下角.*左上角/)
  await assert.rejects(e.request('对，删掉右上角那个'),/missing correction/)
  assert.equal(e.state.frames,0)
})

test('a mark on another page requires an explicit corrected page or navigation',async()=>{
  const e = editor()
  e.state.page=8
  await assert.rejects(e.request(wrong),/第 8 页左下角.*第 1 页左上角/)
  await assert.rejects(e.request(retry),/missing correction/)
  assert.equal(e.state.frames,0)
  const proposal = await e.request('删掉第一页左上角的 Meta 标志')
  assert.equal(proposal.region.page,1)
  assert.equal(proposal.localCandidate,true)
  assert.equal(e.state.frames,0)
  assert.equal(e.state.trials,1)
})

test('an open corner question remembers one explicit, visibly supported wordmark',async()=>{
  const e=editor(), question='第一页左上角是什么？'
  const answer={certain:true,observation:'左上角是 Meta 的标志',evidence:'蓝色符号旁写着 Meta'}
  const brand=e.referenceBrand(question,answer)
  assert.equal(brand,'meta')
  assert.equal(e.referenceBrand('左上角有什么？',{...answer,evidence:'蓝色标志旁的字母 M E T A'}),'meta')
  for (const q of ['第一页左上角是什么颜色？','左上角的标志是什么颜色？','左上角的背景是什么？','第一页有什么？','右边的字是什么？'])
    assert.equal(e.referenceBrand(q,answer),undefined,q)
  for (const change of [{certain:false},{evidence:'Metadata'},{evidence:'蓝色符号'},
      {observation:'左上角是 Meta 字样'},{observation:'可能是 Meta 的标志'},
      {observation:'Meta 和 Acme 两个标志'},{observation:'Meta 和 Acme 的标志'},{observation:'Acme 的标志'}])
    assert.equal(e.referenceBrand(question,{...answer,...change}),undefined)
  const proposal=await e.request({brand,page:1,region:'top-left'})
  assert.equal(proposal.localCandidate,true)
  assert.equal(e.state.trials,1)
  assert.equal(e.state.frames,0)
  assert.equal(e.card.voiceLogoCard.hidden,true)
})

test('an exact brand or a corner-only request can review a single named page logo locally',async()=>{
  for (const query of ['删除第一页左上角的 Meta 标志','删除左上角的标志','去掉第一页左上角的 logo']) {
    const e=editor()
    e.session.pageBudget=()=>assert.fail('the local candidate must not wait for the vision model')
    const proposal=await e.request(query)
    assert.equal(proposal.localCandidate,true)
    assert.equal(proposal.where,'第 1 页左上角')
    assert.equal(e.state.trials,1)
    assert.equal(e.state.frames,0)
    assert.equal(e.state.crop.page,1)
    assert.deepEqual(Array.from(e.state.crop.box,v=>Math.round(v*1000)),[94,114,186,146])
    assert.equal(e.card.voiceLogoCard.hidden,true)
    e.show(proposal)
    assert.match(e.card.voiceLogoSource.textContent,/候选标志/)
    assert.equal(e.card.voiceLogoImage.src,'crop')
  }
})

test('a corner cannot accept a misplaced, ambiguous, stale or unrelated image',async()=>{
  for (const change of [
    e=>e.state.difference={ok:true,page:1,box:[.45,.1,.55,.12]},
    e=>e.state.difference={ok:true,page:2,box:[.1,.12,.18,.14]},
    e=>e.state.difference={error:'试编译还改变了其他内容'},
    e=>e.index.candidates.push({...e.index.candidates[0],asset:'assets/other-logo.pdf'}),
    e=>e.index.partial=true,
    e=>e.state.duringRender=()=>e.index.stamp='changed',
    e=>e.state.duringRender=()=>e.state.page=3
  ]) {
    const e=editor()
    change(e)
    await assert.rejects(e.request('删除左上角的标志'),/页角|试编译|多个|完整核对|变化/)
    assert.equal(e.state.frames,0)
    assert.equal(e.card.voiceLogoCard.hidden,true)
  }
})

test('a named page-only request presents the actual crop locally and never needs a model frame',async()=>{
  for (const target of ['定位到第一页，删除Meta标志','删除Meta标志',{page:null,brand:'meta',region:null}]) {
    const e = editor()
    e.session.pageBudget=()=>assert.fail('local crop must not depend on the network')
    e.state.page=target==='定位到第一页，删除Meta标志' ? 13 : 1
    const proposal=await e.request(target)
    assert.deepEqual(e.state.proof,{page:1,box:[0,0,1,1],locate:true})
    assert.equal(proposal.where,'第 1 页左上角')
    assert.equal(proposal.range.text,'mark')
    assert.equal(proposal.localCandidate,true)
    assert.match(proposal.observation,/候选标志/)
    assert.equal(proposal.url,'crop')
    assert.equal(e.card.voiceLogoCard.hidden,true)
    e.show(proposal)
    assert.equal(e.card.voiceLogoCard.hidden,false)
    assert.equal(e.card.voiceLogoImage.src,'crop')
    assert.match(e.card.voiceLogoSource.textContent,/第 1 页左上角.*候选标志/)
    assert.equal(e.state.focus,e.state.crop)
    assert.equal(e.state.frames,0)
    assert.equal(e.state.crop.page,1)
    assert.deepEqual(Array.from(e.state.crop.box,x=>Math.round(x*1000)),[94,114,186,146])
  }
})

test('a change of visible page or project bytes during local cropping invalidates a pending candidate',async()=>{
  for (const change of [e=>e.index.stamp='different',e=>e.state.page=2]) {
    const e=editor()
    e.state.duringRender=()=>change(e)
    await assert.rejects(e.request('删除Meta标志'),/已变化/)
    assert.equal(e.card.voiceLogoCard.hidden,true)
    assert.equal(e.state.frames,0)
  }
})

test('a page-only deletion can locate a centered wordmark and cannot cross pages silently',async()=>{
  const e=editor()
  e.state.difference={ok:true,page:1,box:[.48,.11,.55,.15]}
  await assert.rejects(e.request({page:15,brand:'meta'}),/第 15 页.*第 1 页/)
  assert.equal(e.state.frames,0)
  assert.equal((await e.request({page:1,brand:'meta'})).where,'第 1 页')
  assert.equal(e.state.frames,0)
})

test('unnamed, ambiguous and unrecognized page marks never start a blind page trial',async()=>{
  for (const target of [{page:1},{page:0,brand:'meta'},{page:1,brand:'other'},
      {page:1,brand:'meta',region:'left'},{page:1,brand:'meta',ordinal:1}]) {
    const e=editor()
    await assert.rejects(e.request(target),/品牌|页角|页码/)
    assert.equal(e.state.trials,0)
    assert.equal(e.state.frames,0)
  }
  const e=editor()
  e.index.candidates.push({...e.index.candidates[0],asset:'another/meta-logo.png'})
  await assert.rejects(e.request({page:1,brand:'meta'}),/多个标志/)
  assert.equal(e.state.trials,0)
  assert.equal(e.state.frames,0)
})

test('a figure, a non-unique source or an uncertain name still requires visual evidence',async()=>{
  for (const change of [
    (e,target)=>target.figure=1,
    e=>e.index.candidates.push({...e.index.candidates[0],asset:'assets/other-logo.pdf'}),
    e=>e.index.candidates[0].asset='assets/metadata-logo.pdf',
    e=>e.index.candidates[0].asset='assets/wordmark.png'
  ]) {
    const e=editor(), target={page:1,region:'top-left',brand:'meta'}
    change(e,target)
    e.state.evidence='Other'
    await assert.rejects(e.request(target),/未能从局部图确认/)
    assert.equal(e.state.frames,1)
  }
})

test('a weak filename needs a fresh visual result and accepts a fully spelled wordmark',async()=>{
  const target={page:1,brand:'meta',region:'top-left'}
  const correct=editor()
  correct.index.candidates[0].asset='assets/logo.pdf'
  correct.state.evidence='黑色字母 M E T A'
  assert.equal((await correct.request(target)).localCandidate,false)
  assert.equal(correct.state.frames,1)
  for (const evidence of ['Metadata','M E T A D A T A','Other','可能是 Meta',null]) {
    const e=editor()
    e.index.candidates[0].asset='assets/logo.pdf'
    e.state.evidence=evidence
    e.state.unsent=evidence===null
    const diagnostic=evidence===null ? /未收到看图结果/ : /未能从局部图确认/
    await assert.rejects(e.request(target),diagnostic)
    assert.match(e.clarification(),diagnostic)
    assert.doesNotMatch(e.clarification(),/meta|other|template\.cls|assets|mark/i)
  }
  const e=editor()
  e.state.difference={error:'试编译还改变了其他内容，未生成标志修改。'}
  await assert.rejects(e.request({page:1,brand:'meta'}),/试编译/)
  assert.equal(e.state.frames,0)
})

test('an identical corner can reuse geometry only within one unchanged edition and expires without sliding', async()=>{
  const e = editor()
  const text = '去掉第一页左上角的Meta标志'
  const first = await e.request(text)
  e.state.now = 24000
  const second = await e.request(text)
  assert.notEqual(first,second)
  assert.equal(e.state.trials,1)
  assert.equal(e.state.frames,0)
  e.state.now = 30001
  await e.request(text)
  assert.equal(e.state.trials,2)
  e.index.stamp = 'new file'
  await e.request(text)
  assert.equal(e.state.trials,3)
  e.state.edition = '43'
  await e.request(text)
  assert.equal(e.state.trials,4)
  await assert.rejects(e.request(wrong),/左下角.*左上角/)
  assert.equal(e.state.trials,5)
})
