'use strict'
;(() => {
  const button = $('projectTools'), menu = $('toolList')
  const entries = () => [...menu.querySelectorAll('button:not(:disabled)')]
  function close(focus = false) {
    if (menu.hidden) return
    menu.hidden = true
    button.setAttribute('aria-expanded', 'false')
    if (focus) button.focus()
  }
  function show() {
    const box = button.getBoundingClientRect()
    menu.hidden = false
    button.setAttribute('aria-expanded', 'true')
    menu.style.top = (box.bottom + 5) + 'px'
    menu.style.maxHeight = Math.max(100, innerHeight - box.bottom - 15) + 'px'
    menu.style.left = Math.max(8, Math.min(box.left, innerWidth - menu.offsetWidth - 8)) + 'px'
    entries()[0].focus()
  }
  button.onclick = () => menu.hidden ? show() : close(true)
  menu.addEventListener('click', async event => {
    const entry = event.target.closest('button')
    if (!entry || !project) return
    close(true)
    if (!entry.dataset.tool) return
    const action = window.workspaceTools[entry.dataset.tool]
    try {
      if (!action) throw Error('请保存后重启 OpenCoconut，以载入新组件。')
      await action()
    } catch (e) { status('无法打开工具',e.message) }
  })
  document.addEventListener('pointerdown', event => {
    if (!menu.contains(event.target) && !button.contains(event.target)) close()
  })
  menu.onkeydown = event => {
    const items = entries()
    if (event.key === 'Escape') { event.preventDefault(); close(true); return }
    if (event.key === 'Tab') { close(true); return }
    const index = items.indexOf(document.activeElement)
    const next = {ArrowDown:index + 1, ArrowUp:index - 1, Home:0, End:items.length - 1}[event.key]
    if (next === undefined) return
    event.preventDefault()
    items[(next + items.length) % items.length].focus()
  }
  window.addEventListener('resize', () => close())
  window.addEventListener('popstate', () => close())
})()

;(() => {
  const panel = $('accelerationPanel'), refresh = $('accelRefresh')
  let ticket = 0
  async function loadStats() {
    const current = ++ticket
    refresh.disabled = true
    try {
      const {profile:p, prewarm, vImage, graph} = await api('acceleration')
      if (ticket !== current || !panel.open) return
      const platform = {darwin:'macOS', linux:'Linux', win32:'Windows'}[p.platform] || p.platform
      const apple = p.platform === 'darwin' && p.arch === 'arm64'
      const device = [platform, apple ? 'Apple Silicon' : p.arch, p.cores + ' 个逻辑核']
      if (p.performanceCores) device.push(p.performanceCores + ' 个性能核')
      if (p.memoryMiB) {
        const size = p.memoryMiB % 1024 ? p.memoryMiB + ' MiB' : p.memoryMiB / 1024 + ' GiB'
        device.push(size + (apple ? ' 统一内存' : ' 内存'))
      }
      $('accelDevice').textContent = device.join(' · ')
      $('accelStandby').textContent = prewarm
        ? (p.parallel ? '支持并行' : '空闲时可用') + ' · 最多 ' + p.prefixBytes / 1024 + ' KiB'
        : '未启用'
      $('accelProof').textContent = p.proof ? '按需可用' : '未启用'
      $('accelPNG').textContent = vImage ? 'Apple Accelerate 可用' : '通用处理'
      $('accelGraph').textContent = graph.enabled ? '已缓存 ' + graph.size + ' / ' + graph.capacity + ' 项' : '未启用'
      $('accelHits').textContent = graph.hits + ' 次命中 · ' + (graph.hits + graph.misses) + ' 次查询'
      $('accelDetails').hidden = false
    } catch (e) {
      if (ticket !== current || !panel.open) return
      $('accelDetails').hidden = true
      $('accelDevice').textContent = e.message
    } finally {
      if (ticket === current) refresh.disabled = false
    }
  }
  refresh.onclick = loadStats
  window.workspaceTools.acceleration = () => {
    if (panel.open) return
    $('accelDetails').hidden = true
    $('accelDevice').textContent = '正在读取本机加速信息…'
    panel.showModal()
    return loadStats()
  }
})()

;(() => {
  const panel = document.createElement('dialog')
  panel.id = 'shareRoom'
  panel.setAttribute('aria-label','邀请协作')
  panel.innerHTML = `
    <nav><strong>邀请协作</strong><i></i><button type="button" id="shareClose">关闭</button></nav>
    <p id="shareName"></p>
    <p>仅与信任的合作者共享。持链接者能读取、修改这份文件，并查看和提出批注与修订。署名由协作者自行填写。</p>
    <div id="shareDetails" hidden>
      <input id="shareURL" readonly aria-label="协作链接">
      <small>同机可直接打开。异地请仅转发下方协作端口，再在对方浏览器打开相同链接。请勿转发项目主页的端口。</small>
      <div id="sharePort"></div>
    </div>
    <p>链接在 8 小时后或应用退出时失效。外部替换文件会终止共享。关闭此窗口会继续共享。</p>
    <div class="row"><small id="shareInfo" role="status"></small><i></i>
      <button id="shareStop" hidden>停止共享</button>
      <button class="primary" id="shareCopy" hidden>复制链接</button>
      <button class="primary" id="shareStart" hidden>共享当前文件</button>
    </div>`
  document.body.append(panel)
  let room, session, working = false
  function display(value) {
    room = value
    $('shareName').textContent = value
      ? '正在共享' + (value.current ? '　' : '其他项目的文件　') + value.file
      : '将共享当前文件　' + session.path
    $('shareStart').hidden = !!value
    $('shareDetails').hidden = $('shareCopy').hidden = $('shareStop').hidden = !value
    $('shareURL').value = value?.url || ''
    $('sharePort').textContent = value ? '协作端口　' + value.port : ''
    $('projectTools').classList.toggle('sharing',!!value)
  }
  async function change(command) {
    const current = session
    const valid = () => current === session && panel.open && current.owner === project && current.path === file
    if (!valid()) return panel.close()
    $('shareInfo').textContent = ''
    const buttons = [$('shareStart'),$('shareStop'),$('shareCopy'),$('shareClose')]
    working = true
    for (const btn of buttons) btn.disabled = true
    try {
      if (command === 'start') await save()
      if (!valid()) return
      const next = await api('share',{command,room:room?.room})
      if (!valid()) return
      display(next)
      if (command === 'stop') $('shareInfo').textContent = '已停止共享'
    } catch (e) {
      if (valid()) $('shareInfo').textContent = e.message
    } finally {
      if (current === session) {
        working = false
        for (const btn of buttons) btn.disabled = false
      }
    }
  }
  window.workspaceTools.share = () => {
    if (panel.open || !file || !project) return
    session = {owner:project, path:file}
    room = null
    $('shareURL').value = ''
    $('shareName').textContent = '正在检查共享状态…'
    $('shareStart').hidden = $('shareStop').hidden = $('shareCopy').hidden = $('shareDetails').hidden = true
    panel.showModal()
    return change('status')
  }
  panel.oncancel = e => { if (working) e.preventDefault() }
  $('shareStart').onclick = () => change('start')
  $('shareStop').onclick = () => change('stop')
  $('shareClose').onclick = () => panel.close()
  $('shareCopy').onclick = async () => {
    try {
      await navigator.clipboard.writeText($('shareURL').value)
      $('shareInfo').textContent = '已复制'
    } catch {
      $('shareURL').select()
      $('shareInfo').textContent = '请复制已选中的链接'
    }
  }
  panel.onclose = () => {
    if (panel.open) return
    $('shareURL').value = ''
    session = room = null
    working = false
  }
})()
