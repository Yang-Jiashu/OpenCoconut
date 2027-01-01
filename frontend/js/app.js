'use strict'
window.workspaceTools = Object.create(null)
const $ = id => document.getElementById(id)
const appleKeys = /Mac|iPhone|iPad/i.test(navigator.userAgentData?.platform || navigator.platform)
const modifier = appleKeys ? '⌘' : 'Ctrl'
for (const el of document.querySelectorAll('[data-shortcut]')) {
  const key = el.dataset.shortcut
  const hint = modifier + ' ' + key.replace('Shift+', appleKeys ? '⇧ ' : 'Shift ')
  el.title += '（' + hint + '）'
  const badge = el.querySelector('kbd')
  if (badge) badge.textContent = hint.replace('Enter', '↵')
  if (el.tagName === 'BUTTON') el.setAttribute('aria-keyshortcuts', (appleKeys ? 'Meta+' : 'Control+') + key)
}
$('compile').title += '，按住 Shift 点击或按 ' + modifier + ' Shift Enter 可忽略缓存重新编译'
const cm = CodeMirror($('editor'), {
  mode: 'stex', lineNumbers: true, lineWrapping: true, tabSize: 2, dragDrop: false
})
pdfjsLib.GlobalWorkerOptions.workerSrc = 'worker.js'
const sessionToken = document.querySelector('[name=session]').content
let project, file, old, editLine, saveTimer, compileTimer, saving, zoom = 1
let dirty = false, busy = false, pending = false, revision = 0, compiled = -1
const client = globalThis.crypto?.randomUUID?.() || Math.random().toString(36).slice(2)
const SAVE_DELAY = 120, SAVE_LIMIT = 1200
// These actions deliver a finished edit. Keystrokes and inline completions
// still wait for a typing pause before starting TeX.
const origins = new Map([['voice-edit','voice'],['voice-undo','voiceUndo'],['voice-redo','voiceRedo'],['ai','ai']])
let saveOrigin = 'manual', compiledBase = false
const committedEdits = new Set(['undo', 'redo', ...origins.keys(), 'paste', 'citation', 'figure',
  'replace','replaceAll','format','comment'])
let autoDelay = 200, lastInput = -Infinity, unsavedSince = null, loadId = 0
let composing = false, afterComposition = false
const preview = new Preview($('pages'), error => status('预览失败', error.message))

if (window.InstantPreview) preview.instant = new window.InstantPreview(preview)

async function api(op, args = {}, upload = null, signal = undefined) {
  const headers = {'X-Session': sessionToken}
  if (op === 'build' && preview.etag) headers['X-Preview-ETag'] = preview.etag
  if (upload) {
    headers['X-Project'] = project?.id || ''
    headers['X-Upload'] = args.token || ''
    headers['X-Folder'] = encodeURIComponent(args.folder || '')
    headers['X-Filename'] = encodeURIComponent(args.path || upload.name)
  }
  const r = await fetch(upload ? '/' + op : '/', {
    method: 'POST', headers, signal,
    body: upload || JSON.stringify({op, id: project?.id, file, author:window.workspaceTools.author?.(), ...args})
  })
  if (!r.ok) throw Error('服务已断开，请重新启动')
  if (op === 'build' && r.status === 204) {
    const info = r.headers.get('X-Compile')
    if (info?.startsWith('{')) {
      const result = JSON.parse(info)
      args.sync = result.sync
      args.replay = result.replay
    }
    return null
  }
  const mime = r.headers.get('Content-Type')
  if ((op === 'build' || op === 'proof') && mime === 'application/pdf') {
    const blob = await r.blob()
    blob.etag = r.headers.get('ETag')
    const info = r.headers.get('X-Compile')
    if (info?.startsWith('{')) blob.info = JSON.parse(info)
    return blob
  }
  if (mime === 'application/pdf' || mime === 'application/zip' || mime?.startsWith('image/')) return r.blob()
  const data = await r.json()
  if ('error' in data) throw Error(data.error)
  return data.value
}

function status(text, error = '', compileFailure = false) {
  $('status').title = ''
  $('status').className = ''
  $('status').textContent = text
  $('status').style.color = error ? '#ac422e' : '#08775e'
  $('errors').hidden = !error
  $('errors').textContent = error
  window.renderDiagnostics?.(error, compileFailure)
}

async function save() {
  clearTimeout(saveTimer)
  if (saving) return saving
  saving = (async () => {
    while (dirty) {
      unsavedSince = null
      const text = cm.getValue(old.includes('\r\n') ? '\r\n' : '\n'), version = revision
      await api('save', {old, text, origin:saveOrigin, compiledBase})
      compiledBase = false
      old = text
      dirty = version !== revision
      if (!dirty) $('saved').textContent = '已保存'
    }
  })()
  try { await saving } finally { saving = null }
}

function reportSaveError(error) {
  cancelAutoBuild()
  preview.instant?.clear()
  $('saved').textContent = '未保存'
  status('保存失败', error.message)
}

function cancelAutoBuild() {
  afterComposition = false
  clearTimeout(compileTimer)
  if (pending?.automatic) pending = false
}

function noteChange(typing = false) {
  afterComposition = false
  if (!typing) {
    preparation = null
    preview.instant?.clear()
  }
  revision++
  preview.clearProof()
  pending = false
  clearTimeout(compileTimer)
  if (busy?.rendering) preview.cancelPending()
}

function profileNotes(notes = []) {
  const strict = !!project?.strict
  $('profile').hidden = !strict && notes.length === 0
  $('profile').textContent = strict ? '原始排版' : '兼容排版'
  if (strict) return
  $('profileNotes').replaceChildren(...notes.map(note => {
    const li = document.createElement('li')
    li.textContent = note
    return li
  }))
}

$('profile').onclick = () => {
  $('toggleProfile').textContent = project.strict ? '恢复兼容排版并重编' : '使用原始模式重编'
  $('profileDialog').showModal()
}
$('toggleProfile').onclick = () => {
  $('profileDialog').close()
  project.strict = !project.strict
  noteChange()
  build({force:true})
}

// The server tracks one active file. Send one hint at a time and retain only
// the latest target across rapid file switches. Never await a hint in build().
let preparation, preparing
function sameTarget(hint, name = file) {
  return hint && hint.owner === project && hint.file === name && hint.sync === preview.sync
}

async function sendPreparation(hint) {
  preparing = hint
  hint.start = performance.now()
  try {
    hint.accepted = await api('prepareEdit', {file:hint.file, sync:hint.sync}) === true
  } catch { hint.accepted = false }
  preparing = null
  const next = preparation
  if (next && next !== hint) {
    if (sameTarget(next, next.file) && !project.strict && compiled === revision && !busy)
      sendPreparation(next)
    else preparation = null
  }
}

function prepareEdit(onActivity = false, name = file) {
  if (!project || !name || project.strict || compiled !== revision || !preview.sync ||
      preview.numPages < 12 || !/\.tex$/i.test(name) ||
      (onActivity && (busy || cm.getOption('readOnly')))) return
  // Accepted hints expire with the worker. A busy or unsupported backend
  // returns false, so keep the normal debounce and retry only on later activity.
  if (sameTarget(preparation, name) && (preparation.accepted === undefined ||
      performance.now()-preparation.start < (preparation.accepted ? 15000 : 1000))) return
  preparation = sameTarget(preparing, name) ? preparing : {owner:project, file:name, sync:preview.sync}
  if (!preparing) sendPreparation(preparation)
}

function warmEdit() {
  return sameTarget(preparation) && preparation.accepted && performance.now()-preparation.start < 15000
}

// A proof only serves the viewport, never downloads or build status.
function proofPage() {
  if (project?.strict || navigator.hardwareConcurrency === 1 || navigator.deviceMemory <= 2) return 0
  if (!preview.numPages) {
    if (!$('pages').clientWidth || !$('pages').clientHeight) return 0
    const sections = project.files?.filter(name => /\.tex$/i.test(name)).length || 0
    return sections >= 6 || old.length >= 48 * 1024 ? 1 : 0
  }
  if (preview.numPages < 12) return 0
  const page = preview.proofPage()
  return page <= Math.min(12, Math.floor(preview.numPages / 3)) ? page : 0
}

async function requestProof(job, current) {
  try {
    const page = proofPage()
    if (!page) return
    const opts = {client:client + '.proof', page, opening:!preview.numPages}
    const blob = await api('proof', opts, null, job.controller.signal)
    if (blob && current() && !job.rendering && !pending?.force && (!job.automatic || $('auto').checked)) {
      await preview.showProof(blob, page)
    }
  } catch {
    // No cached packages, a late response or a failed proof are all fine.
    // Only the full build can report a compile error.
  }
}

// Run at most one build and keep one trailing request. Typing invalidates that
// request, so work for an obsolete revision cannot pile up behind a long job.
function build({force = false, automatic = false, resume = false, refresh = false, targetPage} = {}) {
  if (!project || (automatic && !$('auto').checked)) return
  if (automatic && composing) {
    afterComposition = true
    return
  }
  afterComposition = false
  clearTimeout(compileTimer)
  if (force) {
    preview.instant?.clear()
    preview.clearProof()
  }
  if (busy) {
    if (busy.owner === project && busy.version === revision) {
      // Upgrade an unsent request in place. Once sent, only an explicit
      // cache bypass may require a second pass for this revision.
      if (!busy.sent || !force || busy.force) {
        busy.force ||= force
        busy.automatic &&= automatic
        if (targetPage) busy.targetPage = targetPage
        return busy.done
      }
    }
    pending = {force:force || !!pending?.force, automatic:automatic && (!pending || pending.automatic),
      targetPage:targetPage || pending?.targetPage}
    return busy.done
  }

  // All callers joining an existing job get its real completion, including
  // a queued rebuild. A joined voice action must never navigate the old PDF.
  const job = busy = {owner:project, version:revision, force, automatic, targetPage, controller:new AbortController()}
  job.done = runBuild(job, resume, refresh)
  return job.done
}

async function runBuild(job, resume, refresh) {
  const current = () => busy === job && project === job.owner && revision === job.version
  try {
    try { await save() } catch (e) {
      if (current()) reportSaveError(e)
      return
    }
    if (!current() || (job.automatic && !$('auto').checked)) return
    status(refresh ? '已显示上次预览 · 核对中…' : '编译中…')
    $('status').className = 'working'
    job.sent = true
    const start = performance.now()
    // A running clock is useful for multi-pass reports and first-time font downloads.
    const progress = () => {
      if (!current() || $('status').className !== 'working') return
      const elapsed = Math.floor((performance.now() - start) / 1000)
      const stage = job.rendering ? '载入 PDF' : refresh ? '核对上次预览' : '编译中'
      $('status').textContent = stage + ' · ' + elapsed + ' s'
      job.timer = setTimeout(progress, 1000)
    }
    job.timer = setTimeout(progress, 1000)
    const opts = {client, resume, strict:!!project.strict}
    if (job.force) opts.force = true
    else if (file === project.main && Number.isInteger(editLine)) opts.editLine = editLine
    if (!job.force && !refresh && compiled !== job.version) {
      // Give an accepted standby run a head start before doing a second
      // source scan and decoding large images for a temporary proof.
      if (warmEdit()) job.proofTimer = setTimeout(() => {
        if (current() && !pending?.force && (!job.automatic || $('auto').checked)) requestProof(job, current)
      }, 300)
      else requestProof(job, current)
    }
    if (job.force || compiled !== job.version) preparation = null
    const blob = await api('build', opts, null, job.controller.signal)
    clearTimeout(job.proofTimer)
    if (!current() || pending?.force) return
    const elapsed = Math.round(performance.now() - start)
    autoDelay = Math.min(400, Math.max(200, Math.round(elapsed / 4)))
    let pages = preview.numPages
    if (blob !== null) {
      job.rendering = true
      pages = await preview.show(blob, () => !blob.info?.refresh && job.targetPage?.())
      if (!pages || !current()) return
      profileNotes(blob.info?.notes)
      const download = $('download')
      if (download.href) URL.revokeObjectURL(download.href)
      download.href = URL.createObjectURL(blob)
      download.download = project.main.replace(/\.tex$/i, '.pdf')
      download.hidden = false
    } else {
      preview.instant?.clear()
      preview.clearProof()
    }
    preview.sync = blob?.info?.sync || opts.sync || null
    if (blob?.info?.refresh) {
      pending = pending?.force ? pending : {refresh:true, targetPage:job.targetPage}
      return
    }
    compiled = job.version
    const reused = blob === null || blob.info?.reused
    const changedPage = blob?.info?.incremental
    if (file !== project.main || reused || changedPage) prepareEdit()
    const replay = blob?.info?.replay || opts.replay
    const label = changedPage ? '增量编译成功' : replay === 'trial' ? '已复用试编译 PDF' :
      replay === 'checkpoint' ? '已恢复本机排版' : replay === 'revision' ? '已恢复版本 PDF' : reused ? '已复用 PDF' : '编译成功'
    status(label + ' · ' + pages + ' 页 · ' + elapsed + ' ms')
    $('status').title = (changedPage ? '已从第 ' + changedPage + ' 页起用 TeX 重排受影响的页面，并保留其余页面。'
      : replay === 'trial' ? '已核对保存内容和项目依赖，沿用刚才试编译的完整 PDF 和源码定位。'
      : replay === 'checkpoint' ? '项目文件和排版环境与本机保存的版本一致，已恢复完整 PDF 和源码定位。按住 Shift 点击编译可重新排版。'
      : replay ? '编译依赖与已编译版本一致，直接复用该版本的完整 PDF 和源码定位。'
      : blob === null ? 'PDF 未变化，已复用预览。' : '') +
      '从发送编译请求到收到完整响应，含本机传输时间，不含输入等待、保存和预览渲染。'
  } catch (e) {
    if (current()) {
      preview.instant?.clear()
      preview.clearProof()
      if (project.strict) profileNotes()
      status(preview.numPages || compiled >= 0 ? '失败 · 保留上次 PDF' : '编译失败', e.message, !job.rendering)
    }
  } finally {
    clearTimeout(job.timer)
    clearTimeout(job.proofTimer)
    if (busy === job) {
      const next = pending
      busy = pending = false
      if (next && project === job.owner) await build(next)
      else if (project === job.owner && revision === job.version) window.onVoiceBuild?.()
    }
  }
}

async function load(next, name, voiceGuard) {
  // Only guarded navigation within the same project may keep a live microphone.
  const locating = typeof voiceGuard === 'function' && next === project
  if (locating && !voiceGuard()) return
  const origin = project, ticket = ++loadId
  if (!locating) window.closeVoice?.()
  cm.setOption('readOnly', true)
  $('files').disabled = $('openFile').disabled = true
  try {
    await save()
    const savedRevision = revision
    const reading = api('read', {id: next.id, file: name})
    // Overlap the disposable standby launch with reading and opening this
    // file. Never hint a different project with the current PDF token.
    if (ticket === loadId && project === next && !busy) prepareEdit(false, name)
    const content = await reading
    if (ticket !== loadId || origin !== project || (locating && !voiceGuard())) return
    // Read-only blocks keystrokes, but a pending callback can still change
    // CodeMirror. Keep the current buffer and its history together.
    if (dirty || revision !== savedRevision)
      throw Error('读取期间内容有变化，已保留当前编辑，请重新打开。')
    const switched = project !== next
    if (switched) {
      noteChange()
      if (busy) busy.controller.abort()
      busy = false
      autoDelay = 200
      lastInput = -Infinity
      compiled = -1
      preview.clear()
      if ($('download').href) URL.revokeObjectURL($('download').href)
      $('download').removeAttribute('href')
      $('download').hidden = true
      $('files').replaceChildren(...next.files.map(f => new Option(f, f)))
      $('project').textContent = next.title + ' / ' + next.main
    }
    if (!switched && file && next.files.includes(file)) {
      next.positions ||= new Map()
      next.positions.delete(file)
      next.positions.set(file, {cursor:cm.getCursor(), scroll:cm.getScrollInfo().top})
      if (name !== file) window.editorFiles?.remember(next,file,old)
    }
    if (name !== file) lastInput = -Infinity
    project = next
    preview.instant?.clear()
    file = name
    old = content
    $('files').value = file
    editLine = undefined
    cm.setValue(old)
    cm.clearHistory()
    window.editorFiles?.restore(next,name,content)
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
      window.showWorkspace(next)
      profileNotes()
      build({resume:true})
    } else {
      prepareEdit()
    }
    // The open response already contains the inventory used to populate
    // the file selector. Consume it once. Later refreshes read the disk.
    const listing = next.listing
    delete next.listing
    window.refreshTree?.(listing)
  } finally {
    if (ticket === loadId) {
      cm.setOption('readOnly', false)
      $('files').disabled = $('openFile').disabled = false
    }
  }
}

// Replacing selected text is one edit even when CodeMirror reports it
// as ordinary input. Leave deletions, insertions and repeated keystrokes on
// the typing debounce. Composition commits have a separate timer below.
function selectionReplacement(change) {
  return (!change.origin || change.origin === '+input') &&
    change.removed?.some(line => line.length) && change.text?.some(line => line.length)
}

function scheduleEdit(wait, quick) {
  if (composing) {
    afterComposition = true
    return
  }
  const launch = () => build({automatic:true})
  // An edit can arrive before prepareEdit returns. Check at the early
  // deadline and retain the original pause on refusal, expiry or timeout.
  if (quick < wait && sameTarget(preparation) && preparation.accepted !== false) {
    compileTimer = setTimeout(() => {
      if (warmEdit()) launch()
      else compileTimer = setTimeout(launch, wait - quick)
    }, quick)
  } else compileTimer = setTimeout(launch, wait)
}

// A long pause while choosing an IME candidate is not a completed edit.
cm.getInputField().addEventListener('compositionstart', () => { composing = true })
cm.getInputField().addEventListener('compositionend', () => {
  composing = false
  if (!afterComposition) return
  afterComposition = false
  scheduleEdit(200, 120)
})
cm.on('focus', () => prepareEdit(true))
cm.on('mousedown', () => prepareEdit(true))
cm.on('change', (_, change) => {
  if (change.origin === 'setValue') return
  if (!dirty && !busy && $('auto').checked) prepareEdit(true)
  // One marker per saved base, even for a burst of typing. A proof page
  // never updates compiled. This adds no writes to the TeX render path.
  if (!dirty) compiledBase = compiled === revision && !busy && $('errors').hidden
  saveOrigin = origins.get(change.origin) || 'manual'
  noteChange(true)
  editLine = change.from?.line
  dirty = true
  $('saved').textContent = '等待保存'
  clearTimeout(saveTimer)
  const now = performance.now()
  unsavedSince ??= now
  const delay = Math.min(SAVE_DELAY, Math.max(0, SAVE_LIMIT - (now - unsavedSince)))
  saveTimer = setTimeout(() => save().catch(reportSaveError), delay)
  if ($('auto').checked) {
    status('等待编译…')
    if (preview.instant && !project?.strict && /\.tex$/i.test(file)) {
      try { preview.instant.change(cm,change) } catch { preview.instant.clear() }
    }
    // A longer pause during sustained local typesetting avoids repeatedly
    // starting two obsolete TeX processes between adjacent keystrokes.
    const typing = now - lastInput < 400
    const burst = typing && (warmEdit() || (preview.instant && !$('instant').hidden))
    lastInput = now
    // Coalesce adjacent changes in one operation (e.g. figure + graphicx).
    const committed = committedEdits.has(change.origin) || (!typing && selectionReplacement(change))
    const wait = committed ? 16 : burst ? 420 : preview.numPages >= 12 ? 200 : autoDelay
    scheduleEdit(wait, typing ? 320 : 120)
  } else status('已修改 · 待编译')
})
cm.on('cursorActivity', () => {
  const p = cm.getCursor()
  $('position').textContent = '行 ' + (p.line + 1) + '　列 ' + (p.ch + 1)
})
window.onbeforeunload = e => { if (dirty) { e.preventDefault(); e.returnValue = '' } }
window.addEventListener('keydown', e => {
  if (!project || e.isComposing || document.querySelector('dialog[open]')) return
  if ((e.metaKey || e.ctrlKey) && ['Enter','s'].includes(e.key)) {
    e.preventDefault()
    if (!e.repeat) build({force:e.key === 'Enter' && e.shiftKey})
  }
})
$('files').onchange = () => load(project, $('files').value).catch(e => {
  $('files').value = file
  status('打开失败', e.message)
})
$('compile').onclick = e => build({force:e?.shiftKey})
$('auto').onchange = () => {
  if ($('auto').checked && compiled !== revision) build({automatic:true})
  else if (!$('auto').checked) {
    cancelAutoBuild()
    preview.instant?.clear()
    preview.clearProof()
    if (compiled !== revision && $('errors').hidden && !(busy?.sent && busy.version === revision))
      status('已修改 · 待编译')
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
  window.editorFiles?.prune(current)
  $('files').replaceChildren(...project.files.map(f => new Option(f, f)))
  $('files').value = file
  await window.refreshTree?.(listing)
  if (changed && current === project) {
    noteChange()
    if ($('auto').checked) build({automatic:true})
    else status('项目有变化 · 待编译')
  }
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
