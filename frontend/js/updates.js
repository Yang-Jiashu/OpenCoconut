'use strict'
;(() => {
  const panel = $('updatesDialog'), mode = $('updateMode'), notice = $('updateNotice')
  let timer, ticket = 0
  async function refresh(command = 'status') {
    const current = ++ticket
    clearTimeout(timer)
    try {
      const info = await api('updates', {command,mode:mode.value})
      if (current !== ticket) return
      const {version, latest, pending, git, available, busy, error} = info
      $('version').textContent = 'OpenCoconut ' + version + ' · 版本与更新'
      mode.value = info.mode
      mode.querySelector('[value=auto]').disabled = git
      mode.disabled = $('checkUpdate').disabled = $('installUpdate').disabled = busy
      $('installUpdate').hidden = git || !available
      notice.hidden = !available && !pending && !error
      const text = pending ? '已准备好 ' + pending + '，退出并重新启动后生效。'
        : available ? '发现新版 ' + latest + '，点击查看更新。'
        : info.checked && latest ? '已是最新稳定版或更新。'
        : info.checked ? '暂未找到稳定版。' : '尚未检查更新。'
      notice.textContent = error || text
      $('updateStatus').textContent = '当前版本 ' + version + ' · ' + (busy ? '正在检查或准备更新…' : error || text)
      $('updateHint').textContent = git ? '这是 Git 工作区。保留本地修改，请在仓库中用 git pull --ff-only 更新后重启。'
        : '更新只下载正式版，核对 SHA-256 后独立安装。不会改动论文或设置。关闭所有窗口并退出服务后重新启动，刷新页面不会切换版本。'
      if (busy) timer = setTimeout(() => refresh(), 1200)
    } catch (e) {
      if (current === ticket) $('updateStatus').textContent = e.message
    }
  }
  $('version').onclick = notice.onclick = () => { panel.showModal(); refresh() }
  $('checkUpdate').onclick = () => refresh('check')
  $('installUpdate').onclick = () => refresh('install')
  mode.onchange = () => refresh('mode')
  refresh()
})()
