'use strict'
// No model calls here. Keep the source and all candidate labels in this tab.
// Only voice.js can decide to share one selected range with a live session.
;(() => {
  const {index} = window.VoiceLocate
  const {paths, scoped, search, isOrdinal} = window.VoiceTargets
  const limit = 8
  function create({documents, allowed, select, report, resetTarget, choosePlan}) {
    const box = $('voiceMatches')
    let task, choices = [], mark, timer
    function unmark() {
      clearTimeout(timer)
      mark?.classList.remove('voice-region')
      mark?.style.removeProperty('--voice-region')
      mark = null
    }
    function cancel() {
      unmark()
      task?.abort()
      task = null
    }
    function reset() {
      cancel()
      choices = []
      box.hidden = true
      box.replaceChildren()
    }
    function invalidate(path) {
      documents.invalidate(path)
      reset()
    }

    async function find(query, signal, issue, allowFigure, paperOnly = false) {
      const doc = project, current = file
      // Explicit local navigation only. Never expand a deletion, a repair
      // request or a generic phrase into an entire figure environment.
      const target = allowFigure && window.VoiceIntent.visual(query)?.target
      if (target && (target.figure || target.ordinal) && !target.page && !target.currentPage &&
          (target.ask === 'source' || target.ask === 'locate' ||
            target.ask === 'explain' && /^(?:图\s*[\d零一二两三四五六七八九十百千]+|第\s*[\d零一二两三四五六七八九十百千]+\s*[张幅个]?图|fig(?:ure)?\.?\s*\d+)$/i.test(query))) {
        const token = preview.doc && !preview.proof && compiled === revision && !busy && $('errors').hidden && preview.sync
        const found = await window.VoiceFigureLookup.read({documents,doc,path:current,signal,target,token})
        if (!found?.source) return {error:found?.error || '无法确认插图编号。请重新编译或指定源码标签。'}
        const {path,at,end} = found.source
        const {text} = await documents.open(doc,current,signal)(path)
        if (!await found.verify()) return {error:'插图来源已变化，请重新定位。'}
        return {hits:[{path,text,start:at,end,kind:'figure',label:query,score:100}]}
      }
      const coordinate = !issue && window.VoiceIntent.coordinate(query)
      if (coordinate && coordinate.label === query) {
        const get = documents.open(doc,current,signal)
        const result = await window.VoiceEvidence.collect({scope:'section',coordinate,main:doc.main,
          files:doc.files,path:current,signal,get})
        if (result.error) return {error:result.error}
        const {path,at,end} = result.sources[0]
        const {text} = await get(path)
        return {hits:[{path,text,start:at,end,kind:'passage',label:coordinate.label,score:100}]}
      }
      const pathHits = issue ? [{path:issue.name,line:issue.line}] : paths(doc.files,query)
      const scope = !pathHits && scoped(doc.files,query)
      let files = pathHits ? pathHits.map(h => h.path) : scope ? scope.files : isOrdinal(query) ? [current] :
        [...new Set([current, doc.main, ...doc.files])].filter(f => /\.(tex|ltx)$/i.test(f))
      const hits = []
      const get = documents.open(doc,current,signal,files)
      let size = 0, next = 0, incomplete = false
      // The paper palette follows the same includes as figure lookup. Opening
      // a file by its exact name remains possible even for independent drafts.
      if (paperOnly && !pathHits) {
        const index = await window.VoiceFigures.collect({main:doc.main,files:doc.files,get,signal})
        if (index.error) return {error:index.error}
        files = index.paths
        incomplete = index.partial
      } else if (files.length > 1 && get.prime) {
        // A voice command has to check *all* possible matches before
        // offering a unique edit. Batch only that same bounded scan. A
        // file-qualified query never expands to the surrounding project.
        await get.prime(files.slice(0,96))
      }
      incomplete ||= files.length > 96
      // Bound fan-out and memory on archives containing many independent papers.
      async function scan() {
        while (!signal.aborted && next < Math.min(96, files.length)) {
          const order = next++, path = files[order]
          try {
            const entry = await get(path), {text} = entry
            if (signal.aborted) return
            size += text.length
            if (size > 3000000 || text.length > 1250000) { incomplete = true; continue }
            if (pathHits) {
              const {line} = pathHits[order]
              const hit = {path,order,text,score:100,label:line ? '第 '+line+' 行' : '打开文件'}
              if (!line) {
                hits.push({...hit,start:0,end:0,kind:'file'})
                continue
              }
              const analysis = issue && window.VoiceRepair.inspect(text,issue)
              if (analysis) hits.push({...hit,start:analysis.start,end:analysis.end,kind:'issue',analysis})
              else {
                let start = 0
                for (let n=1; n<line; n++) {
                  start = text.indexOf('\n',start)+1
                  if (!start) break
                }
                if (start || line === 1) {
                  const stop = text.indexOf('\n',start)
                  hits.push({...hit,start,end:stop < 0 ? text.length : stop,kind:issue ? 'unresolved' : 'line'})
                }
              }
              continue
            }
            entry.data ||= index(text)
            for (const hit of search(entry.data, scope?.query || query).slice(0,limit)) {
              hits.push({...hit, path, order, text})
            }
          } catch { incomplete = true }
        }
      }
      await Promise.all(Array.from({length:3}, scan))
      // A sibling may have changed during a cold scan, making what looked
      // like a unique formula ambiguous. Check before selecting or sharing.
      if (!paperOnly && files.length > 1 && !await get.verify()) return {error:'定位期间文件已变化，请重新定位。'}
      hits.sort((a,b) => b.score - a.score || a.order - b.order || a.start - b.start)
      return {hits:hits.filter(h => h.score === hits[0].score).slice(0,limit), incomplete,
        verify:() => get.verify(true)}
    }

    async function run(query, remove = false, spoken = false, live = () => true, issue = null, citation = null, resolvePDF = null, edit = null) {
      if (!allowed()) return {error:'请先处理当前建议或后台任务，再定位。'}
      const number = query.match(/^第?([1-8一二三四五六七八])(?:个|项|处|条)$/)
      const choice = number && choices[Number(number[1]) ? Number(number[1])-1 : '一二三四五六七八'.indexOf(number[1])]
      reset()
      const doc = project, version = revision, active = task = new AbortController()
      const current = () => !active.signal.aborted && doc === project && revision === version && live() && allowed()
      const stale = {error:'位置已失效，请重新定位。'}
      try {
        const previous = resetTarget()
        if (number && !choice) return {error:'没有这个候选，请先定位具体名称。'}
        let hit = choice
        if (resolvePDF) {
          // No fuzzy search fallback for an edit addressed by PDF position.
          const span = await resolvePDF(active.signal)
          if (!current()) return stale
          if (span.error) return span
          if (!await span.verify() || !current()) return stale
          hit = {...span,kind:'pdf'}
        }
        if (!hit) {
          if (remove && window.VoiceIntent.coordinate(query))
            return {error:'请先定位并核对该段落，再明确指定删除范围。'}
          const {hits, incomplete, error} = await find(query, active.signal, issue,!remove && !issue && !citation)
          if (!current()) return stale
          if (error) return {error}
          if (!hits.length) return {error:incomplete ? '部分文件未检索，请打开目标文件后重试。' : '未找到目标，请换用原文关键词、标签或宏名。'}
          if (hits.length > 1 || incomplete || (remove && hits[0].score === 80)) {
            choices = hits
            hits.forEach((item,i) => {
              const button = document.createElement('button')
              const line = 1 + (item.text.slice(0,item.start).match(/\n/g) || []).length
              button.textContent = (i+1) + ' · ' + item.path + ' 第 ' + line + ' 行 · ' + item.label
              button.onclick = () => {
                if (!choosePlan?.(i+1)) run('第'+(i+1)+'个').then(report)
              }
              box.append(button)
            })
            box.hidden = false
            box.scrollIntoView({block:'nearest'})
            return {status:(incomplete ? '部分文件未检索。' : '') + '请在列表选一项，或说“定位第一个”等。', candidates:hits.length}
          }
          hit = hits[0]
        }
        if (!current()) return stale
        if (hit.path !== file) {
          if (!doc.files.includes(hit.path)) return stale
          await load(doc, hit.path, current)
        }
        if (!current() || hit.path !== file || cm.getOption('readOnly')) return stale
        if (cm.getValue() !== hit.text) {
          documents.invalidate(file)
          return stale
        }
        if (citation) {
          if (spoken || remove || hit.path !== citation.path || citation.at < hit.start ||
              citation.at > hit.end || citation.end > hit.text.length) return stale
          hit = {...hit,start:citation.at,end:citation.end,kind:'passage'}
        }
        window.showPane('sourcePane')
        const from = cm.posFromIndex(hit.start), to = cm.posFromIndex(hit.end)
        cm.setSelection(from, to)
        cm.scrollIntoView(from, 64)
        if (hit.kind === 'file') return {status:'已打开文件。请再指定章节、公式标签或关键词。', navigationOnly:true}
        if (hit.kind === 'unresolved') return {error:'已跳到报错行，无法安全提取源码。请选中相关代码后共享。'}
        return select(hit, remove, spoken && hit.kind !== 'figure', previous, edit)
      } catch {
        return {error:'定位失败，请核对项目是否已保存、文件是否可读。'}
      } finally {
        if (task === active) task = null
      }
    }
    async function findDocument(target) {
      if (!allowed()) return report({error:'请先处理当前建议或后台任务，再定位。'})
      reset()
      resetTarget()
      const active = task = new AbortController()
      const current = () => !active.signal.aborted && allowed()
      try {
        const row = await window.VoiceVisual.documentHit(target,current)
        if (!current()) return
        if (row.error) return report(row)
        mark = window.VoiceVisual.focus(row)
        if (!mark) return report({error:'无法显示此页。'})
        timer = setTimeout(unmark,8000)
        report({status:row.label+' · '+row.detail})
      } catch {
        if (current()) report({error:'未能核对 PDF 位置。'})
      } finally {
        if (task === active) task = null
      }
    }
    $('voiceFind').onsubmit = e => {
      e.preventDefault()
      const q = $('voiceQuery').value.trim()
      if (q) {
        const intent = window.VoiceIntent.documentQuery(q)
        if (intent) return findDocument(intent.target)
        const n = window.VoiceAgent.issueNumber(q)
        const issue = n && window.currentCompileIssues()[n-1]
        if (n && !issue) return report({error:'没有对应的当前编译错误，请先编译。'})
        run(q,false,false,() => true,issue).then(report)
      }
    }
    const findPaper = (query,signal) => find(query,signal,null,false,true)
    return {run, findPaper, reset, cancel, invalidate, unmark}
  }
  window.VoiceSource = {create}
})()
