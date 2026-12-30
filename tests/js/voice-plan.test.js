'use strict'
const {test} = require('node:test')
const assert = require('node:assert/strict')
const {create} = require('../../frontend/js/voice-plan')

const items = (n = 3) => Array.from({length:n},(_,i) => ({
  target:'公式:eq:'+i, instruction:'平方改成立方'
}))

function harness(callback) {
  const calls = [], finished = []
  const plan = create({
    render() {}, reset() {}, done:n => finished.push(n), ready:() => true,
    run(item,token,applied,choice) {
      calls.push({item,token,applied,choice})
      if (callback) return callback(plan, item, choice)
      if (!applied) plan.checking()
      return {status:'working'}
    }
  })
  return {plan,calls,finished}
}

test('a trial, a separate reviewed commit and a successful build are mandatory for every step', async () => {
  const {plan,calls,finished} = harness()
  await plan.start(items(8))
  assert.ok(plan.start(items()).error)
  for (let i=0; i<8; i++) {
    assert.deepEqual(plan.status(),{step:i+1,total:8,state:'checking'})
    assert.equal(plan.commit(),undefined)
    const {token} = calls[i]
    plan.verified(token)
    assert.equal(plan.commit(),token)
    assert.equal(plan.commit(),undefined)
    assert.equal(calls.length,i+1)
    await plan.built(token,true,true)
    await plan.built(token,true,true)
  }
  assert.deepEqual(finished,[8])
  assert.equal(plan.status(),undefined)
})

test('a failed or paused final build retries compilation without applying the edit twice', async () => {
  const {plan,calls} = harness()
  await plan.start(items())
  plan.verified(calls[0].token)
  const token = plan.commit()
  plan.built(token,false,true)
  assert.equal(plan.state,'paused')
  assert.ok(plan.revise(items()[2]).error)
  await plan.control('retry')
  assert.equal(calls[1].applied,true)
  plan.control('pause')
  await plan.control('resume')
  plan.built(calls[1].token,true,true)
  assert.equal(plan.status().step,1)
  plan.built(calls[2].token,true,false)
  assert.deepEqual(plan.status(),{step:2,total:3,state:'paused'})
  await plan.control('resume')
  assert.equal(calls[3].applied,false)
  assert.equal(calls[3].item.target,'公式:eq:1')
})

test('late lookups and trials cannot replace a corrected step or advance a cancelled plan', async () => {
  let release
  const {plan,calls} = harness((plan,item) => {
    if (item.target === '公式:eq:0') return new Promise(resolve => {release = resolve})
    plan.checking()
    return {status:'started'}
  })
  const lookup = plan.start(items())
  plan.control('pause')
  await plan.revise({target:'摘要',instruction:'精简'})
  release({text:'stale text'})
  assert.ok((await lookup).error)
  plan.verified(calls[0].token)
  assert.equal(plan.state,'checking')
  assert.equal(plan.instruction,'精简')
  plan.verified(calls[1].token)
  await plan.built(plan.commit(),true,true)
  assert.equal(calls[2].item.target,'公式:eq:1')
  plan.control('cancel')
  plan.verified(calls[2].token)
  assert.equal(plan.commit(),undefined)
  assert.equal(plan.status(),undefined)
  assert.ok(plan.control('retry').error)
})

test('ambiguous, missing and draft-only targets do not skip to the next step', async () => {
  const {plan,calls} = harness((plan,item,choice) => {
    if (item.target === '摘要') return {text:'selected text'}
    return choice ? {error:'target changed'} : {candidates:2}
  })
  await plan.start(items())
  assert.equal(plan.state,'choice')
  assert.ok((await plan.choose('第2个')).error)
  assert.equal(plan.state,'paused')
  await plan.revise({target:'摘要',instruction:'精简'})
  assert.deepEqual(plan.status(),{step:1,total:3,state:'draft'})
  assert.equal(plan.checking(),calls[2].token)
  assert.equal(plan.commit(),undefined)
})
