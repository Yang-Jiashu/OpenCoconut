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
    VoiceVisual:{valid:v=>v?.certain,raster:async()=> 'crop'},
    VoiceLogoProof:{verify:async()=>({ok:true,page:1,box:[.1,.12,.18,.14]})}
  }
  const file = hit.path
  const context = {window,file,index,project:{id:'paper',files:[file]},revision:5,compiled:5,busy:false,dirty:false,
    client:'test',preview:{doc:{numPages:93},proofPage:()=>state.page},
    crypto:webcrypto,performance:{now:()=>state.now},clearTimeout,setTimeout,
    $:()=>({hidden:true,dataset:{documentId:state.edition}}),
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
    job.receive({request:prompt.match(/request=([a-f0-9]+)/)[1],certain:true,observation:'Logo',evidence:state.evidence})
    return true
  }}
  async function request(text) {
    job = {session,speechId:++session.lastAudioId,controller:new AbortController()}
    const target = logo(text,false,null,r=>window.VoiceLogo.correction(session,r,false))
    if (!target || target.error) throw Error('missing correction')
    return window.VoiceLogo.prepare(job,target,()=>true,()=>{})
  }
  return {request,index,state,session}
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
  assert.equal(e.state.frames,1)
  assert.equal(e.state.trials,1)
})
