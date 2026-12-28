'use strict'
const $ = id => document.getElementById(id)
window.workspaceTools = {guest:true}
const invite = location.hash.slice(1)
const cm = CodeMirror($('editor'), {mode:'stex', lineNumbers:true, lineWrapping:true, tabSize:2, readOnly:true})
const client = globalThis.crypto?.randomUUID?.() || Math.random().toString(36).slice(2)
let project, file, old = '', dirty = false, saving, revision = 0, loadId = 0, saveTimer
const helpText = '协作编辑 · 自动保存。选中文字后点击「批注与修订」可提出修改建议。'
function status(message, detail = '') {
  $('status').classList.toggle('problem', !!detail)
  $('status').textContent = [message,detail].filter(Boolean).join(' · ')
}
function noteChange() { revision++ }
function build() {} // Only the project owner runs TeX.
async function api(op, args = {}, upload = null, signal = undefined) {
  const res = await fetch('/', {method:'POST', headers:{'X-Invite':invite}, signal,
    body:JSON.stringify({op,file,author:window.workspaceTools.author?.(),...args})})
  if (!res.ok) throw Error('协作链接无效或已停止，请联系发起人。')
  const result = await res.json()
  if ('error' in result) throw Error(result.error)
  return result.value
}
async function load(next, name) {
  const ticket = ++loadId
  await save()
  const text = await api('read',{file:name})
  if (ticket !== loadId || dirty || saving) return
  file = name
  project = next
  old = text
  noteChange()
  cm.setValue(text)
  cm.clearHistory()
  cm.setOption('readOnly',false)
  $('saved').textContent = '已同步'
}
async function save() {
  clearTimeout(saveTimer)
  if (saving) return saving
  if (!dirty) return
  saving = (async () => {
    while (dirty) {
      const current = revision
      const text = cm.getValue(old.includes('\r\n') ? '\r\n' : '\n')
      await api('save',{old,text})
      old = text
      dirty = current !== revision
    }
    $('saved').textContent = '已保存'
    status(helpText)
  })()
  try { await saving } finally { saving = null }
}
function reportSaveError(error) {
  $('saved').textContent = '未保存'
  status('保存失败，请先复制未保存的内容', error.message)
}
cm.on('change', (_, change) => {
  if (change.origin === 'setValue') return
  noteChange()
  dirty = true
  $('saved').textContent = '等待保存'
  clearTimeout(saveTimer)
  saveTimer = setTimeout(() => save().catch(reportSaveError), 320)
})
cm.on('cursorActivity', () => {
  const pos = cm.getCursor()
  $('position').textContent = '行 ' + (pos.line+1) + '　列 ' + (pos.ch+1)
})
$('saveFile').onclick = () => save().catch(reportSaveError)
$('reviewFile').onclick = () => window.workspaceTools.review()
window.addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && e.key === 's') {
    e.preventDefault()
    save().catch(reportSaveError)
  }
})
window.onbeforeunload = e => { if (dirty) { e.preventDefault(); e.returnValue = '' } }
window.addEventListener('DOMContentLoaded', async () => {
  try {
    const {file:name} = await api('join')
    await load({id:client, files:[name], main:name, title:name},name)
    $('sharedName').textContent = name
    $('saveFile').disabled = $('reviewFile').disabled = false
    status(helpText)
    cm.refresh()
  } catch (e) { status('未连接', e.message) }
})
