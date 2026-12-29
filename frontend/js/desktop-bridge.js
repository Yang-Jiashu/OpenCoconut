'use strict'
// Both clients require their own explicit local grant. Neither captures audio.
window.DesktopBridge = class {
  constructor(options) {
    this.options = options
    this.supportsPage = false
    this.controller = new AbortController()
    this.id = options.projectId
    this.turn = 0
    this.codex = options.codex === true
  }

  request(command, data = {}, signal) {
    return api('desktopBridge', {command, id:this.id, owner:this.owner, ...data}, null, signal)
  }

  async start() {
    this.options.onState('connecting')
    const {signal} = this.controller
    try {
      // Allow open to finish even if the panel closes, so we can revoke it.
      const {owner} = await this.request(this.codex ? 'openCodex' : 'open')
      this.owner = owner
      if (signal.aborted) return this.revoke()
      this.options.onState('available')
      const names = {read_selection:'读取选区', propose_edit:'提出修改', compile:'编译论文',
        compile_and_show:'编译并定位 PDF', show_page:'定位 PDF', zoom_pdf:'缩放 PDF', get_status:'检查编译状态'}
      if (this.codex) Object.assign(names, {go_to_line:'定位源码', interrupt_voice:'打断语音'})
      while (!signal.aborted) {
        const {request} = await this.request('poll', {}, signal)
        if (!request || signal.aborted) continue
        const {name, args, id:requestId} = request
        let result = {error:'不支持的操作。'}
        if (Object.hasOwn(names, name)) {
          try {
            const action = this.options.onTool(name, args)
            // A cold TeX build can outlast the tool request. Let it continue
            // and keep serving status queries instead of losing the session.
            if (name === 'compile' || name === 'compile_and_show') {
              let timer
              try {
                result = await Promise.race([action, new Promise(resolve => {
                  // Keep the Codex interrupt path responsive even during a cold build.
                  timer = setTimeout(() => resolve({status:'编译中，请稍后调用 get_status 核对结果。'}), this.codex ? 100 : 4000)
                })])
              } finally { clearTimeout(timer) }
            } else result = await action
          }
          catch { result = {error:'操作失败，请检查编辑器。'} }
          if (signal.aborted) return
          this.options.onTranscript((this.codex ? 'Codex · ' : '桌面调用 · ') + names[name] + (result.error ? ' · ' + result.error : ''))
        }
        await this.request('reply', {requestId, result}, signal)
      }
    } catch (e) {
      if (!signal.aborted) this.stop(e.message || '桌面连接中断。')
    }
  }

  revoke() {
    if (this.owner) this.request('close').catch(() => {}) // Server also expires idle grants.
    this.owner = null
  }

  stop(error) {
    if (this.controller.signal.aborted) return
    this.controller.abort()
    this.revoke()
    this.options.onEnd(error || (this.codex ? 'Codex 授权已关闭。' : '授权已关闭。请在 CPM-o Desktop 结束语音会话。'))
  }
}
