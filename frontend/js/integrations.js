'use strict'
;(() => {
  const panel = document.createElement('dialog')
  panel.id = 'integrations'
  panel.setAttribute('aria-labelledby', 'integrationTitle')
  panel.innerHTML = `
    <nav><strong id="integrationTitle"></strong><i></i><button type="button">关闭</button></nav>
    <p class="integration-info"></p><div class="integration-content"></div>
    <div role="status"></div>`
  document.body.append(panel)
  const title = panel.querySelector('strong'), info = panel.querySelector('p')
  const content = panel.querySelector('.integration-content')
  const status = panel.querySelector('[role=status]'), close = panel.querySelector('button')
  let owner, working = false

  const element = (tag, text, cls) => {
    const node = document.createElement(tag)
    if (text != null) node.textContent = text
    if (cls) node.className = cls
    return node
  }
  const row = (...nodes) => {
    const box = element('div', null, 'integration-row')
    box.append(...nodes)
    return box
  }
  function button(label, fn, primary) {
    const node = element('button', label, primary ? 'primary' : '')
    node.type = 'button'
    node.onclick = () => execute(fn)
    return node
  }
  function input(label, value = '') {
    const node = element('input')
    node.setAttribute('aria-label', label)
    node.placeholder = label
    node.value = value
    return node
  }
  function list() { return element('div', null, 'integration-list') }
  function choice(box, key, label) {
    const check = input(label, key)
    check.type = 'checkbox'
    const line = element('label')
    line.append(check, element('span', label))
    box.append(line)
    return check
  }
  const selected = box => Array.from(box.querySelectorAll('input:checked'), x => x.value)
  const request = (kind, args = {}) => api('integration', {kind, ...args})
  async function execute(fn) {
    if (working || !panel.open || project !== owner) return
    working = true
    close.disabled = content.inert = true
    status.textContent = '正在处理…'
    try {
      await save()
      if (project !== owner) return
      status.textContent = await fn() || ''
    } catch (e) { status.textContent = e.message }
    finally { close.disabled = content.inert = working = false }
  }
  panel.oncancel = e => { if (working) e.preventDefault() }
  close.onclick = () => panel.close()
  panel.onclose = () => { content.replaceChildren(); owner = null }

  function open(label, description) {
    if (!project || panel.open || cm.getOption('readOnly')) return false
    owner = project
    title.textContent = label
    info.textContent = description
    status.textContent = ''
    content.replaceChildren()
    panel.showModal()
    return true
  }
  async function reload(path) {
    if (owner !== project) return
    await refreshFiles(true)
    if (owner === project && (!path || file === path)) {
      await load(owner, owner.files.includes(file) ? file : owner.main)
    }
  }

  function zotero() {
    if (!open('Zotero 文献库', '请打开 Zotero 桌面版，在设置的“高级”中允许本机应用通信。只读本机个人库，按条目 ID 生成稳定引用键，不导入附件和笔记。')) return
    const target = input('项目内 .bib 路径', owner.files.find(p => /\.bib$/i.test(p)) || 'references.bib')
    const libraries = element('datalist')
    libraries.id = 'integrationLibraries'
    for (const name of owner.files.filter(p => /\.bib$/i.test(p))) libraries.append(new Option(name, name))
    target.setAttribute('list', libraries.id)
    const query = input('按标题、作者或年份检索')
    const results = list(), pages = row()
    let lastQuery = ''
    async function search(start = 0) {
      if (!start) lastQuery = query.value.trim()
      const data = await request('search', {q:lastQuery, start})
      results.replaceChildren()
      for (const entry of data.items) {
        const byline = [entry.author, entry.year].filter(Boolean).join(' · ')
        choice(results, entry.key, entry.title + (byline ? '\n' + byline : ''))
      }
      pages.replaceChildren()
      if (start) pages.append(button('上一页', () => search(start - 25)))
      if (data.more) pages.append(button('下一页', () => search(start + 25)))
      return data.items.length ? '勾选本页文献后预览，翻页会清空选择。' : '未找到可导入的条目。'
    }
    const lookup = button('检索', () => search())
    query.onkeydown = e => { if (e.key === 'Enter' && !e.isComposing) lookup.click() }
    const form = element('div')
    form.append(row(element('span','写入'), target, libraries), row(query, lookup), results, pages,
      row(button('刷新已关联文献', () => preview(true)), button('预览勾选文献', () => preview(false), true)))
    content.append(form)
    query.focus()
    async function preview(refresh) {
      const keys = selected(results)
      if (!keys.length && !refresh) return '请先勾选本页文献。'
      const data = await request('preview', {path:target.value.trim(), keys, refresh})
      const skipped = data.skipped.length ? '已跳过缺失、重复或手动改过的条目 ' + data.skipped.join('、') : ''
      if (!data.token) return skipped || '文献已是最新版本。'
      const changes = list()
      for (const item of data.changes) {
        changes.append(element('b', (item.update ? '更新 ' : '新增 ') + item.key), element('pre', item.entry))
      }
      const back = button('返回', () => { content.replaceChildren(form) })
      const write = button('确认写入 ' + data.changes.length + ' 条', async () => {
        await request('zotero', {token:data.token, confirmed:true})
        content.replaceChildren(form)
        await reload(data.path)
        return '已更新 ' + data.path + '。使用引用工具或 \\cite{…} 插入文献。'
      }, true)
      content.replaceChildren(element('b', '即将写入 ' + data.path), changes, row(back, write))
      return skipped
    }
  }

  const labels = {'??':'新增', M:'修改', D:'删除'}
  function git() {
    if (!open('GitHub 同步', '主文件需位于普通 Git 克隆根目录，origin 指向 GitHub。使用 HTTPS 和已登录的 GitHub CLI（gh auth login）或系统凭证助手。仅同步当前同名分支。')) return
    execute(local)
  }
  async function local() {
    const data = await request('status')
    showGit(data)
    return data.staged ? '暂存区有变更，请先在外部 Git 中处理。' : '目前只检查了本地。检查远端会下载提交信息，不会推送或覆盖文件。'
  }
  function showGit(data) {
    const box = list()
    const heading = element('b', data.repo + ' · ' + data.branch + ' · ' + data.head.slice(0, 8))
    const actions = row(button('重新检查本地', local))
    const mode = data.mode
    let note = data.blocked ? '已排除 ' + data.blocked + ' 项隐藏、敏感或不支持的变更。' : ''
    content.replaceChildren(heading, box, element('small', note), actions)
    if (!mode || mode === 'push' || mode === 'clean') {
      for (const item of data.files) {
        const label = labels[item.status] + '　' + item.name
        if (mode === 'push') choice(box, item.name, label)
        else box.append(element('div', label))
      }
      if (!data.files.length) box.append(element('div', '没有可提交的本地改动。'))
    } else {
      for (const name of data.paths) box.append(element('div', name))
    }
    if (!mode) {
      if (!data.staged) actions.append(button('检查远端差异', async () => {
        const view = await request('review')
        showGit(view)
        return {push:'勾选要上传的文件，未勾选的改动会留在本地。',clean:'分支已同步。',
          pull:'只允许快进。请核对上列将变更的文件。',retry:'请检查上列待推送提交涉及的全部文件。'}[view.mode]
      }, true))
      return
    }
    if (mode === 'clean') return
    let message
    if (mode === 'push') {
      message = input('简述此次提交')
      message.maxLength = 200
      actions.before(message)
    }
    if (mode === 'retry') heading.textContent += ' · ' + data.subject
    const label = {push:'提交并推送',pull:'拉取并快进',retry:'推送已有提交'}[mode]
    actions.append(button(label, async () => {
      const names = selected(box), text = message?.value.trim()
      if (message && (!names.length || !text)) return '请勾选文件并填写提交说明。'
      const paths = message ? names : data.paths
      const review = list()
      for (const path of paths) review.append(element('div', path))
      const previous = Array.from(content.children)
      const back = button('返回核对', () => { content.replaceChildren(...previous) })
      const confirm = button('确认' + label, async () => {
        const result = await request(mode, {token:data.token, confirmed:true, names, message:text})
        content.replaceChildren(button('检查本地状态', local))
        if (result.changed) await reload()
        return result.changed ? '已快进到 ' + data.remote.slice(0,8) : '已推送提交 ' + result.commit.slice(0,8)
      }, true)
      content.replaceChildren(element('b', data.repo + ' · ' + data.branch),
        element('p', mode === 'pull' ? '本地文件将更新为远端版本 ' + data.remote.slice(0,8) + '。' :
          '这些改动将上传到 GitHub，请确认文件和提交说明中没有私密信息。'),
        element('div', text || data.subject || ''), review, row(back, confirm))
    }, true))
  }
  Object.assign(window.workspaceTools, {zotero, git})
})()
