'use strict'
// Non-expanding figure index. Keep TeX source order separate from the
// compiled numbering and page map. File and label names stay local.
;(() => {
  const locate = typeof module !== 'undefined' ? require('./voice-locate') : window.VoiceLocate
  const safe = path => typeof path === 'string' && path.length <= 512 &&
    !/[:\\\x00-\x1f%{}#$]/.test(path) && path.split('/').every(s => s && !s.startsWith('.'))
  const key = s => /^[\p{L}\p{N}_:./+-]{1,160}$/u.test(s) ? s : ''
  const reference = /^(?:[Aa]uto|name|[cCvV]|[Ff]ig)?ref$/
  const macro = /^(?:[egx]?def|(?:re)?new(?:command|environment)|providecommand|DeclareRobustCommand|(?:New|Renew|Provide|Declare)Document(?:Command|Environment))$/
  const skipArg = /^(?:part|chapter|(?:sub){0,2}section|(?:sub)?paragraph|(?:icml|aistats|paper)?title|author|subtitle|keywords|date|affiliation|institute|address|email|thanks|bibliography|url|path|lstinputlisting|includepdf|pagenumbering|setcounter|addtocounter)$/

  // Commands can have optional arguments with protected brackets. Fail
  // closed on an unbalanced group rather than consume another figure.
  function reader(text) {
    let i
    function skip() { while (i < text.length && /[\s\0]/.test(text[i])) i++ }
    function group(open) {
      skip()
      if (text[i] !== open) return null
      const start = ++i
      let braces = 0
      while (i < text.length) {
        const c = text[i++]
        if (c === '\\') i++
        else if (c === '{') braces++
        else if (c === '}' && braces) braces--
        else if (!braces && c === (open === '{' ? '}' : ']')) return text.slice(start,i-1)
      }
      throw Error()
    }
    return function args(start,cmd) {
      i = start
      skip()
      const star = text[i] === '*'
      if (star) i++
      if (macro.test(cmd)) {
        skip()
        if (text[i] === '\\') {
          i++
          while (/[A-Za-z@]/.test(text[i] || '')) i++
        } else if (group('{') == null) throw Error()
        if (cmd.endsWith('def')) while (i < text.length && text[i] !== '{') i++
        if (cmd.includes('Document') && group('{') == null) throw Error()
      }
      const option = group('[')
      if (option != null && (macro.test(cmd) || cmd.startsWith('cite'))) group('[')
      const value = group('{')
      if (cmd === 'setcounter' || cmd === 'addtocounter') group('{')
      if (value == null && macro.test(cmd)) throw Error()
      if (macro.test(cmd) && /environment$/i.test(cmd) && group('{') == null) throw Error()
      if (cmd === 'ifthenelse' && (value == null || group('{') == null || group('{') == null)) throw Error()
      return {value,option,star,end:i}
    }
  }

  // Clean metadata before clipping excerpts. Even a long asset path with
  // optional sizing commands must never be clipped into readable prose.
  function prose(text,labels,mentions) {
    const args = reader(text), token = /\\([a-zA-Z@]+|.)/g
    let m, start = 0, clean = '', disabled = 0
    while ((m = token.exec(text))) {
      const cmd = m[1]
      if (disabled) {
        if (cmd.startsWith('if')) disabled++
        if (cmd === 'fi' && !--disabled) start = token.lastIndex
        continue
      }
      if (cmd === 'iffalse') {
        clean += text.slice(start,m.index)
        disabled = 1
        continue
      }
      if (macro.test(cmd) || cmd.startsWith('if')) return ''
      if (!reference.test(cmd) && !/^(?:label|includegraphics|input|include|url|href|path|includepdf|lstinputlisting|cite[tp]?)$/.test(cmd)) continue
      const {value,end} = args(token.lastIndex,cmd)
      if (value == null) return ''
      if (cmd === 'label' && labels) labels.push(key(value.trim()))
      if (mentions && reference.test(cmd)) mentions.push(key(value.trim()))
      clean += text.slice(start,m.index)+(reference.test(cmd) ? m[0] : '')
      start = token.lastIndex = end
    }
    if (disabled) return ''
    return (clean+text.slice(start))
      .replace(/\\(?:emph|textbf|textit|textsf|texttt|textrm|textsc|underline|mbox|protect)\b/g,'')
      .replace(/\\([%&#$_{}])|[{}]/g,'$1').replace(/[\s\0~]+/g,' ').trim()
  }

  // Cache the stream of local events. An include is expanded at its actual
  // position each time so reordering the parent never leaves stale ordinals.
  function parse(raw) {
    const text = locate.mask(raw), args = reader(text), events = []
    const token = /\\([A-Za-z@]+|.)|\n[ \t\r]*\n/g
    const refs = new Set()
    let partial = false, start = 0, figure, sub = 0, table = 0
    let pos = 0, line = 1, disabled = 0, preamble = false, m
    const lineAt = at => {
      while (pos < at) if (raw[pos++] === '\n') line++
      return line
    }
    function boundary(at,end) {
      if (refs.size && at > start) {
        const paragraph = text.slice(start,at), mentions = [], value = prose(paragraph,null,mentions)
        const from = start+paragraph.search(/[^\s\0]/)
        if (value && value.length <= 960)
          events.push({refs:[...refs],at:from,end:at,line:lineAt(from),text:value,
            single:refs.size === 1 && mentions.length > 0 && mentions.every(name=>refs.has(name))})
      }
      refs.clear()
      start = end
    }
    try {
      while ((m = token.exec(text))) {
        if (events.length >= 4096) { partial = true; break }
        const cmd = m[1], at = m.index
        if (preamble && cmd !== 'begin' && cmd !== 'includeonly' && !macro.test(cmd)) continue
        if (disabled) {
          if (cmd?.startsWith('if')) disabled++
          if (cmd === 'else' && disabled === 1) partial = true
          if (cmd === 'fi') disabled--
          if (!disabled) start = token.lastIndex
          continue
        }
        if (cmd === 'ifthenelse') {
          partial = true
          token.lastIndex = args(token.lastIndex,cmd).end
          boundary(at,token.lastIndex)
          continue
        }
        if (!cmd || /^(?:par|newpage|clearpage|cleardoublepage|endinput)$/.test(cmd) || cmd.startsWith('if')) {
          boundary(at,token.lastIndex)
          if (cmd === 'endinput') break
          if (cmd?.startsWith('if')) {
            if (cmd !== 'iffalse' || figure) partial = true
            disabled = 1
          }
          continue
        }
        if (cmd === 'documentclass') { events.length = 0; preamble = true; continue }
        // Never visit files explicitly disabled by an include filter.
        if (cmd === 'includeonly') return {events:[],partial:true}
        if (cmd === 'captionof') partial = true
        if (!macro.test(cmd) && !skipArg.test(cmd) && !reference.test(cmd) &&
            !/^(?:begin|end|input|include|includegraphics|label|caption)$/.test(cmd)) continue
        const {option,value,star,end} = args(token.lastIndex,cmd)
        token.lastIndex = end
        if (macro.test(cmd) || skipArg.test(cmd)) { boundary(at,end); continue }
        if (value == null) {
          if (cmd === 'input' || cmd === 'include' || figure) partial = true
          boundary(at,end)
          continue
        }
        const arg = value.trim()
        if (cmd === 'begin' || cmd === 'end') {
          if (preamble && arg !== 'document') continue
          boundary(at,end)
          const open = cmd === 'begin'
          if (arg === 'document') {
            if (!open) break
            preamble = false
            events.length = 0
          } else if (/^table\*?$/.test(arg)) table += open ? 1 : -1
          else if (arg === 'subfigure') sub += open ? 1 : -1
          else if (/^figure\*?$/.test(arg)) {
            if (open) {
              if (figure) throw Error()
              figure = {env:arg,at,line:lineAt(at),assets:[],labels:[],caption:'',shortCaption:''}
            } else {
              if (!figure || figure.env !== arg || sub) throw Error()
              const {env,labels,...data} = figure
              if (labels.length > 1 || !figure.captionLine) partial = true
              events.push({figure:{...data,end,endLine:lineAt(end),label:labels.length === 1 ? labels[0] : ''}})
              figure = null
            }
          }
        } else if (cmd === 'input' || cmd === 'include') {
          boundary(at,end)
          if (figure) partial = true
          else if (!table) events.push({input:arg})
        } else if (cmd === 'caption') {
          boundary(at,end)
          if (!figure || sub) continue
          if (star || figure.captionLine) { partial = true; continue }
          figure.captionLine = lineAt(at)
          figure.caption = prose(arg,figure.labels).slice(0,960)
          figure.shortCaption = prose(option || '').slice(0,320)
        } else if (cmd === 'label') {
          if (figure && !sub && figure.captionLine) figure.labels.push(key(arg))
          else if (key(arg)) events.push({otherLabel:arg})
        } else if (cmd === 'includegraphics') {
          const asset = arg.replace(/^\.\//,'')
          if (figure && safe(asset) && figure.assets.length < 24) figure.assets.push(asset)
        } else if (!table && !figure && reference.test(cmd)) {
          for (const name of arg.split(',')) if (key(name.trim()) && refs.size < 16) refs.add(name.trim())
        }
      }
      boundary(text.length,text.length)
    } catch { partial = true }
    return {events,partial:partial || !!(preamble || figure || sub || table || disabled)}
  }

  async function collect({main,files,get,signal}) {
    const project = new Set(files.filter(p=>safe(p) && /\.(tex|ltx)$/i.test(p)))
    const root = main?.slice(0,main.lastIndexOf('/')+1) || ''
    const seen = new Set(), figures = [], mentions = new Map(), labels = new Set(), duplicates = new Set()
    let size = 0, partial = false, count = 0
    function childPath(arg) {
      const name = arg.replace(/^\.\//,'')
      return safe(name) ? root+name+(/\.(tex|ltx)$/i.test(name) ? '' : '.tex') : null
    }
    async function visit(path) {
      if (signal?.aborted) return
      if (!project.has(path) || seen.has(path) || seen.size >= 96 || size >= 2400000) { partial = true; return }
      seen.add(path)
      let entry
      try { entry = await get(path) } catch { partial = true; return }
      if (signal?.aborted) return
      if (typeof entry?.text !== 'string' || entry.text.length > 1250000 || (size += entry.text.length) > 2400000) {
        partial = true
        return
      }
      const index = entry.figureIndex ||= parse(entry.text)
      partial ||= index.partial
      if (get.prime) {
        const children = index.events.filter(e=>e.input != null).map(e=>childPath(e.input))
          .filter(name=>project.has(name) && !seen.has(name))
        if (children.length > 1) await get.prime(children.slice(0,96-seen.size))
      }
      for (const event of index.events) {
        if (signal?.aborted) return
        if (++count > 8192 || figures.length >= 1024) { partial = true; return }
        if (event.input != null) {
          const name = childPath(event.input)
          if (name) await visit(name)
          else partial = true
          continue
        }
        const label = event.figure?.label || event.otherLabel
        if (label) {
          if (labels.has(label)) duplicates.add(label)
          labels.add(label)
        }
        if (event.figure) figures.push({path,...event.figure,refs:[]})
        if (event.refs) {
          const {refs,...range} = event
          for (const name of refs) {
            if (!mentions.has(name)) mentions.set(name,[])
            const list = mentions.get(name)
            if (list.length < 4) list.push({path,...range})
          }
        }
      }
    }
    await visit(main)
    const stale = {figures:[],partial:true,error:'插图来源已变化，请重新定位。'}
    try {
      if (signal?.aborted || get.verify && !await get.verify()) return stale
    } catch { return stale }
    if (signal?.aborted) return stale
    for (const item of figures) {
      if (duplicates.has(item.label)) { item.label = ''; partial = true }
      else item.refs = mentions.get(item.label) || []
    }
    return {figures,partial,paths:[...seen]}
  }

  if (typeof module !== 'undefined') module.exports = {collect}
  else window.VoiceFigures = {collect}
})()
