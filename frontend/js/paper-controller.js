'use strict'
// Per-call delegation. A model can request reads and return a proposed diff.
// This controller never receives a write, compile or confirmation capability.
;(() => {
  function create({documents,available,live,startPlan,speak}) {
    const {route,hints,prepare} = window.PaperWorkflow
    const box = $('voiceAgent'), enable = $('voiceAgentEnable'), info = $('voiceAgentInfo')
    const state = $('voiceAgentState'), result = $('voiceAgentResult'), cancel = $('voiceAgentCancel')
    const sources = $('voiceAgentSources'), quotes = $('voiceAgentQuotes')
    const saved = $('voiceAgentSaved'), memoryBox = $('voiceAgentMemory')
    let generation = 0, model, enabled = false, job, memory = [], conversation, shown = 0, claimed
    let priorGoal = '', clarifying = false

    function update() {
      enable.disabled = !model || model.needsKey || !!conversation
      enable.textContent = enabled ? '本次已启用' : '本次启用'
      enable.setAttribute('aria-pressed',String(enabled))
      enable.hidden = !!conversation
      box.hidden = !available() || !!conversation && !enabled
      cancel.hidden = !job
      memoryBox.hidden = !enabled
      for (const name of ['Load','Save','Clear']) $('voiceAgent'+name).disabled = !!job || name === 'Save' && !memory.length
      $('voiceAgentHints').textContent = memory.map(({query,kind})=>query || (kind==='overview'?'全文概览':'引用')).join(' · ')
      if (model) info.textContent = model.target + (model.needsKey ? '' : conversation ?
        ' · 可直接说“对比方法和实验，若有矛盾就修正摘要”。' :
        '。启用后，会将本轮问题、追问所需的上一轮问题、检索线索和最多 6,000 字符的不同摘录发给该文字助手。每个任务最多请求 4 次，可能重复发送摘录并额外计费。每处修改需确认。')
    }
    function clearResult() {
      state.textContent = result.textContent = ''
      sources.hidden = true
      sources.open = false
      quotes.replaceChildren()
    }
    function stop(message = '已停止分析，未提交修改。') {
      if (!job) return
      const current = job
      job = null
      current.abort()
      state.textContent = message
      update()
    }
    function reset() {
      generation++
      stop()
      conversation = claimed = null
      memory = []
      priorGoal = ''
      clarifying = false
      enabled = false
      saved.textContent = ''
      memoryBox.open = false
      clearResult()
      update()
    }
    async function refresh() {
      reset()
      model = null
      info.textContent = '正在读取文字助手设置…'
      update()
      const id = generation
      try {
        const current = await window.readAISettings()
        if (generation === id && !conversation) model = current
      } catch {
        if (generation === id) info.textContent = '无法读取文字助手，请检查模型设置。'
      }
      if (generation === id) update()
    }
    enable.onclick = () => {
      if (conversation || !available() || enable.disabled) return
      if (enabled) reset()
      else { enabled = true; update() }
    }
    cancel.onclick = () => stop()
    for (const action of ['Load','Save','Clear']) {
      const button = $('voiceAgent'+action)
      button.onclick = async () => {
        if (!enabled || !available() || button.disabled) return
        const id = ++shown, token = generation, owner = project
        const current = () => token === generation && owner === project && id === shown
        try {
          const rows = await api('documentMemory',{command:'agent'+action,...(action==='Save'?{hints:memory}:{})})
          if (!current()) return
          if (action !== 'Save') {
            memory = hints(rows)
            priorGoal = ''
            clarifying = false
          }
          saved.textContent = action === 'Clear' ? '已清除本次和本机线索。' :
            action === 'Save' ? '已保存到本机。' : memory.length ? '已载入上次线索。' : '本项目还没有保存过线索。'
          update()
        } catch { if (current()) saved.textContent = '检索线索操作失败。' }
      }
    }

    function display({answer,sources:items,steps,queries},related) {
      memory = hints(queries,related ? memory : [])
      saved.textContent = ''
      result.textContent = answer
      for (const {id,path,line,quote} of items) {
        const p = document.createElement('p')
        p.textContent = id+' · '+path+' · 第 '+line+' 行\n'+quote
        quotes.append(p)
      }
      sources.hidden = !items.length
      state.textContent = !items.length ? '需要补充信息' :
        '已核对 '+items.length+' 处引文'+(steps.length ? ' · '+steps.length+' 处修改建议' : ' · 未修改')
      result.scrollTop = 0
      if (!steps.length) box.scrollIntoView({block:'nearest'})
    }
    async function run(task,controller) {
      const owner = project, path = file, version = revision, session = conversation
      const active = () => job === controller && live(session) && owner === project &&
        path === file && version === revision && !controller.signal.aborted
      const timer = setTimeout(() => {
        if (job === controller) stop('分析超时，请缩小范围后再试。')
      },120000)
      try {
        const read = documents.open(owner,path,controller.signal)
        const inputs = new Map()
        const get = Object.assign(async name => {
          const entry = await read(name)
          inputs.set(name,entry.text)
          return entry
        },{prime:read.prime,verify:read.verify})
        const context = window.PaperContext.create({project:owner,file:path,get,active})
        const output = await window.PaperReasoner.run({
          goal:task.goal,mode:task.mode,memory:task.related ? memory : [],active,
          priorGoal:task.related ? priorGoal : '',
          lookup:context.lookup,
          ask:async prompt => {
            await context.verify()
            if (!active()) throw Error()
            return api('ai',{prompt,revision:model.revision},null,controller.signal)
          },
          progress:text => { if (active()) state.textContent = text }
        })
        await context.verify()
        if (!active()) throw Error()
        const batch = output.steps.length ? prepare(output.steps,inputs) : null
        job = null
        priorGoal = task.goal
        clarifying = !output.sources.length
        display(output,task.related)
        update()
        if (batch) startPlan(batch)
        speak(output.answer + (batch ? '。请逐步核对改稿建议。' : ''))
      } catch (error) {
        if (job === controller) stop(active() && error.message || '稿件或会话已变化，请重新提问。')
      } finally { clearTimeout(timer) }
    }
    function launch(task) {
      if (!enabled || !conversation || !live(conversation) || job || !task)
        return {error:'无法启动跨章节分析。请先完成当前操作或重新提问。'}
      clearResult()
      claimed = conversation.lastAudioId
      conversation.audio?.interrupt?.()
      job = new AbortController()
      update()
      run(task,job)
      return {status:'已开始查证。结果在编辑器中展示并朗读，无需回答、改稿或调用其他工具。'}
    }
    return {reset,refresh,update,stop,launch,
      connect(session) { conversation = session; update() },
      newInput() { stop(); claimed = null },
      classify:(text,explicit = false) => enabled && route(text,{explicit,memory:memory.length > 0 || !!priorGoal,clarifying}),
      claimed:id=>enabled && claimed != null && id === claimed,
      get enabled() { return enabled && available() },
      get busy() { return !!job }
    }
  }
  window.PaperController = {create}
})()
