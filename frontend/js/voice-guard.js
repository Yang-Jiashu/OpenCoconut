'use strict'
// One controller per protected call. Remote audio is disconnected in both
// transports before they start. Only local evidence and editor receipts speak.
;(() => {
  const toggle = $('voiceGrounding'), local = $('voiceLocalASR'), reason = $('voiceReason')
  const vision = $('voiceVision'), visionNote = $('voiceVisionInfo')
  const consent = $('voiceReasonInfo').textContent
  let generation = 0, loading = false, model, installed = false
  function reset() {
    generation++
    installed = loading = reason.checked = false
    model = null
    vision.value = 'local'
    local.checked = true
    $('voiceReasonInfo').textContent = consent
    $('voiceGuardChoices').hidden = true
  }
  function setup(refresh) {
    const configure = async () => {
      const token = ++generation
      $('voiceGuardChoices').hidden = !toggle.checked
      model = null
      installed = false
      loading = toggle.checked
      refresh()
      if (!toggle.checked) return
      const requested = reason.checked || vision.value === 'assistant'
      $('voiceReasonInfo').textContent = reason.checked ? '正在核对文字助手…' : consent
      visionNote.textContent = vision.value === 'local' ? '优先查 LaTeX 源码、图注和正文引用。识别画面中的图标或 logo 请选择看图模型。' :
        vision.value === 'voice' ? '看图时向本次语音服务发送问题和对应的 PDF 区域。只发一帧，可能计费。模型识别结果请自行核对。' : '正在核对看图模型…'
      const [status,current] = await Promise.all([
        api('voiceAsrStatus').catch(() => null),
        requested ? window.readAISettings().catch(() => null) : null
      ])
      if (token !== generation) return
      installed = status?.available === true
      local.disabled = !installed
      if (!installed) local.checked = false
      $('voiceAsrInfo').textContent = installed
        ? '同一麦克风的短片段交给本机 whisper.cpp，不另发云端。取消后依赖语音模型识别指令。'
        : '本机未安装语音识别。将依赖模型调用讲解工具，漏调时可输入问题。安装方法见使用指南。'
      if (requested) {
        if (current && !current.needsKey) model = current
        if (reason.checked) $('voiceReasonInfo').textContent = model ? model.target+'。'+consent :
          '请先配置文字助手，或取消此项以使用原文朗读。'
        if (vision.value === 'assistant') visionNote.textContent = model ?
          '看图时向 '+model.target+' 发送问题和对应的 PDF 区域，含复核最多两次请求，可能计费。模型需支持图片。' :
          '请先在模型设置中配置支持图片的助手，或选择本机定位。'
      }
      if (vision.value !== 'local' && (model || vision.value === 'voice'))
        visionNote.textContent += local.checked ? ' 识别到看图问题后自动发送。' : ' 输入问题会自动发送，口头提问需点击确认。'
      loading = false
      refresh()
    }
    toggle.onchange = reason.onchange = vision.onchange = local.onchange = configure
  }
  function ready() { return !toggle.checked || !loading && ((!reason.checked && vision.value !== 'assistant') || !!model) }

  function create({session,reading,live,dispatch}) {
    const state = $('voiceGuardState'), output = $('voiceAnswer'), heard = $('voiceHeard')
    const note = $('voiceSpeakNote'), replay = $('voiceReplay'), form = $('voiceAsk')
    const writer = reason.checked ? model : null
    const useASR = local.checked && installed
    const synth = window.speechSynthesis
    const capture = useASR && window.VoiceASR.create(() => {
      if (!closed) state.textContent = '本机麦克风分流失败，请输入问题。'
    })
    const idle = useASR ? '本机识别 · 原文问答' : '工具识别 · 原文问答'
    let turn,verification,utterance,narration,closed = false,previous = '',sequence = 0
    let recognizing = Promise.resolve()
    const visual = window.VoiceVisual.create({session,reading,live,report,state,answer,turnId:()=>sequence,
      mode:vision.value,model:vision.value === 'assistant' ? model : null})
    function stopVoice() {
      if (narration) {
        narration.controller.abort()
        narration.audio?.pause()
        narration.audio?.removeAttribute('src')
        narration = null
      }
      if (utterance) {
        utterance = null
        synth.cancel()
      }
    }
    function speak(text) {
      stopVoice()
      if (closed || !live() || !text) return
      note.hidden = true
      const unavailable = () => {
        note.hidden = false
        note.textContent = '本机没有可用的朗读声音，请查看文字或点「再听一遍」。'
      }
      const content = text.replace(/^以下是[^\n]+\n/,'').replace(/\[S\d+\]/g,'').trim()
      const language = /[\u3400-\u9fff]/.test(content) ? 'zh' : 'en'
      // WebKit and some Edge builds may list no local voices. Render only
      // validated text in the OS, then play it here so interruption still
      // works and a late result has no way to speak on its own.
      async function systemVoice() {
        const item = narration = {controller:new AbortController()}
        const active = () => item === narration && !closed && live()
        try {
          const result = await api('voiceSpeak',{text:content,lang:language},null,item.controller.signal)
          if (!active()) return
          const audio = item.audio = new Audio()
          audio.onended = () => { if (active()) narration = null }
          audio.onerror = () => { if (active()) unavailable() }
          audio.src = 'data:audio/wav;base64,'+result.wav
          await audio.play()
        } catch { if (active()) unavailable() }
      }
      try {
        const voices = synth?.getVoices().filter(v => v.localService) || []
        const voice = voices.find(v => v.lang.toLowerCase().startsWith(language))
        if (!voice) return systemVoice()
        const next = new SpeechSynthesisUtterance(content)
        next.lang = voice.lang
        next.voice = voice
        next.onend = () => { if (utterance === next) utterance = null }
        next.onerror = () => { if (utterance === next) { utterance = null; systemVoice() } }
        utterance = next
        synth.speak(next)
      } catch { systemVoice() }
    }
    function invalidate(moved = false) {
      if (moved) previous = ''
      visual.clear(moved)
      stopVoice()
      verification?.abort()
      verification = null
      output.textContent = ''
      output.hidden = replay.hidden = note.hidden = true
      state.textContent = idle
    }
    function report(text,label = idle) {
      if (!live() || closed) return
      state.textContent = label
      output.textContent = text
      output.hidden = replay.hidden = false
      speak(text)
    }
    function dismiss() {
      if (!turn) return
      clearTimeout(turn.timer)
      clearTimeout(turn.expiry)
      turn.unlock()
      turn = null
    }
    function interrupt() {
      sequence++
      dismiss()
      invalidate()
      if (capture) capture.clear()
      heard.textContent = ''
      heard.hidden = true
    }
    function current(t) {
      return !closed && t === turn && t.id === session.lastAudioId && live()
    }
    function begin(id) {
      if (closed || !live()) return interrupt()
      sequence++
      // Stitch brief hesitations only while waiting for end-of-speech.
      if (capture && turn?.recording && !turn.settling) capture.clear()
      dismiss()
      reading.clear()
      if (capture) capture.begin()
      const t = turn = {id,recording:!!capture,answered:false,page:preview.proofPage(),
        doc:project,version:revision,path:file,from:cm.indexFromPos(cm.getCursor('from')),to:cm.indexFromPos(cm.getCursor('to'))}
      t.wait = new Promise(resolve => { t.unlock = resolve })
      if (!capture) t.unlock()
      heard.hidden = true
      state.textContent = useASR ? '正在听 · 本机识别' : idle
      t.expiry = setTimeout(() => {
        if (turn !== t || t.intent || t.answered) return
        dismiss()
        if (capture) capture.clear()
        report('没有识别到完整指令，请重说或输入问题。')
      },30000)
    }

    function resultFor(name,reply) {
      if (reply?.logoStarted) return '正在本机核对标志的位置。'
      if (reply?.error) return '没有完成这次操作，请查看面板提示。'
      if (reply?.candidates) return '有多个匹配位置，请说第几个。'
      if (reply?.proposal_id) return '请核对修改建议，再说确认或放弃。'
      if (reply?.evidence) return ''
      switch (name) {
        case 'locate_source': return '已定位。'
        case 'show_page': case 'compile_and_show': return Number.isInteger(reply?.page) ? '已打开第'+reply.page+'页。' : ''
        case 'get_status': case 'compile': return ['编译中','编译出错','编译成功','待编译'].includes(reply?.status) ? reply.status : ''
        case 'propose_edit': return '请核对修改建议。'
        case 'paper_task': case 'rewrite_selection': case 'paper_plan': case 'fix_compile_error':
          return '请查看面板中的任务进度。'
        case 'review_edit': case 'history_edit': case 'file_version': return '请查看编辑器中的处理结果。'
        default: return ''
      }
    }
    async function execute(t,name,perform) {
      if (!current(t)) return {error:'语音轮次已结束。'}
      t.answered = true
      clearTimeout(t.expiry)
      clearTimeout(t.timer)
      const reply = await perform()
      if (current(t) && !verification) {
        const status = resultFor(name,reply)
        if (status) report(status)
      }
      return reply
    }
    function settle(t,intent) {
      if (!current(t)) return
      t.intent = intent
      clearTimeout(t.expiry)
      t.unlock()
      if (intent.kind === 'visual') {
        t.answered = true
        previous = ''
        visual.run(intent,true)
      } else if (intent.kind === 'question' || intent.kind === 'action') {
        visual.forget()
        const name = intent.name || 'explain_paper'
        const args = intent.args || {target:intent.target,question:intent.question}
        execute(t,name,() => dispatch(name,args,{speechId:t.id})).catch(() => {
          if (current(t)) report('未能核对这次请求，请重新提问。')
        })
      } else if (intent.kind === 'unclear') {
        dismiss()
        report('没听清具体要求，请重说或输入问题。')
      } else awaitTool(t)
    }
    function awaitTool(t) {
      if (t.answered) return
      t.timer = setTimeout(() => {
        if (turn !== t || t.answered) return
        dismiss()
        // Never interpret an assistant answer as a missing user transcript.
        report('没有收到可执行的指令，请重新指定位置或输入问题。')
      },5500)
    }
    function end(id) {
      const t = turn
      if (!t || t.id !== id) return
      if (!current(t)) return interrupt()
      if (!capture) return awaitTool(t)
      t.settling = true
      const limit = performance.now()+1800
      async function transcribe() {
        if (turn !== t) return
        if (!current(t)) return interrupt()
        // Quiet syllables can fall below the provider's VAD threshold.
        // Keep the tail briefly, with a hard bound in a noisy room.
        if (capture.recent() && performance.now() < limit) {
          t.timer = setTimeout(transcribe,100)
          return
        }
        const audio = capture.finish()
        t.recording = t.settling = false
        state.textContent = '正在本机识别问题…'
        // Aborting a fetch cannot stop an already running local process.
        // Wait for that slot and discard superseded turns before dispatch.
        await recognizing
        if (!current(t)) return
        recognizing = audio ? api('voiceTranscribe',{audio}).catch(() => null) : Promise.resolve(null)
        const result = await recognizing
        if (!current(t)) return
        if (t.doc !== project || t.path !== file || t.version !== revision ||
            t.from !== cm.indexFromPos(cm.getCursor('from')) || t.to !== cm.indexFromPos(cm.getCursor('to'))) {
          dismiss()
          return report('位置已变化，请重新说一次。')
        }
        const text = typeof result?.text === 'string' ? result.text.trim() : ''
        heard.hidden = !text
        heard.textContent = '听到的内容 · '+text.slice(0,600)
        const intent = window.VoiceIntent.heard(text,previous,visual.context())
        if (intent.kind === 'visual' && intent.target.currentPage && t.page !== preview.proofPage()) {
          dismiss()
          return report('预览页已变化，请再说一次页码。')
        }
        settle(t,intent)
      }
      t.timer = setTimeout(transcribe,300)
    }
    async function tool(name,args,meta,perform) {
      const t = turn, blocked = {error:'本轮未授权此操作，等待下一次用户指令。'}
      if (name === 'report_visual') return visual.receive(args)
      if (!t || !current(t) || (meta?.speechId && meta.speechId !== t.id)) return blocked
      if (capture) {
        await t.wait
        if (!current(t) || !window.VoiceIntent.allows(t.intent,name,args)) return blocked
      } else {
        if (t.visual) return blocked
        const question = name === 'explain_paper' ? args?.question :
          name === 'locate_source' ? args?.query : name === 'paper_task' ? args?.instruction : null
        if (!t.answered && typeof question === 'string' && question.length <= 600 && meta?.speechId === t.id &&
            !(name === 'paper_task' && window.VoiceIntent.logo(args.target+' '+question))) {
          const prior = visual.context()
          const specified = typeof args?.target === 'string' && window.VoiceIntent.visual(args.target)
          const intent = specified && window.VoiceIntent.visual(args.target+'，'+question,prior) ||
            window.VoiceIntent.visual(question,prior)
          if (intent) {
            t.answered = t.visual = true
            clearTimeout(t.timer)
            clearTimeout(t.expiry)
            previous = ''
            // A provider-generated tool argument is never consent to upload.
            visual.run(intent,false)
            return {status:'编辑器正在本机定位 PDF 依据。不要代答或再调用改稿工具。'}
          }
        }
      }
      return execute(t,name,perform)
    }
    async function answer(packet,question,page,trusted = true,verify) {
      if (!page && packet.scope !== 'figure') {
        invalidate()
        visual.forget()
      }
      if (!live() || closed) return
      if (turn) { turn.answered = true; clearTimeout(turn.timer) }
      const controller = verification = new AbortController()
      const signal = controller.signal, id = session.lastAudioId
      const active = () => live() && !closed && !signal.aborted && id === session.lastAudioId
      previous = page ? '' : packet.scope === '论文摘录' ? '全文' : packet.scope === '章节正文' ? '本节' : '当前位置'
      state.textContent = writer && trusted ? '正在生成讲解并核对原文…' : '正在核对原文…'
      const ask = writer && trusted && (async prompt => {
        if (!active()) throw Error()
        const request = new AbortController(), abort = () => request.abort()
        signal.addEventListener('abort',abort,{once:true})
        const timeout = setTimeout(abort,15000)
        try { return await api('ai',{prompt,revision:writer.revision},null,request.signal) }
        finally { clearTimeout(timeout); signal.removeEventListener('abort',abort) }
      })
      let result
      try { result = await window.VoiceAnswer.answer({packet,question,ask,active}) } catch {}
      if (!active()) return
      if (ask && verify && !await verify().catch(()=>false)) {
        if (active()) {
          reading.clear(true)
          report('原文已变化，请重新提问。','已放弃旧回答')
        }
        return
      }
      if (!active()) return
      const mode = result?.kind
      const label = mode === 'verified' ? '文字助手讲解 · 已复核引文' :
        mode === 'quotes' ? (ask ? '讲解未通过核对 · 改读原文' : '原文摘录') : '依据不足'
      report((page ? 'PDF 第 '+page+' 页。' : '')+(result?.text || '没有找到足够的原文依据。'),label)
    }
    form.onsubmit = async event => {
      event.preventDefault()
      const text = $('voiceQuestion').value.trim()
      if (!live() || !text || closed) return
      interrupt()
      const ticket = sequence
      const intent = window.VoiceIntent.route(text,previous,visual.context())
      if (intent.kind === 'visual') {
        previous = ''
        return visual.run(intent,true)
      }
      visual.forget()
      const target = intent.kind === 'question' ? intent.target : text
      if (target.length > 120) return report('请指定章节或全文。')
      const reply = await reading.explain(target,text)
      if (closed || !live() || ticket !== sequence || reply.evidence) return
      report(reply.candidates ? '请从候选列表指定一个位置。' : reply.error || '没有找到足够的正文，请换个位置。')
    }
    replay.onclick = () => { if (!output.hidden) speak(output.textContent) }
    $('voiceGuard').hidden = false
    state.textContent = idle
    try { synth?.getVoices() } catch { /* use the operating system */ }
    return {
      begin,end,tool,answer,interrupt,invalidate,report,
      attach:stream => { if (capture) capture.attach(stream) },
      mute(value) { interrupt(); if (capture) capture.mute(value) },
      close() {
        closed = true
        interrupt()
        visual.close()
        if (capture) capture.close()
        form.onsubmit = replay.onclick = null
        $('voiceQuestion').value = ''
        $('voiceGuard').hidden = true
      }
    }
  }
  window.VoiceGuard = {setup,ready,create,reset}
})()
