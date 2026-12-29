'use strict'
const vscode = require('vscode')
const path = require('node:path')
const fs = require('node:fs/promises')
const {spawn} = require('node:child_process')
const {createInterface} = require('node:readline')
const {randomBytes} = require('node:crypto')
const {inside, mainFile, errors} = require('./common')
const settings = () => vscode.workspace.getConfiguration('opencoconut')

function worker(ctx, output) {
  const custom = settings().get('python')
  if (custom && !path.isAbsolute(custom)) throw Error('Set an absolute Python path in OpenCoconut settings.')
  const windows = process.platform==='win32'
  const command = custom || (windows ? 'py' : 'python3')
  const args = [...(!custom && windows ? ['-3'] : []),'-I','-B','-X','utf8','-u',ctx.asAbsolutePath('worker.py'),ctx.globalStorageUri.fsPath]
  const child = spawn(command,args,{cwd:ctx.extensionPath,windowsHide:true})
  const lines = createInterface({input:child.stdout})
  let resolve, reject, stopped = false
  function fail() {
    stopped = true
    reject?.(Error('Compiler stopped. Check Python 3.9+ and the OpenCoconut output log.'))
  }
  child.once('error',fail)
  child.once('exit',fail)
  child.stdin.on('error',fail)
  child.stderr.on('data',data=>output.append(data.toString()))
  lines.on('line',line=>{
    try { resolve?.(JSON.parse(line)) } catch { reject?.(Error('Invalid compiler reply.')) }
    resolve = reject = null
  })
  return {
    get stopped() { return stopped },
    request(input) {
      return new Promise((ok,bad)=>{
        resolve = ok
        reject = bad
        if (stopped) return fail()
        child.stdin.write(JSON.stringify(input)+'\n')
      })
    },
    close() { child.stdin.end() }
  }
}

function viewer(ctx, onClose) {
  const vendor = vscode.Uri.joinPath(ctx.globalStorageUri,'vendor')
  const panel = vscode.window.createWebviewPanel('opencoconut.pdf','OpenCoconut PDF',
    {viewColumn:vscode.ViewColumn.Beside,preserveFocus:true},
    {enableScripts:true,retainContextWhenHidden:true,localResourceRoots:[vendor,ctx.extensionUri]})
  const w = panel.webview, nonce = randomBytes(18).toString('hex')
  const uri = (root,name) => w.asWebviewUri(vscode.Uri.joinPath(root,name)).toString()
  let started = false, current
  w.onDidReceiveMessage(msg=>{
    if (msg?.ready) { started=true; if (current) w.postMessage(current) }
    if (Number.isInteger(msg?.rendered) && Number.isInteger(msg.pages))
      panel.title = panel.title.split(' · ')[0]+' · '+msg.rendered+'/'+msg.pages
    if (typeof msg?.error === 'string') vscode.window.showErrorMessage('OpenCoconut PDF: '+msg.error.slice(0,200))
  })
  panel.onDidDispose(onClose)
  w.html = [
    '<!doctype html><html><head><meta charset="utf-8">',
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'nonce-'+nonce+'\'; ',
    'worker-src blob:; connect-src '+w.cspSource+'; style-src \'unsafe-inline\'; font-src blob: data:;">',
    '<style>body{padding:0}nav{height:40px;display:flex;align-items:center;justify-content:center;gap:8px}',
    'button{background:var(--vscode-button-secondaryBackground);color:var(--vscode-button-secondaryForeground);border:0;padding:4px 10px;cursor:pointer}',
    'main{overflow:auto;height:calc(100vh - 40px);background:#8883}canvas{display:block;margin:10px auto;box-shadow:0 2px 6px #0003}</style>',
    '</head><body data-worker="'+uri(vendor,'worker.js')+'"><nav>',
    '<button data-page="-1" aria-label="Previous page">‹</button><output>Loading…</output><button data-page="1" aria-label="Next page">›</button>',
    '<button data-zoom="-.25" aria-label="Zoom out">−</button><button data-zoom=".25" aria-label="Zoom in">+</button></nav><main></main>',
    '<script nonce="'+nonce+'" src="'+uri(vendor,'pdf.min.js')+'"></script>',
    '<script nonce="'+nonce+'" src="'+uri(ctx.extensionUri,'preview.js')+'"></script></body></html>'
  ].join('')
  return {
    panel,
    show(bytes,reset) {
      current = {type:'pdf',bytes:new Uint8Array(bytes),reset}
      if (started) w.postMessage(current)
    }
  }
}

function activate(ctx) {
  const {workspace, window, commands, Uri} = vscode
  const diagnostics = vscode.languages.createDiagnosticCollection('OpenCoconut')
  const output = window.createOutputChannel('OpenCoconut')
  let service, view, last, timer, pending, running = false, serial = 0, saving = false, active
  const register = (name,fn) => ctx.subscriptions.push(commands.registerCommand('opencoconut.'+name,fn))
  function clear() {
    serial++
    clearTimeout(timer)
    view = last = active = pending = undefined
    diagnostics.clear()
    service?.close()
    service = undefined
  }
  ctx.subscriptions.push(diagnostics,output,{dispose:()=> {view?.panel.dispose();clear()}})
  async function compile(request) {
    pending = {...request,id:++serial}
    if (running) return
    running = true
    try {
      while (pending) {
        const task = pending
        pending = null
        const title = 'OpenCoconut · '+path.basename(task.main)
        try {
          if (!service || service.stopped) service = worker(ctx,output)
          const res = await window.withProgress({location:vscode.ProgressLocation.Window,title},
            ()=>service.request(task))
          if (task.id !== serial) continue
          diagnostics.clear()
          if (res.error) {
            output.appendLine(res.error)
            const locations = errors(task.main,res.error)
            for (const {file,line,message} of locations) {
              const uri = Uri.file(file)
              const diag = new vscode.Diagnostic(new vscode.Range(line,0,line,10000),message,vscode.DiagnosticSeverity.Error)
              diagnostics.set(uri,[...(diagnostics.get(uri)||[]),diag])
            }
            throw Error(locations[0]?.message || res.error.slice(-300))
          }
          const bytes = await fs.readFile(res.pdf)
          if (task.id !== serial) continue
          const reset = last?.main !== task.main
          last = {main:task.main,bytes}
          if (!view) view = viewer(ctx,clear)
          view.panel.title = path.basename(task.main)+' · PDF'
          view.show(bytes,reset)
          if (task.manual) view.panel.reveal(undefined,true)
          return res.cached ? 'cached' : 'compiled'
        } catch (e) {
          if (task.id !== serial) continue
          if (view) view.panel.title = 'Last successful PDF · Build failed'
          output.appendLine(e.message)
          if (task.manual) window.showErrorMessage('OpenCoconut: '+e.message,'Show log').then(a=>{if(a)output.show()})
          else window.setStatusBarMessage('OpenCoconut: '+e.message,6000)
        }
      }
    } finally { running = false }
  }
  async function preview(force) {
    try {
      if (!workspace.isTrusted) throw Error('Trust this folder before compiling.')
      const editor = window.activeTextEditor
      const doc = editor?.document
      if (!doc || doc.uri.scheme!=='file' || !/\.tex$/i.test(doc.fileName)) throw Error('Open a saved .tex file first.')
      const root = workspace.getWorkspaceFolder(doc.uri)?.uri.fsPath || path.dirname(doc.fileName)
      const main = mainFile(doc.fileName,doc.getText(),root)
      clearTimeout(timer)
      saving = true
      try {
        if (doc.isDirty && !await doc.save()) throw Error('Could not save this file.')
      } finally { saving = false }
      active = {root,main}
      return await compile({...active,force,manual:true,line:main===doc.fileName ? editor.selection.active.line : undefined})
    } catch (e) { window.showErrorMessage('OpenCoconut: '+e.message) }
  }
  ctx.subscriptions.push(workspace.onDidSaveTextDocument(doc=>{
    if (saving || !active || !settings().get('buildOnSave') || doc.uri.scheme!=='file' ||
        !inside(path.dirname(active.main),doc.fileName) || !/\.(tex|bib|cls|sty|bst|bbl)$/i.test(doc.fileName)) return
    clearTimeout(timer)
    const line = window.activeTextEditor?.document===doc && doc.fileName===active.main ?
      window.activeTextEditor.selection.active.line : undefined
    timer = setTimeout(()=>compile({...active,line}),180)
  }))
  register('preview',()=>preview(false))
  register('rebuild',()=>preview(true))
  register('export',async ()=>{
    const snapshot = last
    if (!snapshot) return window.showInformationMessage('Compile a document first.')
    const file = await window.showSaveDialog({defaultUri:Uri.file(snapshot.main.replace(/\.tex$/i,'.pdf')),filters:{PDF:['pdf']}})
    if (file && /\.pdf$/i.test(file.path)) await workspace.fs.writeFile(file,snapshot.bytes)
  })
  // Only the standalone GitHub VSIX includes its own update command.
  if (ctx.extension.packageJSON.contributes.commands.some(c => c.command === 'opencoconut.update')) {
    const check = require('./update')
    register('update',()=>check(ctx,true))
    check(ctx,false)
  }
}
module.exports = {activate}
