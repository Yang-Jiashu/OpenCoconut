'use strict'

// Non-expanding TeX lookup. All ranges are UTF-16 offsets in the original
// file, even when the text used for matching has been masked or normalized.
;(() => {
  const headings = /^(?:part|chapter|section|subsection|subsubsection|paragraph|subparagraph)$/
  const titles = /^(?:title|icmltitle|aistatstitle|papertitle)$/
  const macro = /^(?:newcommand|renewcommand|providecommand|DeclareRobustCommand|[egx]?def)$/
  const spaces = /[\s~\0]+/g
  const fold = s => s.replace(spaces, ' ').trim().toLowerCase()
  const plain = s => s.replace(/\\(?:emph|textbf|textit|textsf|textrm|textsc|underline|mbox)(?=\s*\{)/g, '')
    .replace(/\\label\s*\{[^{}]*\}/g, '').replace(/\\([%&#$_{}])|[{}]/g, '$1')
    .replace(spaces, ' ').trim()

  // NULs keep skipped spans from becoming searchable or joining words on
  // either side. Escaped backslashes and percent signs consume a full token.
  function mask(text) {
    const token = /\\begin\s*\{((?:verbatim|Verbatim|lstlisting|minted|comment|filecontents)\*?)\}|\\(?:verb\*?|lstinline(?:\[[^\]\r\n]*\])?)([^\sA-Za-z])|\\.|%[^\r\n]*/g
    const parts = []
    let m, copied = 0
    while ((m = token.exec(text))) {
      if (m[1]) {
        const end = '\\end{' + m[1] + '}'
        const pos = text.indexOf(end, token.lastIndex)
        token.lastIndex = pos < 0 ? text.length : pos + end.length
      } else if (m[2]) {
        let i = token.lastIndex
        while (i < text.length && !/[\r\n]/.test(text[i]) && text[i] !== m[2]) i++
        token.lastIndex = text[i] === m[2] ? i + 1 : i
      } else if (m[0][0] !== '%') continue
      parts.push(text.slice(copied, m.index), '\0'.repeat(token.lastIndex - m.index))
      copied = token.lastIndex
    }
    return copied ? parts.join('') + text.slice(copied) : text
  }

  // Pair delimiters once. A ']' protected by braces cannot close an optional
  // argument. Missing closing delimiters never extend a selection to EOF.
  function pair(text) {
    const ends = new Uint32Array(text.length), braces = [], brackets = []
    const token = /\\.|[{}[\]]/g
    let m
    while ((m = token.exec(text))) {
      const i = m.index
      switch (m[0]) {
        case '{': braces.push(i); break
        case '}':
          if (braces.length) ends[braces.pop()] = i + 1
          while (brackets.length && brackets.at(-1).depth > braces.length) brackets.pop()
          break
        case '[': brackets.push({i,depth:braces.length}); break
        case ']':
          if (brackets.at(-1)?.depth === braces.length) ends[brackets.pop().i] = i + 1
      }
    }
    return ends
  }

  function index(source) {
    const text = mask(source), ends = pair(text), entries = [], stack = []
    const token = /\\([A-Za-z@]+|.)/g, control = /\\([A-Za-z@]+|.)/y
    function skip(i) {
      while (i < text.length && /[\s\0]/.test(text[i])) i++
      return i
    }
    function add(start, end, kind, cmd, name, from, to) {
      const label = ('\\' + cmd + ' ' + name).trim().slice(0, 96)
      entries.push({start,end,kind,cmd,name:fold(name),label,from,to})
    }
    let m
    while ((m = token.exec(text))) {
      const cmd = m[1], start = m.index
      let at = skip(token.lastIndex)
      if (text[at] === '*') at = skip(at + 1)
      if (cmd === 'begin' || cmd === 'end') {
        if (text[at] !== '{' || !ends[at]) continue
        const env = text.slice(at + 1, ends[at] - 1).trim()
        token.lastIndex = ends[at]
        if (cmd === 'begin') stack.push({start,env,from:ends[at]})
        else {
          const open = stack.pop()
          if (!open || env !== open.env) { stack.length = 0; continue }
          if (env === 'document' || !/^[A-Za-z@*]+$/.test(env)) continue
          const name = env.replace(/\*$/, '')
          const kind = /^(?:abstract|definition)$/.test(name) ? name : 'environment'
          add(open.start, ends[at], kind, name, plain(text.slice(open.from, Math.min(start, open.from + 120))), open.from, start)
        }
        continue
      }

      let kind, name = ''
      if (macro.test(cmd)) {
        kind = 'definition'
        const grouped = text[at] === '{'
        control.lastIndex = grouped ? skip(at + 1) : at
        const word = control.exec(text)
        if (!word || (grouped && skip(control.lastIndex) !== ends[at] - 1)) continue
        name = word[0]
        at = skip(grouped ? ends[at] : control.lastIndex)
        if (cmd.endsWith('def')) {
          while (text[at] === '#' && /[1-9]/.test(text[at + 1])) at = skip(at + 2)
        }
      } else if (titles.test(cmd)) kind = 'title'
      else if (headings.test(cmd)) kind = 'section'
      else if (/^(?:label|abstract|author|date|subtitle|keywords|caption)$/.test(cmd)) kind = cmd
      else continue
      for (let i = 0; i < 2 && text[at] === '[' && ends[at]; i++) at = skip(ends[at])
      if (text[at] !== '{' || !ends[at]) continue
      const end = ends[at]
      if (!name) {
        const body = text.slice(at + 1, end - 1)
        // An unrelated closing brace later in the document can otherwise
        // make a half-written heading look complete.
        if (/\\(?:begin|end)\s*\{document\}|\\(?:maketitle|title|section|chapter|subsection)(?![A-Za-z@])/.test(body)) continue
        if (kind === 'title' && /\\(?:author|date)(?![A-Za-z@])|\\begin\s*\{abstract\}/.test(body)) continue
        name = plain(body)
      }
      add(start, end, kind, cmd, name, at + 1, end - 1)
      // Don't mistake declarations inside a macro's replacement for a live title.
      if (kind === 'definition') token.lastIndex = end
    }
    return {text,entries}
  }

  const aliases = new Map([
    ['title', /^(?:(?:整[个篇]|全文)?(?:论文|文章|技术报告|报告|文档|正文)?的?(?:主标题|标题|题目)|(?:paper |main )?title)(?:的?定义|命令|宏| definition| command)?$/],
    ['section', /^(?:章节|章节标题|小节标题|节标题|章标题|sections?)$/],
    ['abstract', /^(?:论文)?(?:摘要|abstract)$/],
    ['author', /^(?:论文)?(?:作者|作者信息|authors?)$/],
    ['date', /^(?:日期|date)$/], ['subtitle', /^(?:副标题|subtitle)$/],
    ['definition', /^(?:定义|定义环境|definition)$/],
    ['label', /^(?:标签|label)$/], ['caption', /^(?:图注|表注|caption)$/],
    ['keywords', /^(?:关键词|关键字|keywords)$/]
  ])
  const sectionNames = new Map([
    ['引言','introduction'], ['绪论','introduction'], ['介绍','introduction'], ['相关工作','related work'],
    ['模型架构','model architecture'], ['模型结构','model architecture'], ['方法','method'], ['实验','experiment'],
    ['评估','evaluation'], ['讨论','discussion'], ['结论','conclusion'],
    ['附录','appendix'], ['致谢','acknowledg'], ['预训练','pre-training'], ['后训练','post-training'],
    ['推理','inference'], ['结果','results'], ['实验结果','results'], ['概述','overview'],
    ['概览','overview'], ['安全评估','safety'], ['消融实验','ablation'], ['局限性','limitation'],
    ['语音实验','speech experiments'], ['视觉实验','vision experiments']
  ])

  function deletionQuery(query) {
    const q = fold(query).replace(/[。！!]$/, '')
    // Preserve the declaration used by \maketitle unless explicitly targeted.
    return aliases.get('title').test(q) && !/(?:定义|命令|宏|definition|command)$/.test(q)
      ? '标题内容' : query
  }

  function search(data, query) {
    if (typeof query !== 'string' || query.includes('\0')) return []
    const {text,entries} = data
    const q = fold(query).replace(/[。！!？?]$/, '').trim()
    if (!q) return []
    const named = /^\\(label|(?:sub){0,2}section|chapter|title)\*?\s*\{([^{}]+)\}$/.exec(q)
    const env = /^\\begin\s*\{([a-z@*]+)\}$/.exec(q)
    const command = env ? env[1].replace(/\*$/, '') : q.replace(/^\\/, '')
    const content = command.replace(/(?:的?(?:内容|文字|文本)| (?:text|content))$/, '').trim()
    const alias = content.replace(/\s+(?=的?定义|命令|宏)/g,'')
    const kind = [...aliases].find(([,pattern]) => pattern.test(alias))?.[0]
    const word = q.replace(/^(?:宏定义|宏|定义|标签|章节标题|章节)\s*[:：]?\s*/, '')
      .replace(/(?:的?定义|的?章节|章节标题)$/, '').trim().replace(/^\\/, '')
    const hits = []
    function hit({start,end,kind,label}, score) {
      hits.push({start,end,kind,label,score})
    }
    for (const e of entries) {
      if (named) {
        if (e.cmd === named[1] && e.name === named[2].trim()) hit(e,100)
      } else if (kind) {
        const fallback = (kind === 'title' && e.kind === 'definition' && /^\\(?:@|paper|main|my|report|doc|article)?title$/.test(e.name)) ||
          (kind === 'abstract' && e.kind === 'section' && /^(?:摘要|abstract)$/.test(e.name))
        if (e.kind !== kind && !fallback) continue
        if (kind === 'definition' && content !== '定义' && e.cmd !== 'definition') continue
        const score = fallback ? 90 : 100
        if (content === command) hit({...e,kind}, score)
        else {
          let start = e.from, end = e.to
          while (start < end && /[\s\0]/.test(text[start])) start++
          while (end > start && /[\s\0]/.test(text[end - 1])) end--
          hit({start,end,kind:kind+'-text',label:e.label},score)
        }
      } else if (e.cmd.toLowerCase() === command) hit(e,100)
      // Environment excerpts are only for the local list. A query matching
      // their first words must not select the entire equation or figure.
      else if (macro.test(e.cmd) && word && e.name.slice(1) === word) hit(e,100)
      else if (!q.startsWith('\\') && word && !/^(?:environment|abstract|definition)$/.test(e.kind) &&
          (e.name === q || e.name === word)) hit(e,100)
      else if (e.kind === 'section' && sectionNames.has(word) && e.name.includes(sectionNames.get(word)))
        hit(e,e.name === sectionNames.get(word) ? 98 : 95)
      else if (!q.startsWith('\\') && /^(?:section|title|label|caption)$/.test(e.kind) &&
          word.length > 1 && e.name.includes(word)) hit(e,80)
    }
    if (!kind && !hits.some(h => h.score >= 95) && !q.startsWith('\\')) {
      // Literal keyword lookup, never interpret a model-supplied regex.
      const structures = hits.slice(0,100)
      const literal = q.replace(/[.*+?^$(){}|[\]\\]/g, '\\$&').replace(/ /g, '[\\s~]+')
      const re = new RegExp(literal, 'giu')
      let m
      while (hits.length < 100 && (m = re.exec(text))) {
        const start = m.index, end = re.lastIndex
        if (structures.some(h => h.start <= start && h.end >= end)) continue
        const label = text.slice(Math.max(0, start - 20), end + 32).replace(spaces, ' ').trim()
        hit({start,end,kind:'text',label},60)
      }
    }
    return hits.sort((a,b) => b.score - a.score || a.start - b.start).slice(0,100)
  }

  // Never insert a generated section or placeholder into the root preamble.
  // An empty caret at the start of a newly opened project is not a body range.
  function misplacedInsertion(source, position, value) {
    const text = mask(source)
    const cls = text.search(/\\documentclass\b/)
    if (cls < 0) return false
    const start = text.search(/\\begin\s*\{document\}/)
    const inserted = mask(value).replace(/\0/g,'').trim()
    if (!inserted) return false
    if (position <= cls && !/^\\(?:PassOptionsToPackage|PassOptionsToClass|RequirePackage)\b/.test(inserted))
      return true
    return position <= start && /\\(?:part|chapter|section|subsection|paragraph|maketitle)\b/.test(inserted)
  }

  const lib = {index,mask,search,misplacedInsertion,deletionQuery}
  if (typeof module !== 'undefined') module.exports = lib
  else window.VoiceLocate = lib
})()
