'use strict'
// The editor owns the sequence. A plan never carries approval or replacement
// text. Every retry has a fresh attempt, even for the same step and source.
;(() => {
  function create({run, reset, render, ready, done}) {
    let steps, index, state, attempt, applied
    const status = () => steps && {step:index+1,total:steps.length,state}
    function show(next, reason) {
      state = next
      render(steps, status(), reason)
    }
    function stop() {
      if (!steps) return
      steps = attempt = state = undefined
      reset()
      render()
    }
    function pause(reason = '已暂停。继续时重新核对当前步骤。') {
      if (!steps || state === 'paused') return
      attempt = undefined
      reset()
      show('paused', reason)
    }
    async function execute(choice) {
      if (!ready()) {
        pause('请先回到编辑器并恢复对话。')
        return {error:'计划已暂停，请稍后继续。'}
      }
      const token = attempt = {}
      show(applied ? 'building' : 'locating')
      let reply
      try { reply = await run(steps[index], token, applied, choice) }
      catch { reply = {error:'这一步未完成，请检查当前文件后重试。'} }
      if (token !== attempt) return {error:'这次操作已结束，请检查计划进度。'}
      if (reply.error || reply.requestShare || reply.navigationOnly) {
        pause(reply.error || '需要具体的段落或公式，无法只根据文件名改稿。')
        return {error:'这一步未完成，计划已暂停。请检查目标或取消计划。'}
      }
      if (state === 'locating') {
        if (reply.candidates) show('choice')
        else if (reply.text) show('draft')
        else {
          pause('没有收到可验证的修改建议。')
          return {error:'计划已暂停，请重试。'}
        }
      }
      return {...reply, plan:status()}
    }
    function start(items) {
      if (steps) return {error:'已有计划，请先完成或取消。'}
      steps = items
      index = 0
      applied = false
      return execute()
    }
    function control(action) {
      if (!steps) return {error:'没有进行中的计划。'}
      if (action === 'cancel') {
        stop()
        return {status:'已取消剩余步骤，保留已应用的改动。'}
      }
      if (action === 'pause') {
        pause()
        return {status:'计划已暂停。',plan:status()}
      }
      if (state !== 'paused' || !['resume','retry'].includes(action))
        return {error:'只有暂停的计划可以继续。'}
      return execute()
    }
    function choose(ordinal) {
      if (state !== 'choice') return {error:'请先等待候选位置。'}
      return execute(ordinal)
    }
    function revise(item) {
      if (state !== 'paused' || applied) return {error:'只能更改暂停中且还没应用的步骤。'}
      steps[index] = item
      return execute()
    }
    function checking() {
      if (state !== 'locating' && state !== 'draft') return
      show('checking')
      return attempt
    }
    function verified(token) {
      if (token && token === attempt && state === 'checking') show('review')
    }
    function commit() {
      if (state !== 'review') return
      applied = true
      show('building')
      return attempt
    }
    function built(token, ok, proceed) {
      if (!token || token !== attempt || state !== 'building') return
      if (!ok) return pause('已应用，正式编译未通过。继续将只重编本步，或取消计划后修复。')
      if (index+1 === steps.length) {
        const count = steps.length
        stop()
        done(count)
        return
      }
      index++
      applied = false
      if (!proceed) return pause('上一步已通过。继续时将定位下一处。')
      return execute()
    }
    return {start, control, status, stop, pause, choose, revise, checking, verified, commit, built,
      get state() { return state }, get instruction() { return steps?.[index].instruction }}
  }
  if (typeof module !== 'undefined') module.exports = {create}
  else window.VoicePlan = {create}
})()
