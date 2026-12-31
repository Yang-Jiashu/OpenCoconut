'use strict'
// Only show key presence. Never populate a password field with stored data.
window.credentialChoice = prefix => {
  const key = $(prefix+'Key'), forget = $(prefix+'Forget'), remember = $(prefix+'Remember')
  let stored, available, problem
  function describe() {
    remember.disabled = !available || forget.checked
    $(prefix+'KeyInfo').textContent = forget.checked ? '保存后清除当前服务的密钥。'
      : problem || (!available ? '系统凭据存储不可用，无法记住新密钥。'
        : stored && !remember.checked ? '保存时会删除系统中该服务的密钥。'
        : stored ? '密钥已存入系统凭据库，留空可继续使用。'
        : remember.checked ? '保存到系统凭据库，重启后自动使用。'
        : '未勾选时仅临时使用。')
  }
  remember.onchange = describe
  forget.onchange = () => {
    key.value = ''
    key.disabled = forget.checked
    describe()
  }
  return {
    reset(config) {
      available = !!config.canRemember
      stored = remember.checked = !!config.remembered
      problem = config.storageError
      forget.checked = key.disabled = false
      key.value = ''
      key.placeholder = config.hasKey ? '已设置，留空保留原密钥' : '如服务要求，请输入密钥'
      $(prefix+'Remove').hidden = !config.hasKey && !stored
      describe()
    },
    fields() {
      if (forget.checked) return {apiKey:'',remember:false}
      const value = key.value.trim()
      return {...(value ? {apiKey:value} : {}),remember:remember.checked}
    }
  }
}
;(() => {
  const panel = $('aiSettings'), fields = $('aiFields'), service = $('aiProvider')
  const address = $('aiBaseUrl'), model = $('aiModel'), key = $('aiKey')
  const choice = window.credentialChoice('ai')
  const error = $('aiSettingsError')
  const presets = {
    codex: {name:'Codex', url:''},
    openai: {name:'OpenAI', url:'https://api.openai.com/v1'},
    deepseek: {name:'DeepSeek', url:'https://api.deepseek.com'},
    compatible: {name:'OpenAI 兼容', url:''},
    ollama: {name:'Ollama', url:'http://127.0.0.1:11434'}
  }
  let saved, generation = 0, saving = false
  const preset = config => config.provider === 'compatible'
    ? ['openai','deepseek'].find(k => presets[k].url === config.baseUrl) || 'compatible'
    : config.provider
  const provider = () => ['openai','deepseek'].includes(service.value) ? 'compatible' : service.value
  const path = type => type === 'ollama' ? '/api/chat' : '/chat/completions'

  // Resolve the destination from the server's normalized configuration, never
  // from unsaved form controls. A read only contacts the local editor.
  async function read() {
    const config = await api('aiSettings', {command:'get',includeStorage:true})
    if (!config?.revision || !['codex','compatible','ollama'].includes(config.provider)) {
      throw Error('无法读取模型设置，请重新启动 OpenCoconut。')
    }
    const serviceId = preset(config)
    const name = presets[serviceId].name
    const needsKey = ['openai','deepseek'].includes(serviceId) && !config.hasKey
    const target = config.provider === 'codex'
      ? 'Codex CLI · ' + (config.model || '默认模型')
      : name + ' · ' + config.model + ' · ' + config.baseUrl + path(config.provider)
    return {...config, name, needsKey, target:target + (needsKey ? ' · 请在模型设置中填写密钥' : '')}
  }

  function resetKey() {
    const base = address.value.trim().replace(/\/+$/, '').replace(/^[a-z]+:\/\/[^/]+/i,s => s.toLowerCase())
    const matches = item => item.provider === provider() && item.baseUrl === base
    const stored = saved.savedTargets?.some(matches)
    choice.reset(matches(saved) ? saved : {canRemember:saved.canRemember,hasKey:stored,remembered:stored})
    key.disabled = provider() === 'codex'
  }
  function changeService() {
    const type = provider(), cli = type === 'codex', same = preset(saved) === service.value
    const custom = service.value === 'compatible'
    $('aiHint').textContent = cli ? '使用本机已登录的 Codex CLI，留空沿用默认模型。'
      : type === 'ollama' ? '请先启动 Ollama，并填写已安装的模型名称。'
      : '填写服务提供的模型 ID。请仅使用可信服务。'
    $('aiAddress').hidden = $('aiSecret').hidden = address.disabled = cli
    address.readOnly = !custom && type !== 'ollama'
    address.value = same ? saved.baseUrl : presets[service.value].url
    $('aiPath').textContent = '自动追加 ' + path(type) + '，仅本机地址允许 HTTP。'
    model.placeholder = cli ? '可选' : type === 'ollama' ? '例如 qwen3:8b' : '模型 ID'
    model.required = !cli
    model.value = same ? saved.model : ''
    resetKey()
    error.textContent = ''
  }
  service.onchange = changeService
  address.oninput = resetKey

  async function open() {
    if (panel.open || saving) return
    const ticket = ++generation
    fields.hidden = fields.disabled = $('aiSave').disabled = true
    error.textContent = '正在读取模型设置…'
    panel.showModal()
    try {
      const current = await read()
      if (ticket !== generation || !panel.open) return
      saved = current
      service.value = preset(saved)
      changeService()
      fields.hidden = fields.disabled = $('aiSave').disabled = false
      service.focus()
    } catch (e) {
      if (ticket === generation && panel.open) error.textContent = e.message
    }
  }
  $('aiForm').onsubmit = async event => {
    event.preventDefault()
    if (!panel.open || !saved || fields.disabled) return
    const data = {command:'save', revision:saved.revision, provider:provider(),
      baseUrl:address.value.trim(), model:model.value.trim()}
    if (provider() !== 'codex') Object.assign(data,choice.fields())
    fields.disabled = $('aiSave').disabled = $('aiCancel').disabled = saving = true
    error.textContent = ''
    try {
      await api('aiSettings', data)
      key.value = ''
      panel.close()
    } catch (e) {
      error.textContent = e.message
    } finally {
      fields.disabled = $('aiSave').disabled = $('aiCancel').disabled = saving = false
    }
  }
  panel.oncancel = e => {
    if (saving) e.preventDefault()
    else key.value = ''
  }
  panel.onclose = () => {
    if (panel.open) return
    generation++
    saved = null
    key.value = ''
  }
  $('aiCancel').onclick = () => {
    key.value = ''
    panel.close()
  }
  $('homeAI').onclick = $('panelAI').onclick = window.workspaceTools.aiSettings = open
  window.readAISettings = read
})()
