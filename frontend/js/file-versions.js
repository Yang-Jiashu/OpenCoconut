'use strict'
;(() => {
  const types = {
    voice:'语音改稿',voiceUndo:'语音撤销',voiceRedo:'语音重做',voiceRestore:'语音回滚',voiceCheckpoint:'语音命名',
    ai:'AI 改稿',merge:'合并修改',accept:'接受修订',beforeRestore:'回滚前',
    restore:'回滚',undoVersion:'撤销回滚',before:'修改前',manual:'自动保存'
  }
  function type(item) {
    if (item.origin?.startsWith('voice')) return 'voice'
    if (['restore','beforeRestore','undoVersion'].includes(item.origin)) return 'restore'
    if (item.origin === 'ai') return 'ai'
    return 'manual'
  }
  async function mount({root,valid,button,element,when,restore,undo,message,diff,selectedKey}) {
    const baseline = old
    const active = () => root.isConnected && valid()
    const fresh = () => active() && old === baseline && !dirty && !saving
    const check = () => {
      if (!fresh()) throw Error('文件已变化，请重新打开历史版本。')
    }
    root.classList.add('oc-file-history')
    root.innerHTML = `
      <div class="oc-row oc-checkpoint">
        <input id="ocName" placeholder="为当前稿取名，例如「投稿前」" maxlength="80" aria-label="版本名称">
      </div>
      <div class="oc-revisions">
        <div class="oc-file-timeline">
          <input id="ocVersionSearch" type="search" placeholder="搜索名称或作者" aria-label="搜索名称或作者">
          <div class="oc-row">
            <select id="ocVersionFilter" aria-label="筛选版本">
              <option value="all">全部版本</option><option value="named">已命名</option>
              <option value="compiled">编译通过时的版本</option>
              <option value="voice">语音操作</option><option value="ai">AI 改稿</option>
              <option value="restore">回滚记录</option><option value="manual">其他修改</option>
            </select>
            <small id="ocVersionCount" role="status"></small>
          </div>
          <div id="ocVersions" aria-label="文件历史"></div>
        </div>
        <div class="oc-detail">
          <div class="oc-row oc-version-tools">
            <label>所选版本 → <select id="ocCompare" aria-label="对比目标"></select></label>
            <button id="ocPreviewToggle" type="button">查看全文</button>
          </div>
          <div class="oc-row oc-version-info">
            <small id="ocVersionSummary" role="status"></small>
            <div class="oc-row" id="ocVersionActions"></div>
          </div>
          <div class="oc-row" id="ocRename" hidden>
            <input id="ocVersionTitle" maxlength="80" aria-label="修改版本名称" placeholder="输入名称，保留此版本">
          </div>
          <div id="ocDiff" tabindex="0" aria-label="版本差异"></div>
          <textarea id="ocSourcePreview" readonly wrap="off" spellcheck="false" aria-label="所选版本全文" hidden></textarea>
          <div class="oc-row oc-restore-row"><small id="ocRestoreTarget"></small></div>
        </div>
      </div>
      <small>已命名的版本会保留，较早的自动记录会随空间用量轮换。</small>`
    const get = id => root.querySelector('#' + id)
    const name = get('ocName'), title = get('ocVersionTitle'), rename = get('ocRename')
    const search = get('ocVersionSearch'), filter = get('ocVersionFilter'), list = get('ocVersions')
    const compare = get('ocCompare'), preview = get('ocSourcePreview'), output = get('ocDiff')
    const toggle = get('ocPreviewToggle'), summary = get('ocVersionSummary'), target = get('ocRestoreTarget')
    let rows = [], selected, turn = 0, ready, whole = false, undoButton
    const cache = new Map()
    async function read(key) {
      if (!key) return baseline
      if (cache.has(key)) return cache.get(key)
      const text = await api('version',{key})
      if (text.length <= 262144) {
        if (cache.size >= 3) cache.delete(cache.keys().next().value)
        cache.set(key,text)
      }
      return text
    }
    function enter(input, action) {
      input.onkeydown = e => {
        if (e.key === 'Enter' && !e.isComposing) {
          e.preventDefault()
          action.click()
        }
      }
    }
    const save = button('保存版本',async () => {
      check()
      if (!name.value.trim()) throw Error('请填写一个版本名称。')
      await api('checkpoint',{old:baseline,title:name.value.trim()})
      if (!active()) return
      name.value = search.value = compare.value = ''
      filter.value = 'all'
      await loadRows(null,true)
    },'primary')
    name.after(save)
    enter(name,save)

    const revert = button('回滚到此版本',async () => {
      check()
      if (ready !== selected || !ready) throw Error('请等版本载入后再回滚。')
      await restore(selected)
    },'primary')
    revert.id = 'ocRestore'
    target.after(revert)
    const pin = button('命名保留',() => {
      rename.hidden = false
      title.value = selected.named ? selected.title : ''
      title.focus()
      title.select()
    })
    pin.id = 'ocPinVersion'
    const unpin = button('取消保留',async () => {
      check()
      const item = selected
      await api('unpinVersion',{old:baseline,key:item.key})
      if (!active()) return
      await loadRows(item.key)
      if (active()) message('已取消保留。内容仍在历史中，今后可能随空间用量轮换。')
    })
    unpin.id = 'ocUnpinVersion'
    unpin.title = '保留名称，允许此版本随空间用量轮换'
    get('ocVersionActions').append(pin,unpin)
    const update = button('保存名称',async () => {
      check()
      const item = selected
      if (!title.value.trim()) throw Error('请填写一个版本名称。')
      await api('nameVersion',{old:baseline,key:item.key,title:title.value.trim()})
      if (!active()) return
      search.value = ''
      await loadRows(item.key)
    },'primary')
    rename.append(update,button('取消',() => { rename.hidden = true }))
    enter(title,update)

    // Every change of selection or comparison invalidates the prior preview,
    // including requests that finish after a tab switch or a failed read.
    async function show() {
      const id = ++turn, item = selected
      ready = null
      revert.disabled = toggle.disabled = true
      compare.disabled = whole || !item
      get('ocVersionActions').hidden = !item
      preview.hidden = !whole || !item
      output.hidden = !preview.hidden
      preview.value = target.textContent = summary.textContent = ''
      output.textContent = !rows.length ? '首次修改后会保留原稿。也可以现在保存命名版本。' :
        !item ? '没有匹配的版本，请调整筛选条件。' : '正在读取…'
      if (!item) return
      pin.textContent = item.named ? '重命名' : '命名保留'
      unpin.hidden = !item.named
      try {
        const [from,to] = await Promise.all([read(item.key),whole ? null : read(compare.value)])
        if (id !== turn || !active()) return
        check()
        if (whole) {
          preview.value = from
          preview.scrollTop = preview.scrollLeft = 0
          summary.textContent = '所选版本全文 · 只读'
        } else {
          const lines = diff(from,to)
          output.replaceChildren(...lines.map(r => element('div',r.kind+' '+r.number+'   '+r.text,
            r.kind === '+' ? 'oc-insert' : r.kind === '-' ? 'oc-delete' : '')))
          if (!lines.length) output.textContent = '内容一致'
          output.scrollTop = 0
          const count = kind => lines.filter(r => r.kind === kind).length
          summary.textContent = !lines.length ? '内容一致' : count('…') ? '差异摘要 · 可查看全文' :
            '新增 '+count('+')+' 行 · 删除 '+count('-')+' 行'
        }
        toggle.disabled = false
        target.textContent = from === baseline ? '所选版本与当前文件相同' : '回滚目标 · '+item.title+' · '+when(item.at)
        ready = item
        revert.disabled = from === baseline
      } catch (error) {
        if (id !== turn || !active()) return
        preview.hidden = true
        output.hidden = false
        output.textContent = error.message
      }
    }
    compare.onchange = show
    toggle.onclick = () => {
      whole = !whole
      toggle.textContent = whole ? '查看差异' : '查看全文'
      show()
    }
    function choose(item) {
      selected = item
      rename.hidden = true
      for (const entry of list.children) {
        if (entry.dataset.key === item?.key) entry.setAttribute('aria-current','true')
        else entry.removeAttribute('aria-current')
      }
      return show()
    }
    function render(key, exact = false) {
      const query = search.value.trim().toLowerCase(), kind = filter.value
      const matches = rows.filter(item =>
        (kind === 'all' || (kind === 'named' ? item.named : kind === 'compiled' ? item.compiled : type(item) === kind)) &&
        (!query || [item.title,item.author,types[item.origin]].join(' ').toLowerCase().includes(query)))
      get('ocVersionCount').textContent = matches.length+' 条'
      list.replaceChildren()
      for (const item of matches) {
        const entry = element('button','')
        entry.type = 'button'
        entry.dataset.key = item.key
        const heading = element('span','','oc-version-heading')
        heading.append(element('b',item.title))
        if (item.named) heading.append(element('span','已命名','oc-version-badge'))
        if (item.current) heading.append(element('span','当前','oc-version-badge oc-current'))
        if (item.compiled) heading.append(element('span','曾编译通过','oc-version-badge oc-current'))
        const detail = element('small',item.author)
        if (type(item) !== 'manual' && item.title !== types[item.origin])
          detail.prepend(element('span',types[item.origin],'oc-version-source'))
        entry.append(heading,element('small',when(item.at)),detail)
        entry.onclick = () => choose(item)
        list.append(entry)
      }
      if (!matches.length) list.textContent = rows.length ? '没有匹配结果' : '暂无历史版本'
      const item = matches.find(row => row.key === key) || (!exact && (matches.find(row => !row.current) || matches[0]))
      const result = choose(item)
      if (exact && !item) output.textContent = '此版本已失效，请重新选择。'
      const entry = list.querySelector('[aria-current]')
      if (entry && entry.offsetTop + entry.offsetHeight > list.clientHeight)
        list.scrollTop = entry.offsetTop-list.clientHeight+entry.offsetHeight
      return result
    }
    async function loadRows(key, newest = false) {
      const next = await api('history')
      if (!active()) return
      check()
      rows = next
      const undoable = rows.find(row => row.canUndo)
      undoButton?.remove()
      if (undoable && undo) {
        undoButton = button('撤销上次回滚',async () => {
          check()
          await undo(undoable)
        })
        undoButton.id = 'ocUndoRestore'
        save.after(undoButton)
      }
      const other = compare.value
      compare.replaceChildren(new Option('当前文件',''))
      for (const item of rows) compare.add(new Option(item.title+' · '+when(item.at),item.key))
      if (rows.some(item => item.key === other)) compare.value = other
      await render(newest ? rows[0]?.key : key,!!key && key === selectedKey)
    }
    search.oninput = filter.onchange = () => render(selected?.key)
    await loadRows(selectedKey)
  }
  window.FileVersions = {mount}
})()
