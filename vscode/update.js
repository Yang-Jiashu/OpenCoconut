'use strict'
const vscode = require('vscode')
const fs = require('node:fs/promises')
const path = require('node:path')
const os = require('node:os')
const { createHash } = require('node:crypto')
const { newer } = require('./common')
const repo = 'Yang-Jiashu/OpenCoconut'
async function download(url, limit) {
  const response = await fetch(url, { signal:AbortSignal.timeout(30000) })
  if (!response.ok || !response.url.startsWith('https://')) throw Object.assign(Error('GitHub Releases HTTP ' + response.status), {status:response.status})
  let size = 0
  const chunks = []
  for await (const chunk of response.body) {
    if ((size += chunk.length) > limit) throw Error('Download too large.')
    chunks.push(chunk)
  }
  return Buffer.concat(chunks)
}
async function latest() {
  try {
    const data = await download('https://api.github.com/repos/'+repo+'/releases/latest',1048576)
    return JSON.parse(data.toString())
  } catch (e) {
    if (![403,429].includes(e.status)) throw e
    const base = 'https://github.com/'+repo+'/releases/'
    const sums = await download(base+'latest/download/SHA256SUMS',4096)
    const rows = [...sums.toString().matchAll(/^([a-f0-9]{64})  opencoconut-([0-9.]+)\.vsix\r?$/gm)]
    if (rows.length !== 1) throw Error('Invalid release checksums.')
    const [,hash,v] = rows[0], name = 'opencoconut-'+v+'.vsix'
    return {tag_name:'v'+v, assets:[{name,digest:'sha256:'+hash,browser_download_url:base+'download/v'+v+'/'+name}]}
  }
}
let checking = false
module.exports = async function check(ctx, manual) {
  const v = ctx.extension.packageJSON.version
  const elapsed = Date.now() - ctx.globalState.get('checked',0)
  if (checking || (!manual && (!vscode.workspace.getConfiguration('opencoconut').get('checkUpdates') ||
      (elapsed >= 0 && elapsed < 86400000)))) return
  checking = true
  let approved = false
  try {
    await ctx.globalState.update('checked',Date.now())
    const release = await latest()
    if (release.prerelease || release.draft || !newer(release.tag_name,v)) {
      if (manual) vscode.window.showInformationMessage('OpenCoconut '+v+' is up to date.')
      return
    }
    const tag = release.tag_name, name = 'opencoconut-'+tag.slice(1)+'.vsix'
    const url = 'https://github.com/'+repo+'/releases/download/'+tag+'/'+name
    const asset = release.assets.find(a=>a.name===name && a.browser_download_url===url)
    if (!asset || !/^sha256:[a-f0-9]{64}$/.test(asset.digest)) throw Error('No verified VSIX for '+tag)
    const choice = await vscode.window.showInformationMessage('OpenCoconut '+tag+' is available.', 'Install update','Release notes')
    if (choice==='Release notes') return vscode.env.openExternal(vscode.Uri.parse('https://github.com/'+repo+'/releases/'+tag))
    if (choice!=='Install update') return
    approved = true
    const bytes = await download(url, 16*1024*1024)
    if ('sha256:'+createHash('sha256').update(bytes).digest('hex')!==asset.digest) throw Error('VSIX checksum mismatch.')
    const temp = await fs.mkdtemp(path.join(os.tmpdir(),'opencoconut-'))
    try {
      const vsix = path.join(temp,name)
      await fs.writeFile(vsix,bytes,{flag:'wx'})
      await vscode.commands.executeCommand('workbench.extensions.installExtension',vscode.Uri.file(vsix))
    } finally { await fs.rm(temp,{recursive:true,force:true}) }
    vscode.window.showInformationMessage('OpenCoconut updated. Reload the window when ready.')
  } catch (e) {
    if (manual || approved) vscode.window.showErrorMessage('OpenCoconut update failed. '+e.message)
  } finally { checking = false }
}
