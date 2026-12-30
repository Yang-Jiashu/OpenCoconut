'use strict'
;(() => {
  const size = bytes => bytes < 1048576 ? Math.ceil(bytes/1024)+' KiB' : (bytes/1048576).toFixed(1)+' MiB'
  async function mount({root,valid,button,element,when,message,selectedKey,restored}) {
    const baseline = old, version = revision
    const active = () => valid() && root.isConnected
    function check() {
      if (!active() || dirty || saving || revision !== version || baseline !== old)
        throw Error('稿件有变化，请重新打开历史版本。')
    }
    root.className = 'oc-project-history'
    root.innerHTML = '<div class="oc-row"><input id="ocSnapshotName" aria-label="项目快照名称" maxlength="80" placeholder="给整篇论文取一个版本名，例如「送审稿」"></div>' +
      '<div class="oc-revisions"><div id="ocSnapshots" aria-label="项目快照列表"></div>' +
      '<section id="ocSnapshotDetail" aria-live="polite"></section></div>' +
      '<small>包含源码、参考文献和插图，跳过隐藏文件和主文件生成的 PDF。快照仅保存在本机项目中，最多 40 个命名快照，另保留最近的回滚备份。</small>'
    const name = $('ocSnapshotName'), list = $('ocSnapshots'), detail = $('ocSnapshotDetail')
    let generation = 0
    const save = button('保存项目快照',async () => {
      check()
      if (!name.value.trim()) throw Error('请填写快照名称。')
      message('正在保存项目文件…')
      const row = await api('projectCheckpoint',{old:baseline,title:name.value.trim()})
      if (!active()) return
      message('')
      name.value = ''
      await render(row.key)
    },'primary')
    save.id = 'ocSaveSnapshot'
    name.after(save)
    name.onkeydown = e => {
      if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); save.click() }
    }
    async function render(key) {
      const turn = ++generation
      const rows = await api('projectHistory')
      if (!active() || generation !== turn) return
      list.replaceChildren()
      if (!rows.length) {
        list.textContent = '还没有项目快照'
        detail.replaceChildren(element('strong','保留一份完整稿件'),
          element('p','在大改或投稿前保存快照。需要回退时，可以先看哪些文件会被覆盖、哪些会被找回。'))
        return
      }
      const selected = rows.find(r => r.key === key) || rows[0]
      for (const row of rows) {
        const entry = button('',() => select(row))
        entry.dataset.key = row.key
        entry.append(element('b',row.title),element('small',when(row.at)),
          element('small',(row.automatic ? '自动备份' : row.author)+' · '+row.count+' 个文件 · '+size(row.bytes)))
        list.append(entry)
      }
      await select(selected)
    }
    async function select(item) {
      check()
      const turn = ++generation
      for (const node of list.children) {
        if (node.dataset.key === item.key) node.setAttribute('aria-current','true')
        else node.removeAttribute('aria-current')
      }
      const title = element('strong',item.title)
      const remove = button('删除快照',() => confirm('delete'))
      remove.id = 'ocDeleteSnapshot'
      const head = element('div','','oc-row')
      head.append(title,remove)
      const summary = element('div','正在核对当前项目…')
      const files = element('div','','oc-snapshot-files')
      const controls = element('div','','oc-row')
      const question = element('div','','oc-snapshot-confirm')
      question.hidden = true
      detail.replaceChildren(head,summary,files,controls,question)
      let preview, prune
      function confirm(mode) {
        check()
        const deletion = mode === 'delete'
        const extra = prune?.checked === true
        const prompt = deletion ? '确定永久删除这份快照？项目文件将保留。' :
          '恢复「'+item.title+'」前会自动备份整个项目。'+(extra ? '将移除快照外的文件。' : '保留后来新增的文件。')+
          '恢复后会结束当前语音会话，重新载入并编译。'
        const commit = button(deletion ? '确认删除快照' : '确认恢复项目', async () => {
          check()
          if (turn !== generation) return
          if (deletion) {
            await api('projectDelete',{key:item.key})
            if (active()) await render()
          } else {
            message('正在备份当前项目并恢复快照…')
            const result = await api('projectRestore',{key:item.key,token:preview.token,prune:extra,old:baseline})
            if (active()) await restored(result.backup)
          }
        },deletion ? 'oc-danger' : 'primary')
        commit.id = 'ocCommitSnapshot'
        question.replaceChildren(element('div',prompt),button('取消',() => { question.hidden = true }),commit)
        question.hidden = false
        question.scrollIntoView({block:'nearest'})
      }
      preview = await api('projectPreview',{key:item.key,old:baseline})
      if (!active() || turn !== generation) return
      const changes = preview.changes
      const extras = changes.filter(c => c.kind === 'extra').length
      const modified = changes.filter(c => c.kind === 'modify').length
      const missing = changes.length - extras - modified
      summary.textContent = !changes.length ? '项目文件与快照一致' :
        '覆盖 '+modified+' · 找回 '+missing+' · 快照外 '+extras
      const recover = button('恢复项目…',() => confirm('restore'),'primary')
      recover.id = 'ocRestoreSnapshot'
      if (extras) {
        prune = element('input')
        prune.type = 'checkbox'
        prune.id = 'ocPrune'
        const label = element('label')
        label.append(prune,' 同时移除快照外的 '+extras+' 个文件')
        controls.append(label)
      }
      function update() {
        question.hidden = true
        const labels = {modify:'覆盖',restore:'找回',extra:prune?.checked ? '移除' : '保留'}
        const rows = document.createDocumentFragment()
        for (const change of changes) {
          const row = element('div')
          const kind = change.kind === 'extra' && prune.checked ? 'remove' : change.kind
          row.append(element('span',labels[change.kind],kind),element('code',change.file))
          rows.append(row)
        }
        files.replaceChildren(rows)
        recover.disabled = !(modified || missing || prune?.checked)
      }
      if (prune) prune.onchange = update
      controls.append(recover)
      update()
    }
    await render(selectedKey)
  }
  window.ProjectVersions = {mount}
})()
