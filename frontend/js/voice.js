'use strict'
;(() => {
  const panel = $('voicePanel'), dialog = $('voiceSettings'), key = $('voiceKey')
  const proposal = $('voiceProposal'), replacement = $('voiceReplacement')
  const {tools, instructions, capture, matches, dispatch} = window.VoiceTools
  const states = {connecting:'连接中', listening:'正在听', hearing:'听你说', speaking:'回答中', thinking:'思考中', available:'已允许调用'}
  let config, settings, settingsError, owner, target, pending, call, state, muted, request = 0, saving = false
  // The local-only ModelBest credential never enters the OpenAI settings API.
  const provider = $('voiceProvider')
  let useMini = false, useDesktop = false, miniKey = '', miniServer = '', gateway = false, omni = false
  const miniConfig = () => ({model:'MiniCPM-o-5.5',hasKey:!!(miniServer || miniKey)})
  const message = text => { $('voiceMessage').textContent = text }
  const valid = () => matches(target, cm, project, file, revision)
  const inProject = () => !panel.hidden && !!owner && owner === project
  const stale = {error:'请用户在语音面板重新指定选区或光标。'}

  function controls() {
    const active = !!call, ready = active && state !== 'connecting'
    $('voiceStart').hidden = active
    $('voiceStart').disabled = (!useDesktop && !config?.hasKey) || !valid()
    $('voiceStart').textContent = useDesktop ? '允许桌面调用' : '开始对话'
    $('voiceStop').textContent = useDesktop ? '断开' : '结束'
    $('voiceClose').title = useDesktop ? '撤销桌面授权并关闭' : '结束通话并关闭'
    $('voiceOpen').classList.toggle('live', ready)
    $('voiceStop').hidden = !active
    $('voiceSettingsOpen').disabled = active
    $('voiceInspect').hidden = !ready || call.supportsPage === false
    $('voiceConnected').hidden = !active
    $('voiceMute').hidden = $('voiceInterrupt').hidden = !ready || useDesktop
    $('voiceMute').textContent = muted ? '取消静音' : '静音'
    $('voiceMute').setAttribute('aria-pressed', String(muted))
    $('voiceShare').disabled = active && !ready
    $('voiceShare').textContent = active ? '共享当前选区或光标' : '使用当前选区或光标'
    $('voiceStatus').classList.toggle('live', ready && !muted)
    $('voiceStatus').textContent = muted ? '已静音' : states[state] || '未连接'
    $('voiceNotice').hidden = active
    $('voiceExamples').hidden = !!pending || !!$('voiceReply').textContent
  }

  async function openAISettings() {
    const data = await api('voiceSettings', {command:'get'})
    if (typeof data?.revision !== 'string' || !data.revision || typeof data.model !== 'string' ||
        !data.model || typeof data.hasKey !== 'boolean') throw Error('OpenAI 语音设置无效。')
    return data
  }

  async function refresh() {
    const id = ++request
    config = null
    $('voiceDestination').textContent = '正在读取语音设置…'
    controls()
    if (useDesktop) {
      $('voiceDestination').textContent = 'CPM-o Desktop · 本机工具'
      $('voicePrivacy').textContent = '授权后，本机工具可读取下方选区、提出修改、编译、查询状态、翻页和缩放。选区可能发给桌面端模型。写入需你确认。'
      $('voiceConnected').textContent = 'CPM-o Desktop · 在桌面端控制麦克风'
      return
    }
    try {
      const current = useMini ? miniConfig() : await openAISettings()
      if (id !== request || !inProject()) return
      config = current
      const name = miniServer ? new URL(miniServer).host : useMini ? 'ModelBest' : 'OpenAI'
      $('voicePrivacy').textContent = '开始后，麦克风声音和下方选区可发送给 ' + name +
        (miniServer ? '。改稿需你确认。' : '，按 API 用量计费。改稿需你确认。')
      $('voiceImageNote').textContent = useMini ? '确认后每秒向 ' + name + ' 发送此页，直至停止共享或结束。' :
        '只发送这张图片给 OpenAI。请核对整页内容。'
      $('voiceConnected').textContent = (useMini ? 'CPM-o 双工 · ' : '') + name + ' · ' + current.model
      $('voiceDestination').textContent = name + ' · ' + current.model +
        (current.hasKey ? '' : ' · 请先在设置中填写密钥')
      controls()
    } catch (e) {
      if (id === request) $('voiceDestination').textContent = e.message
    }
  }

  function showProvider() {
    const desktop = provider.value === 'desktop'
    const unavailable = provider.value === 'openai' && !settings
    $('voiceDesktopOptions').hidden = !desktop
    $('voiceDirectOptions').hidden = $('voiceModel').disabled = key.disabled = desktop || unavailable
    $('voiceSave').disabled = unavailable
    $('voiceSettingsError').textContent = unavailable ? settingsError : ''
    key.value = ''
    if (unavailable) return
    if (desktop) {
      const box = $('voiceDesktopConfig'), copy = $('voiceCopyConfig')
      const id = request
      copy.disabled = true
      copy.textContent = '复制 MCP 配置'
      box.value = ''
      api('desktopBridge', {command:'config'}).then(({config}) => {
        if (id !== request || !dialog.open || provider.value !== 'desktop') return
        box.value = JSON.stringify(config, null, 2)
        copy.disabled = false
      }).catch(e => {
        if (id === request && dialog.open && provider.value === 'desktop') $('voiceSettingsError').textContent = e.message
      })
      return
    }
    const custom = provider.value === 'cpmo'
    const mini = custom || provider.value === 'modelbest'
    $('voiceServerBox').hidden = $('voiceServer').disabled = !custom
    $('voiceServer').value = custom ? miniServer : ''
    $('voiceGateway').checked = custom && !!miniServer && gateway
    dialog.querySelector('label[for=voiceKey]').hidden = key.hidden = key.disabled = custom
    const current = mini ? {...miniConfig(), hasKey:!!miniKey} : settings
    key.placeholder = current.hasKey ? '已设置，留空保留现有密钥' : '请输入密钥'
    $('voiceForget').checked = false
    $('voiceRemove').hidden = custom || !current.hasKey
    $('voiceMiniHint').hidden = !mini || custom
    $('voiceMiniOptions').hidden = !mini
    $('voiceOpenAIHint').hidden = mini
    $('voiceOmni').checked = omni
    $('voiceModel').value = current.model
    $('voiceModel').readOnly = mini
    dialog.querySelector('label[for=voiceKey]').textContent = mini ? 'ModelBest API Key' : 'OpenAI API Key'
  }
  provider.onchange = showProvider
  $('voiceCopyConfig').onclick = async () => {
    const box = $('voiceDesktopConfig')
    try {
      await navigator.clipboard.writeText(box.value)
      $('voiceCopyConfig').textContent = '已复制'
    } catch {
      box.select()
      $('voiceSettingsError').textContent = '已选中配置，请手动复制。'
    }
  }
  async function openSettings() {
    if (dialog.open || saving) return
    if (call) call.stop()
    settings = null
    const id = ++request
    settingsError = '正在读取 OpenAI 语音设置…'
    provider.value = useDesktop ? 'desktop' : miniServer ? 'cpmo' : useMini ? 'modelbest' : 'openai'
    dialog.showModal()
    showProvider()
    // The local ModelBest and desktop modes are independent of OpenAI settings.
    // A late response must never reset a key typed into another provider's form.
    try {
      const current = await openAISettings()
      if (id !== request || !dialog.open) return
      settings = current
    } catch (e) {
      if (id !== request || !dialog.open) return
      settingsError = e.message + ' 可切换至 ModelBest 或 CPM-o Desktop。'
    }
    if (provider.value === 'openai') {
      showProvider()
      if (settings && !settings.hasKey) key.focus()
    }
  }

  $('voiceForget').onchange = () => { key.value = ''; key.disabled = $('voiceForget').checked }
  $('voiceForm').onsubmit = async event => {
    event.preventDefault()
    if (saving || !dialog.open) return
    if (provider.value === 'desktop') {
      useDesktop = true
      useMini = false
      miniServer = miniKey = ''
      dialog.close()
      return
    }
    if (provider.value === 'modelbest' || provider.value === 'cpmo') {
      const custom = provider.value === 'cpmo'
      const server = custom ? $('voiceServer').value.trim() : ''
      if (custom && !window.MiniCPMVoice.validServer(server)) {
        $('voiceSettingsError').textContent = '请填写本机 ws:// 或远程 wss:// 模型地址，勿包含密钥或账号。'
        return
      }
      const next = custom || $('voiceForget').checked ? '' : key.value.trim() || miniKey
      if (next && !window.MiniCPMVoice.validKey(next)) {
        $('voiceSettingsError').textContent = '请检查 ModelBest 密钥格式。'
        return
      }
      useDesktop = false
      useMini = true
      miniServer = server
      gateway = custom && $('voiceGateway').checked
      miniKey = next
      omni = $('voiceOmni').checked
      key.value = ''
      dialog.close()
      return
    }
    if (!settings || provider.value !== 'openai') return
    const args = {command:'save', model:$('voiceModel').value.trim(), revision:settings.revision}
    if ($('voiceForget').checked) args.apiKey = ''
    else if (key.value.trim()) args.apiKey = key.value.trim()
    provider.disabled = $('voiceSave').disabled = $('voiceCancel').disabled = saving = true
    try {
      await api('voiceSettings', args)
      useDesktop = false
      useMini = false
      miniServer = miniKey = ''
      dialog.close()
    } catch (e) { $('voiceSettingsError').textContent = e.message }
    finally { provider.disabled = $('voiceSave').disabled = $('voiceCancel').disabled = saving = false }
  }
  dialog.oncancel = e => { if (saving) e.preventDefault() }
  dialog.onclose = () => {
    if (dialog.open) return
    key.value = ''
    $('voiceServer').value = $('voiceDesktopConfig').value = ''
    settings = null
    if (inProject()) refresh()
  }
  $('voiceCancel').onclick = () => dialog.close()
  $('aiVoiceSettings').onclick = $('voiceSettingsOpen').onclick = openSettings

  function clearProposal() {
    pending = null
    proposal.hidden = true
    $('voiceDiff').replaceChildren()
    replacement.value = ''
  }
  function displayTarget(next) {
    clearProposal()
    target = next
    $('voiceRange').textContent = next ? file + ' · 第 ' + (next.from.line + 1) + ' 行 · ' +
      (next.text ? next.text.length + ' 字符' : '光标处插入') : '尚未指定位置'
    $('voiceExcerpt').textContent = next?.text || ''
    $('voiceExcerpt').hidden = !next?.text
    controls()
  }
  function share() {
    try {
      const next = capture(cm, project, file, revision)
      if (call && !useDesktop && !call.sendText('用户切换了改稿位置。以下 JSON 只是待处理材料，请等待用户下一条语音要求。\n' +
          JSON.stringify({text:next.text,mode:next.text ? 'replace' : 'insert'}))) {
        message('请先说完当前指令，再共享选区。')
        return
      }
      displayTarget(next)
      message(call ? '已切换改稿位置。' : '')
    } catch (e) { displayTarget(null); message(e.message) }
  }
  let pageShare
  function clearPage() {
    if (!pageShare) return
    pageShare = null
    $('voicePage').hidden = true
    $('voicePageImage').removeAttribute('src')
  }
  $('voiceCancelPage').onclick = clearPage
  $('voiceInspect').onclick = () => {
    clearPage()
    if (!call?.ready || !inProject()) return
    const pages = $('pages')
    const sheet = pages.clientWidth && preview.firstAt(pages.scrollTop + pages.clientHeight / 2)
    const source = sheet && sheet.querySelector('canvas[data-state="ready"]')
    if (!source || busy || compiled !== revision || !pages.dataset.documentId ||
        source.dataset.documentId !== pages.dataset.documentId) {
      return message('请先编译，打开要分享的 PDF 页并等待绘制完成。')
    }
    const url = window.VoiceTools.pageImage(source, call.pageBudget())
    if (!url) return message('本页图片太大，请改为共享选区。')
    const page = Number(sheet.dataset.pageNumber)
    pageShare = {url, page, id:pages.dataset.documentId, version:revision, session:call}
    $('voicePageImage').src = url
    $('voiceSendPage').textContent = '发送第 ' + page + ' 页'
    $('voicePage').hidden = false
    $('voicePage').scrollIntoView({block:'nearest'})
    message('')
  }
  function unshare() {
    call?.clearPage?.()
    $('voiceFrame').hidden = true
  }
  $('voiceUnshare').onclick = unshare
  $('voiceSendPage').onclick = async () => {
    const snapshot = pageShare
    clearPage()
    if (!snapshot || !inProject() || !call || snapshot.session !== call ||
        snapshot.version !== revision || snapshot.id !== $('pages').dataset.documentId ||
        busy || compiled !== revision) return message('页面已变化，请重新预览。')
    const sent = await call.sendPage(snapshot.url, snapshot.page)
    if (snapshot.session !== call || !inProject()) return
    if (sent && useMini) {
      $('voiceFrame').querySelector('span').textContent = '正在共享 PDF 第 ' + snapshot.page + ' 页'
      $('voiceFrame').hidden = false
    }
    message(sent ? (useMini ? '' : '已发送第 ' + snapshot.page + ' 页图像。') : '未发送，请在说完后重新预览。')
  }
  $('voiceShare').onclick = share
  cm.on('change', () => {
    if (!inProject()) return
    unshare()
    clearPage()
    if (!inProject() || !target) return
    displayTarget(null)
    message('源码已变动，请重新指定选区或光标。')
  })

  function diff() {
    if (!pending) return
    const value = replacement.value
    const output = $('voiceDiff')
    output.replaceChildren()
    // Show complete source even for very long single-line paragraphs.
    for (const [prefix, cls, text] of [['− ', 'removed', pending.text], ['+ ', 'added', value]]) {
      if (!text) continue
      const row = document.createElement('div')
      row.className = cls
      row.textContent = prefix + text
      output.append(row)
    }
    $('voiceApply').disabled = !value.trim() || value === pending.text || value.length > 12000
  }
  replacement.oninput = diff
  $('voiceDiscard').onclick = () => { clearProposal(); controls(); message('已放弃建议。') }
  $('voiceApply').onclick = () => {
    if (!pending || pending !== target || !valid() || !inProject()) {
      displayTarget(null)
      return message('改稿位置已失效，请重新选择。')
    }
    const value = replacement.value, {from, to} = pending
    if (!value.trim() || value.length > 12000 || value === pending.text) return
    const start = cm.indexFromPos(from)
    const userEdited = value !== pending.suggestion
    displayTarget(null)
    cm.operation(() => {
      cm.replaceRange(value, from, to, 'voice-edit')
      cm.setSelection(cm.posFromIndex(start), cm.posFromIndex(start + value.length))
    })
    cm.scrollIntoView(from, 48)
    // Applying a manually edited draft does not authorize sharing those edits.
    if (!userEdited) {
      try { displayTarget(capture(cm, project, file, revision)) } catch { displayTarget(null) }
    }
    message(target ? '已应用，可用编辑器的撤销恢复。' : '已应用。继续改稿前，请重新指定选区。')
  }

  const actions = {
    read() {
      if (!valid()) return stale
      return {text:target.text, mode:target.text ? 'replace' : 'insert'}
    },
    propose(text) {
      if (!valid()) return stale
      if (text === target.text) return {error:'与选区相同，没有改动。'}
      if (pending && replacement.value !== pending.suggestion)
        return {error:'用户正在手动编辑建议，请等待用户确认或放弃。'}
      pending = target
      pending.suggestion = text
      replacement.value = text
      proposal.hidden = false
      message('')
      diff()
      controls()
      $('voiceBody').scrollTop = 0
      proposal.scrollIntoView({block:'nearest'})
      return {status:'待用户在面板确认，尚未写入。'}
    },
    line(n) {
      if (n > cm.lineCount()) return {error:'行号超出文件范围。'}
      window.showPane('sourcePane')
      cm.setCursor({line:n-1,ch:0})
      cm.scrollIntoView(cm.getCursor(), 48)
      return {line:n, status:'已跳转，改稿位置未变。'}
    },
    paragraph() {
      window.showPane('sourcePane')
      let a = cm.getCursor().line, b = a
      const boundary = n => /^\s*(?:$|%|\\(?:begin|end|section|subsection|chapter|paragraph)\b)/.test(cm.getLine(n))
      if (boundary(a)) return {error:'请先定位到正文段落。'}
      while (a > 0 && !boundary(a-1)) a--
      while (b < cm.lastLine() && !boundary(b+1)) b++
      cm.setSelection({line:a,ch:0},{line:b,ch:cm.getLine(b).length})
      return {status:'已选中，用户点击共享后才能读取新选区。'}
    },
    page(n) {
      if (!$('pages').children[n-1] || !preview.numPages || n > preview.numPages)
        return {error:'请先编译或核对页码。'}
      window.showPane('previewPane')
      const pages = $('pages')
      pages.scrollTop = pages.children[n-1].offsetTop
      preview.schedule()
      return {page:n}
    },
    zoom(action) {
      window.showPane('previewPane')
      $({in:'plus',out:'minus',reset:'zoom'}[action]).click()
      return {zoom:$('zoom').textContent}
    },
    status() {
      return {status:busy ? '编译中' : !$('errors').hidden ? '编译出错' :
        compiled === revision ? '编译成功' : '待编译', pages:preview.numPages || 0}
    },
    async build() {
      await build()
      return actions.status()
    }
  }

  $('voiceStart').onclick = () => {
    if (!inProject() || call || (!useDesktop && !config?.hasKey) || !valid()) return
    message('')
    $('voiceReply').textContent = ''
    $('voiceReply').hidden = true
    const model = config
    const Client = useDesktop ? window.DesktopBridge : useMini ? window.MiniCPMVoice : window.VoiceRTC
    const session = new Client({
      projectId:project.id,
      ...(useMini ? {server:miniServer,apiKey:miniServer ? '' : miniKey,omni,gateway} : {}),
      tools, instructions,
      connect:(sdp, signal) => api('voiceConnect', {revision:model.revision,sdp}, null, signal),
      onState:next => { if (call === session) { state = next; controls() } },
      onProgress:text => { if (call === session) message(text) },
      onTranscript:text => {
        if (call !== session) return
        $('voiceReply').textContent = text.slice(0,6000)
        $('voiceReply').hidden = false
        controls()
      },
      onTool:(name, args) => {
        if (call !== session || !inProject() || document.querySelector('dialog[open]')) return stale
        return dispatch(actions, name, args)
      },
      onEnd:error => {
        if (session !== call) return
        clearPage()
        unshare()
        call = state = null
        muted = false
        controls()
        message(error || '对话已结束，麦克风已关闭。')
      }
    })
    call = session
    session.start()
  }
  $('voiceStop').onclick = () => call?.stop()
  $('voiceMute').onclick = () => { muted = !muted; call?.mute(muted); controls() }
  $('voiceInterrupt').onclick = () => call?.interrupt()

  window.openVoice = (retarget = false) => {
    if (!project) return
    if (!panel.hidden) {
      if (retarget && !call) share()
      else if (retarget) message('点击「共享当前选区或光标」切换改稿位置。')
      return
    }
    owner = project
    panel.hidden = false
    document.body.classList.add('voice-open')
    $('voiceOpen').setAttribute('aria-expanded','true')
    window.refreshLayout()
    share()
    refresh()
  }
  window.closeVoice = () => {
    if (panel.hidden) return
    request++
    call?.stop()
    owner = config = null
    displayTarget(null)
    message('')
    $('voiceReply').textContent = ''
    $('voiceReply').hidden = panel.hidden = true
    $('voiceOpen').setAttribute('aria-expanded','false')
    document.body.classList.remove('voice-open')
    window.refreshLayout()
  }
  $('voiceClose').onclick = window.closeVoice
  $('voiceOpen').onclick = () => panel.hidden ? window.openVoice() : window.closeVoice()
  window.addEventListener('pagehide', window.closeVoice)
})()
