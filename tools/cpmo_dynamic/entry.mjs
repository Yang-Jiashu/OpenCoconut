// CPM-o Desktop starts a fresh process for each call. Only the editor can
// issue the local grant. Neither the host nor the token is a model argument.
import { lstatSync, readFileSync, statSync } from 'node:fs'
import { request } from 'node:http'
import { homedir } from 'node:os'
import { join } from 'node:path'

const offline = '请在 OpenCoconut 选中文字或公式，打开语音改稿，选择 CPM-o Desktop 并点击「允许桌面调用」。'
const invalid = '操作或参数无效。'
const malformed = '编辑器响应异常，请检查面板状态。'

function grant() {
  // Match backend/paths.py, including pre-rename installations.
  const base = join(homedir(), process.platform === 'darwin' ? 'Library/Application Support'
    : process.platform === 'win32' ? 'AppData/Local' : '.local/state')
  const current = join(base, 'OpenCoconut')
  const dir = statSync(current, {throwIfNoEntry:false})?.isDirectory() ? current : join(base, 'OpenOverleaf')
  const file = join(dir, 'desktop-bridge.json')
  const stat = lstatSync(file)
  if (!stat.isFile() || stat.size > 4096 || (process.getuid && stat.uid !== process.getuid())) return
  const {port, token} = JSON.parse(readFileSync(file, 'utf8'))
  if (Number.isInteger(port) && port > 0 && port <= 65535 && typeof token === 'string' && /^[\w-]+$/.test(token))
    return {port, token}
}

function operation(input) {
  if (!input || typeof input !== 'object' || Array.isArray(input)) return
  const {action:name, ...args} = input
  const count = Object.keys(args).length
  if (count === 0 && ['read_selection', 'compile', 'get_status'].includes(name)) return {name, args}
  if (count !== 1) return
  if (name === 'propose_edit' && typeof args.replacement === 'string' && args.replacement.trim() &&
      args.replacement.length <= 12000 && !args.replacement.includes('\0')) return {name, args}
  if ((name === 'show_page' || name === 'compile_and_show') &&
      Number.isSafeInteger(args.page) && args.page > 0) return {name, args}
  if (name === 'zoom_pdf' && ['in', 'out', 'reset'].includes(args.zoom)) return {name, args:{action:args.zoom}}
}

function post({port, token}, tool) {
  const body = Buffer.from(JSON.stringify(tool))
  const signal = AbortSignal.timeout(23000)
  return new Promise(resolve => {
    const req = request({
      hostname:'127.0.0.1', port, path:'/desktop-tool', method:'POST', agent:false, signal,
      headers:{'Content-Type':'application/json', 'Content-Length':body.length, 'X-OpenCoconut-Bridge':token}
    }, res => {
      if (res.statusCode !== 200) {
        res.destroy()
        return resolve(offline)
      }
      const chunks = []
      let size = 0
      res.on('data', chunk => {
        size += chunk.length
        if (size > 131072) {
          resolve(malformed)
          res.destroy()
        } else chunks.push(chunk)
      })
      res.on('error', () => resolve(offline))
      res.on('end', () => {
        try {
          const {value, error} = JSON.parse(Buffer.concat(chunks).toString('utf8'))
          if (typeof error === 'string') return resolve(error)
          if (value && typeof value === 'object' && !Array.isArray(value)) return resolve(JSON.stringify(value))
        } catch { /* Never forward malformed responses or connection details. */ }
        resolve(malformed)
      })
    })
    req.on('error', () => resolve(signal.aborted ? '等待超时。操作可能仍在进行，请先检查编辑器状态。' : offline))
    req.end(body)
  })
}

async function main() {
  let tool
  try {
    let raw = ''
    process.stdin.setEncoding('utf8')
    for await (const chunk of process.stdin) {
      raw += chunk
      if (raw.length > 131072) return invalid
    }
    tool = operation(JSON.parse(raw))
  } catch { return invalid }
  if (!tool) return invalid
  try {
    const session = grant()
    return session ? await post(session, tool) : offline
  } catch { return offline }
}

process.stdout.write(await main())
