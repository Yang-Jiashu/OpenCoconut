'use strict'
// No model calls here. Keep the source and all candidate labels in this tab.
// Only voice.js can decide to share one selected range with a live session.
;(() => {
  const {index} = window.VoiceLocate
  const {paths, scoped, search, isOrdinal} = window.VoiceTargets
  const limit = 8
  function create({allowed, select, report, resetTarget, choosePlan}) {
    const box = $('voiceMatches')
    let task, choices = [], cache
    function cancel() {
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
      if (path) cache?.entries.delete(path)
      else cache = null
      reset()
    }

    async function find(query, signal, issue) {
      const doc = project, current = file
      // Reuse sibling files during one conversation. A hit in another file
      // must still match a fresh load before it can be shared.
      const now = performance.now()
      if (cache?.doc !== doc || cache.files !== doc.files || now - cache.since > 30000)
        cache = {doc, files:doc.files, since:now, entries:new Map()}
      const {entries} = cache
      const pathHits = issue ? [{path:issue.name,line:issue.line}] : paths(doc.files,query)
      const scope = !pathHits && scoped(doc.files,query)
      const files = pathHits ? pathHits.map(h => h.path) : scope ? scope.files : isOrdinal(query) ? [current] :
        [...new Set([current, doc.main, ...doc.files])].filter(f => /\.(tex|ltx)$/i.test(f))
      const hits = []
      let size = 0, next = 0, incomplete = files.length > 96
      // Bound fan-out and memory on archives containing many independent papers.
      async function scan() {
        while (!signal.aborted && next < Math.min(96, files.length)) {
          const order = next++, path = files[order]
          try {
            let entry = entries.get(path)
            const text = path === current ? cm.getValue() : (!issue ? entry?.text : null) ??
              (await api('read', {id:doc.id, file:path}, null, signal)).replace(/\r\n?/g,'\n')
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
            if (entry?.text !== text) {
              entry = {text, data:index(text)}
              entries.set(path,entry)
            }
            for (const hit of search(entry.data, scope?.query || query).slice(0,limit)) {
              hits.push({...hit, path, order, text})
            }
          } catch { incomplete = true }
        }
      }
      await Promise.all(Array.from({length:3}, scan))
      hits.sort((a,b) => b.score - a.score || a.order - b.order || a.start - b.start)
      return {hits:hits.filter(h => h.score === hits[0].score).slice(0,limit), incomplete}
    }

    async function run(query, remove = false, spoken = false, live = () => true, issue = null) {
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
        if (!hit) {
          const {hits, incomplete} = await find(query, active.signal, issue)
          if (!current()) return stale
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
          cache?.entries.delete(file)
          return stale
        }
        window.showPane('sourcePane')
        const from = cm.posFromIndex(hit.start), to = cm.posFromIndex(hit.end)
        cm.setSelection(from, to)
        cm.scrollIntoView(from, 64)
        if (hit.kind === 'file') return {status:'已打开文件。请再指定章节、公式标签或关键词。', navigationOnly:true}
        if (hit.kind === 'unresolved') return {error:'已跳到报错行，无法安全提取源码。请选中相关代码后共享。'}
        return select(hit, remove, spoken, previous)
      } catch {
        return {error:'定位失败，请核对项目是否已保存、文件是否可读。'}
      } finally {
        if (task === active) task = null
      }
    }
    $('voiceFind').onsubmit = e => {
      e.preventDefault()
      const q = $('voiceQuery').value.trim()
      if (q) {
        const n = window.VoiceAgent.issueNumber(q)
        const issue = n && window.currentCompileIssues()[n-1]
        if (n && !issue) return report({error:'没有对应的当前编译错误，请先编译。'})
        run(q,false,false,() => true,issue).then(report)
      }
    }
    return {run, reset, cancel, invalidate}
  }
  window.VoiceSource = {create}
})()
