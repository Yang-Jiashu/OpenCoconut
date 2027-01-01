'use strict'
// Resolve versions against local metadata only. Never return a historic text
// or the list of version titles to the voice service.
;(() => {
  function resolve(rows, action, title) {
    if (action === 'compiled') {
      const item = rows.find(row => row.compiled)
      if (!item) throw Error('没有记录到编译通过时的文件版本。请在历史版本中手动核对。')
      if (item.current) throw Error('当前内容已经与最近记录的通过版本一致。请检查其他文件。')
      return {item,preview:item}
    }
    if (action === 'previous') {
      const item = rows.find(row => row.current === false)
      if (!item) throw Error('当前文件没有内容不同的上一版。')
      return {item, preview:item}
    }
    if (action === 'undo_restore') {
      const item = rows.find(row => row.canUndo)
      const preview = item && rows.slice(rows.indexOf(item)+1).find(row => row.origin === 'beforeRestore')
      if (!preview) throw Error('没有可撤销的文件回滚，请查看历史版本。')
      return {item,preview,undo:true}
    }
    const named = rows.filter(row => row.named && row.title === title)
    if (named.length !== 1)
      throw Error(named.length ? '存在同名版本，请在历史版本中按时间选择。' : '没有找到这个命名版本，请核对名称。')
    if (named[0].current) throw Error('当前文件与该版本一致。')
    return {item:named[0],preview:named[0]}
  }

  async function prepare(action, title, active) {
    const owner = project, path = file, id = loadId, version = revision
    const live = () => owner === project && path === file && id === loadId &&
      version === revision && !cm.getOption('readOnly') && !dirty && !saving
    const check = () => {
      if (!live() || !active()) throw Error('文件或指令已变化，请重新核对版本。')
    }
    await save()
    check()
    if (action === 'compiled' && !busy && compiled === revision && $('errors').hidden)
      throw Error('当前版本已编译通过，无需回退。')
    const baseline = old
    const rows = await api('history')
    check()
    if (action === 'save') {
      if (rows.some(row => row.named && row.title === title)) throw Error('已有同名版本，请换一个名称。')
      await api('checkpoint',{title,old:baseline,origin:'voice'})
      check()
      return {saved:true}
    }
    const {item,preview,undo} = resolve(rows,action,title)
    const value = await api('version',{key:preview.key})
    check()
    if (baseline === value) throw Error('所选版本与当前文件内容一致。')
    const diff = window.workspaceTools.versionDiff(baseline,value)
    const label = path + ' · ' + (undo ? '撤销上次回滚' : '恢复到「'+preview.title+'」') +
      ' · ' + new Date(preview.at).toLocaleString('zh-CN',{hour12:false})
    return {item,undo,live:() => live() && old === baseline,diff,label,
      matchesRestored:text => old === value && text === value.replace(/\r\n?/g,'\n')}
  }

  function render(result) {
    $('voiceReviewLabel').textContent = result.label
    $('voiceReplacementLabel').hidden = $('voiceReplacement').hidden = true
    $('voiceReplacement').value = ''
    $('voiceApply').textContent = '确认恢复文件'
    $('voiceApply').disabled = false
    const output = $('voiceDiff')
    output.replaceChildren()
    for (const {kind,number,text} of result.diff) {
      const row = document.createElement('div')
      row.className = kind === '+' ? 'added' : kind === '-' ? 'removed' : ''
      row.textContent = kind+' '+number+'   '+text
      output.append(row)
    }
    $('voiceProposal').hidden = false
    $('voiceProposal').scrollIntoView({block:'nearest'})
  }
  if (typeof module !== 'undefined') module.exports = {resolve}
  else window.VoiceVersions = {prepare,render}
})()
