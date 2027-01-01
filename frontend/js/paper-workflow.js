'use strict'
// Keep authority and offsets out of model state. Only the editor knows which
// utterance authorized a draft and which exact local buffers it was based on.
;(() => {
  const complex = /对比|比较|对照|比对|矛盾|一致性|是否一致|冲突|不一致|核对|核实|印证|推导|梳理|综合|归纳|总结全文|跨(?:文件|章|节)|同步(?:改|修|更)|全文.{0,8}(?:检查|查找|分析|审查)|compare|contrast|contradict|consisten|cross[- ]check|reconcile|synthesi[sz]e/i
  const follow = /刚才|刚刚|上面|之前|上次|这(?:两|几|个|些|种)|那(?:两|几|个|些|种)|还有呢|接着|继续分析|展开说|再解释|为什么|依据呢|previous|those|these|why\b/i
  function route(goal, {explicit = false, memory = false, clarifying = false} = {}) {
    if (typeof goal !== 'string' || !goal.trim() || goal.length > 600 || /[\0-\x08]/.test(goal)) return
    const text = goal.trim()
    // Keep visual grounding and reversible controls on their native lanes.
    if (/\d+\s*页|[一二两三四五六七八九十百]+页|首页|本页|这页|当前页|左[上下]|右[上下]|截图|标志|徽标|logo|\bpage\s+\d|(?:第.?.?个|这个|这张)[图表]|编译(?:报错|错误|失败)|修复报错/i.test(text) ||
        /^(?:请|帮我|请帮我)?(?:确认|同意|放弃|取消|停止|暂停|打断|撤销|回退|回滚|重做|结束|恢复版本|打开|翻到|跳转?到|定位到?|编译|重新编译|undo|redo|cancel|stop|confirm|compile)/i.test(text)) return
    const related = memory && follow.test(text) || clarifying &&
      /^(?:是|指|就|用|看|比较|对比|请)?(?:第.{1,6}[章节]|摘要|引言|结论|方法|实验|section |chapter |abstract|methods?|results?)/i.test(text)
    if (!explicit && !complex.test(text) && !related &&
        !/(?:第.{1,5}[章节]|摘要|实验|方法|结论|引言).{0,35}(?:第.{1,5}[章节]|摘要|实验|方法|结论|引言)/.test(text)) return
    const negative = /不(?:要|用|必|许|做|能|需)|(?:^|[^分个特类])别(?:去|帮我|修改|改|动)|仅(?:做|需|分析|对比)|只(?:读|说|讲|分析|检查|回答|对比)|怎么改|如何改|建议怎么|是否(?:应|要|需|有|曾)|有没有(?:被|人)?(?:改|修)|需要修改吗|改过吗|改了什么|改动了什么|哪里需要修改|应该修改|do not|don't|no edits?|read.only|how (?:can|should|to)/i.test(text)
    const edit = /修改|改写|改成|改为|改掉|修正|纠正|修订|重写|润色|更新|精简|补充到|统一.{0,8}(?:描述|表述|术语)|调整.{0,8}(?:描述|表述)|\b(?:edit|fix|revise|rewrite|update|correct|replace|rephrase)\b/i.test(text)
    return {goal:text,mode:edit && !negative ? 'edit' : 'ask',related}
  }
  function hints(queries, prior = []) {
    const seen = new Set(), result = []
    for (const {kind,query} of [...queries,...prior]) {
      if (!['overview','section','references','search'].includes(kind) ||
          typeof query !== 'string' || query.length > 120 || /[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/.test(query) ||
          !query.trim() && !['overview','references'].includes(kind)) continue
      const key = kind+'\n'+query
      if (!seen.has(key)) result.push({kind,query})
      seen.add(key)
      if (result.length === 6) break
    }
    return result
  }

  // Keep a single in-memory snapshot of the consulted inputs. Only previously
  // confirmed edits in this plan can change the baseline for a later step.
  function prepare(steps, documents) {
    const changed = () => { throw Error('本次任务依据的原文已变化，请取消计划后重新核对。') }
    const positions = []
    const items = steps.map(({source,before,after,instruction},index) => {
      const path = source.path, original = documents.get(path)
      const offset = source.text.indexOf(before)
      if (!source.editable || !before || !after.trim() || before === after || offset < 0 ||
          source.text.lastIndexOf(before) !== offset ||
          original?.slice(source.start,source.end) !== source.text) changed()
      const start = source.start + offset, end = start + before.length
      let at = start
      for (const prev of positions) {
        if (prev.path !== path) continue
        if (prev.end <= start) at += prev.delta
        else if (prev.start < end) changed()
      }
      positions.push({path,start,end,delta:after.length-before.length})
      return {target:path+' · '+source.id,instruction,agent:{index,path,at,before,after}}
    })
    const expected = new Map(documents)
    let current = 0
    function check(step) {
      if (items[current]?.agent !== step ||
          expected.get(step.path)?.slice(step.at,step.at+step.before.length) !== step.before) changed()
    }
    async function verify(step,get) {
      check(step)
      for (const [path,text] of expected) if ((await get(path)).text !== text) changed()
      if (!await get.verify(true)) changed()
      check(step)
    }
    function advance(step,text) {
      check(step)
      const {path,at,before,after} = step, old = expected.get(path)
      if (text !== old.slice(0,at)+after+old.slice(at+before.length)) changed()
      expected.set(path,text)
      current++
    }
    return {items,verify,advance}
  }
  const lib = {route,hints,prepare}
  if (typeof module !== 'undefined') module.exports = lib
  else window.PaperWorkflow = lib
})()
