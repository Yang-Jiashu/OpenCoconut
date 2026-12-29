'use strict'
const path = require('node:path')
function inside(root, file) {
  const rel = path.relative(root,file)
  return rel && !path.isAbsolute(rel) && rel !== '..' && !rel.startsWith('..' + path.sep)
}
function mainFile(file, source, root) {
  const marker = /^\s*%\s*!\s*tex\s+root\s*=\s*(.+?)\s*$/im.exec(source.split(/\r?\n/,20).join('\n'))
  const main = marker ? path.resolve(path.dirname(file), marker[1]) : file
  if (!inside(root,main) || !/\.tex$/i.test(main)) throw Error('Main .tex file must be inside the workspace.')
  return main
}
function errors(main, message) {
  const root = path.dirname(main)
  const out = []
  for (const row of message.replace(/\x1b\[[0-9;]*m/g,'').split(/\r?\n/)) {
    const m = /^error:\s*([^:]{1,2048}):(\d{1,8}):\s*(.+)$/i.exec(row)
    if (!m || !+m[2]) continue
    const file = path.resolve(root,m[1])
    if (inside(root,file)) out.push({file:path.extname(file) ? file : file+'.tex', line:+m[2]-1, message:m[3]})
  }
  return out
}
function newer(tag, current) {
  if (!/^v(0|[1-9]\d{0,6})(\.(0|[1-9]\d{0,6})){2}$/.test(tag)) return false
  const next = tag.slice(1).split('.').map(Number), prev = current.split('.').map(Number)
  for (let i=0;i<3;i++) if (next[i] !== prev[i]) return next[i]>prev[i]
  return false
}
module.exports = {inside, mainFile, errors, newer}
