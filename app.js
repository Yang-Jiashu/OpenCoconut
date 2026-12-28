'use strict'
const $ = id => document.getElementById(id)
const cm = CodeMirror($('editor'), {
  mode: 'stex', lineNumbers: true, lineWrapping: true, tabSize: 2, dragDrop: false
})
pdfjsLib.GlobalWorkerOptions.workerSrc = 'worker.js'
const sessionToken = document.querySelector('[name=session]').content
let project, file, old, saveTimer, compileTimer, saving, zoom = 1
let dirty = false, busy = false, pending = false, revision = 0, compiled = -1
const preview = new Preview($('pages'), error => status('预览失败', error.message))

async function api(op, args = {}, upload = null) {
  const headers = {'X-Session': sessionToken}
  if (upload) {
    headers['X-Project'] = project?.id || ''
    headers['X-Folder'] = encodeURIComponent(args.folder || '')
    headers['X-Filename'] = encodeURIComponent(args.path || upload.name)
  }
  const r = await fetch(upload ? '/' + op : '/', {
    method: 'POST', headers,
    body: upload || JSON.stringify({op, id: project?.id, file, ...args})
  })
  if (!r.ok) throw Error('服务已断开，请重新启动')
  const mime = r.headers.get('Content-Type')
  if (mime === 'application/pdf' || mime === 'application/zip' || mime?.startsWith('image/')) return r.blob()
  const data = await r.json()
  if ('error' in data) throw Error(data.error)
  return data.value
}

function status(text, error = '') {
  $('status').textContent = text
  $('status').style.color = error ? '#ac422e' : '#08775e'
  $('errors').hidden = !error
  $('errors').textContent = error
}

async function save() {
  clearTimeout(saveTimer)
  if (saving) return saving
  saving = (async () => {
    while (dirty) {
      const text = cm.getValue(old.includes('\r\n') ? '\r\n' : '\n'), version = revision
      await api('save', {old, text})
      old = text
      dirty = version !== revision
      if (!dirty) $('saved').textContent = '已保存'
    }
  })()
  try { await saving } finally { saving = null }
}

function reportSaveError(error) {
  $('saved').textContent = '未保存'
  status('保存失败', error.message)
}

async function build() {
  clearTimeout(compileTimer)
  if (!project) return
  try { await save() } catch (e) { return reportSaveError(e) }
  if (busy) { pending = true; return }
  busy = true
  const version = revision, id = project.id, start = performance.now()
  status('编译中…')
  try {
    const blob = await api('build')
    if (id !== project.id || version !== revision) return
    const elapsed = ((performance.now() - start) / 1000).toFixed(1)
    const pages = await preview.show(blob)
    if (!pages || id !== project.id) return
    compiled = version
    const download = $('download')
    if (download.href) URL.revokeObjectURL(download.href)
    download.href = URL.createObjectURL(blob)
    download.download = project.main.replace(/\.tex$/i, '.pdf')
    download.hidden = false
    if (version === revision) status('编译成功 · ' + pages + ' 页 · ' + elapsed + ' s')
  } catch (e) {
    if (id === project.id && version === revision)
      status(compiled >= 0 ? '失败 · 保留上次 PDF' : '编译失败', e.message)
  } finally {
    busy = false
    if (pending) { pending = false; build() }
  }
}

async function load(next, name) {
  cm.setOption('readOnly', true)
  $('files').disabled = $('openFile').disabled = true
  try {
    await save()
    const content = await api('read', {id: next.id, file: name})
    const switched = project !== next
    if (switched) {
      clearTimeout(compileTimer)
      pending = false
      revision++
      compiled = -1
      preview.clear()
      if ($('download').href) URL.revokeObjectURL($('download').href)
      $('download').removeAttribute('href')
      $('download').hidden = true
      $('files').replaceChildren(...next.files.map(f => new Option(f, f)))
      $('project').textContent = next.title + ' / ' + next.main
    }
    if (!switched && file) {
      next.positions ||= new Map()
      next.positions.set(file, {cursor:cm.getCursor(), scroll:cm.getScrollInfo().top})
    }
    project = next
    file = name
    old = content
    $('files').value = file
    cm.setValue(old)
    cm.clearHistory()
    const pos = next.positions?.get(name)
    if (pos) {
      cm.setCursor(pos.cursor)
      cm.scrollTo(0, pos.scroll)
    }
    $('findBar').hidden = true
    cm.refresh()
    $('saved').textContent = '已打开'
    $('figures').disabled = !/\.tex$/i.test(file)
    if (switched) {
      api('remember').catch(console.warn)
      build()
    }
    window.refreshTree?.()
  } finally {
    cm.setOption('readOnly', false)
    $('files').disabled = $('openFile').disabled = false
  }
}

cm.on('change', (_, change) => {
  if (change.origin === 'setValue') return
  revision++
  dirty = true
  pending = false
  $('saved').textContent = '等待保存'
  clearTimeout(saveTimer)
  clearTimeout(compileTimer)
  saveTimer = setTimeout(() => save().catch(reportSaveError), 450)
  if ($('auto').checked) {
    status('等待编译…')
    compileTimer = setTimeout(build, 850)
  } else status('已修改 · 待编译')
})
cm.on('cursorActivity', () => {
  const p = cm.getCursor()
  $('position').textContent = '行 ' + (p.line + 1) + '　列 ' + (p.ch + 1)
})
window.onbeforeunload = e => { if (dirty) { e.preventDefault(); e.returnValue = '' } }
window.addEventListener('keydown', e => {
  if (document.querySelector('dialog[open]')) return
  if ((e.metaKey || e.ctrlKey) && ['Enter','s'].includes(e.key)) { e.preventDefault(); build() }
})
$('files').onchange = () => load(project, $('files').value).catch(e => {
  $('files').value = file
  status('打开失败', e.message)
})
$('openFile').onclick = async () => {
  try {
    const p = await api('open')
    if (p) await load(p, p.main)
  } catch (e) { status('打开失败', e.message) }
}
$('compile').onclick = build
$('auto').onchange = () => {
  if ($('auto').checked && compiled !== revision) build()
  else if (!$('auto').checked) {
    clearTimeout(compileTimer)
    pending = false
    if (!busy && compiled !== revision && $('errors').hidden) status('已修改 · 待编译')
  }
}
for (const [id, delta] of [['plus', .1], ['minus', -.1], ['zoom', 0]]) {
  $(id).onclick = () => {
    zoom = delta ? Math.max(.5, Math.min(2, zoom + delta)) : 1
    $('zoom').textContent = Math.round(zoom * 100) + '%'
    preview.setZoom(zoom)
  }
}
function uploadFile(blob, path) {
  if (blob.size > 256 * 1024 * 1024) throw Error('单个文件上限为 256 MiB')
  return api('file', {path}, blob)
}
async function refreshFiles(changed = false) {
  const current = project
  const listing = await api('tree')
  if (current !== project) return
  project.files = listing.editable
  $('files').replaceChildren(...project.files.map(f => new Option(f, f)))
  $('files').value = file
  await window.refreshTree?.(listing)
  if (changed) {
    revision++
    if ($('auto').checked) build()
    else status('项目有变化 · 待编译')
  }
}
async function importPackage(zip) {
  if (!zip) return
  $('importZip').disabled = true
  try {
    if (zip.size > 256 * 1024 * 1024) throw Error('ZIP 上限为 256 MiB')
    await save()
    status('正在导入 ZIP…')
    const next = await api('import', {}, zip)
    await load(next, next.main)
  } catch (e) { status('导入失败', e.message) }
  finally { $('importZip').disabled = false }
}
$('importZip').onclick = () => $('zipPicker').click()
$('zipPicker').onchange = e => {
  importPackage(e.target.files[0])
  e.target.value = ''
}
$('exportZip').onclick = async () => {
  $('exportZip').disabled = true
  try {
    await save()
    const link = document.createElement('a')
    link.download = project.title + '.zip'
    link.href = URL.createObjectURL(await api('export'))
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 30000)
  } catch (e) { status('导出失败', e.message) }
  finally { $('exportZip').disabled = false }
}
api('demo').then(p => load(p, p.main)).catch(e => status('启动失败', e.message))
