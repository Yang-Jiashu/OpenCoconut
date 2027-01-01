'use strict'
// A session owns one active user turn. A document read is speculative until
// the object has evidence in the same edition. No step in this planner can
// grant a source range, submit a patch, confirm a review or start a model.
;(() => {
  const intents = () => typeof module !== 'undefined' ? require('./voice-intent') : window.VoiceIntent
  const objects = () => typeof module !== 'undefined' ? require('./document-objects') : window.DocumentObjects
  const readers = new Set(['show_page','explain_paper','locate_source','paper_task'])
  const stale = Object.freeze({error:'本轮位置已失效。'})
  const privateRead = intent => intent?.kind==='visual' && intent.target?.ask==='document'
  const notFound = '没有核对到指定对象，请重新指定范围。'
  const channels = {typed:'输入',provider:'语音模型',local:'本机识别',editor:'编辑器'}
  const phases = {running:'核对中',correcting:'重新定位',verified:'已核对',partial:'部分命中',
    failed:'未完成',stale:'已过期',cancelled:'已打断',review:'等待确认',applied:'已写入',applying:'写入中',
    preparing:'准备中',building:'编译中',clarify:'等待选择',evidence:'已提取依据',waiting:'等待结果'}
  const tasks = {document:'文档定位',items:'图表',visual:'看图',source:'源码',page:'翻页',text:'正文',
    edit:'改稿',undo:'回退',redo:'重做',restore:'恢复',compile:'编译',question:'问答'}
  const label = event => [channels[event.origin],tasks[event.task] || '文档任务',phases[event.stage],
    event.page && '第 '+event.page+' 页',event.ms !== undefined && event.ms+' ms'].filter(Boolean).join(' · ')

  // Preserve the original scope when a provider splits a request. Only
  // pure, local PDF reads may skip the normal tool authorization path.
  function toolIntent(name,args,prior) {
    if (!readers.has(name) || !args || name==='show_page') return
    const question = name==='explain_paper' ? args.question : name==='locate_source' ? args.query : args.instruction
    if (typeof question!=='string') return
    const intent = intents().resolveQuestion(args.target || '',question,prior)
    if (privateRead(intent)) return intent
  }

  // Plans contain addresses, not model code. Sequence only explicit
  // read-only steps; mutations remain in the reviewed edit plan executor.
  function plan(text,prior) {
    if (typeof text!=='string' || text.length>600) return
    const parts = text.split(/(?:[，,。；;]\s*|\s+)(?:然后|再帮我|接着|随后|and then\b)\s*/i)
    if (parts.length<2 || parts.length>8 || parts.some(s=>!s.trim())) return
    const steps = []
    let page
    for (const part of parts) {
      const input = part.trim()
      const dependent = !page && steps.length && objects().dependency(input,steps.at(-1).target.document)
      const jump = !dependent && intents().navigation(input)
      if (jump) {
        if (page) return
        page = jump
        continue
      }
      const step = dependent || intents().resolveQuestion('',input,steps.length || page ? undefined : prior)
      if (!privateRead(step) || step.target.error) return
      if (dependent) step.follows = true
      if (page) {
        if (step.target.page && step.target.page!==page || step.target.document.kind==='bibliography') return
        delete step.target.currentPage
        step.target.page = page
        step.target.document = {...step.target.document,page,currentPage:false}
      }
      steps.push(step)
      page = null
    }
    if (!steps.length || page) return
    return steps
  }

  // In ordinary duplex mode a second recognizer may veto conflicting
  // speech. It cannot produce an approval or promote a previous turn.
  function contradictsApproval(text) {
    if (!text) return false
    if (/[?？]|不|别|別|等一下|放弃|取消|暂停|先停|保留|等等|不要|\b(?:no|not|never|stop|wait|cancel|discard|don['’]?t)\b/i.test(text))
      return true
    const intent = intents().heard(text)
    if (intent.kind==='review') return !intent.apply
    return intent.kind!=='unclear' || /确认|確認|\bconfirm\b/i.test(text)
  }

  function create({snapshot,context=()=>null,notify=()=>{},now=()=>performance.now()}) {
    let turn, counter=0, last, operation
    function publish(task,origin,stage,info={}) {
      // Keep diagnostics local and free of URLs, transcripts and source.
      last = Object.freeze({turn:counter,task,origin,stage,...info})
      notify(label(last))
    }
    function interrupt() {
      if (turn) {
        if (turn.running) publish(turn.running.task,turn.running.origin,'cancelled')
        turn.cancel.abort()
      }
      turn = null
    }
    function begin(id,prior) {
      interrupt()
      ++counter
      turn = {id,prior,frame:snapshot(),cancel:new AbortController()}
    }
    function valid(t) {
      if (!t || t!==turn || t.cancel.signal.aborted) return false
      const a = t.frame, b = snapshot()
      return a.project===b.project && a.revision===b.revision && a.pdf===b.pdf &&
        a.edition===b.edition && b.live && t.id===b.id
    }
    function same(t,token) { return valid(t) && t.running===token }
    function receipt(name,id) {
      const t = turn
      if (!t?.read || t.id!==id || !readers.has(name)) return
      const read = t.read
      return read.result.then(reply=>valid(t) && read===t.read && (!reply.page || snapshot().page===reply.page) ? reply : stale)
    }
    function check(intent,reply) {
      if (reply?.error) return reply
      if (reply?.candidates) return {...reply,error:notFound}
      const target = intent.target
      if (privateRead(intent)) {
        const hit = reply?.page, actual = snapshot().page
        if (!Number.isSafeInteger(hit) || hit<1 || hit!==actual ||
            target.page && target.document.kind!=='citationEntry' && hit!==target.page) return {error:notFound}
      }
      return reply || {error:notFound}
    }
    function run(steps,origin,execute) {
      const t = turn
      if (!valid(t)) return Promise.resolve(stale)
      const doc = steps.every(privateRead)
      const first = steps[0].target
      const task = doc ? 'document' : first.ordinal && first.ask==='explain' ? 'items' :
        Object.hasOwn(tasks,first.ask) ? first.ask : 'visual'
      // At most one provider guess and one independent transcript per turn.
      // Only a confirmed transcript can supersede the provider. A late
      // generic tool gets the existing receipt, never another navigation.
      const key = doc && JSON.stringify(steps.map(s=>[s.target.document,s.target.page,s.follows && s.question]))
      if (t.read && (origin==='provider' || t.read.origin!=='provider' || key===t.read.key && !t.read.failed))
        return t.read.result
      const token = {origin,key,task}
      const start = now()
      const prior = t.read
      t.running = token
      if (doc) t.read = token
      publish(task,origin,prior ? 'correcting' : 'running')
      token.result = (async()=>{
        let reply
        try {
          for (const request of steps) {
            if (!same(t,token)) return stale
            const step = request.follows ? objects().follow(request.question,context()) : request
            if (request.follows && (!privateRead(step) || step.target.error ||
                step.target.document.kind!==request.target.document.kind)) {
              reply = {error:notFound}
              break
            }
            reply = await execute(step,t.cancel.signal)
            if (!same(t,token)) return stale
            reply = check(step,reply)
            if (reply.error || reply.candidates) break
          }
        } catch { reply = {error:'无法核对本轮文档操作，请重试。'} }
        if (!same(t,token)) return stale
        token.failed = !!reply.error
        const stage = reply.candidates ? 'clarify' : reply.error ? 'failed' :
          doc ? 'verified' : reply.missing ? 'partial' : reply.evidence ? 'evidence' : 'waiting'
        publish(task,origin,stage,{ms:Math.round(now()-start),...(reply.page ? {page:reply.page} : {})})
        return reply
      })().finally(()=>{
        if (t.running!==token) return
        t.running = null
        if (t===turn && !valid(t)) publish(task,origin,'stale')
      })
      return token.result
    }
    function onExecution(r) {
      if (!r || !Object.hasOwn(tasks,r.operation) || !Object.hasOwn(phases,r.stage) ||
          r.stage==='verified' && (!r.pdfVerified || r.operation!=='compile' && !r.sourceVerified)) return
      // Execution already checks its active ticket. Confirming a proposal
      // may legitimately resume an older ticket after an unrelated build.
      // A background completion cannot replace a new turn's foreground trace.
      if (!operation || r.stage==='preparing' || r.stage==='applying' || r.stage==='review')
        operation = {id:r.id,turn:counter}
      if (operation.turn===counter && operation.id===r.id) publish(r.operation,'editor',r.stage)
    }
    return {begin,interrupt,run,receipt,onExecution,
      prior:id=>valid(turn) && turn.id===id ? turn.prior : null,
      reading:id=>!!turn?.read && turn.id===id,
      current:id=>valid(turn) && turn.id===id,
      // Only hold a claim about the active foreground operation. A new
      // utterance can speak while a previous build finishes in the background.
      verifying:r=>!!turn && operation?.turn===counter && operation.id===r?.id &&
        (r.stage==='applying' || r.stage==='building'),
      status:()=>last,
      close(){ interrupt(); last=operation=undefined; notify('') }}
  }
  const api = {create,plan,toolIntent,privateRead,contradictsApproval}
  if (typeof module!=='undefined') module.exports = api
  else window.VoiceHarness = api
})()
