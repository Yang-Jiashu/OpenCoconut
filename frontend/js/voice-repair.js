'use strict'

// Produce a reviewed suggestion, never an edit. Reuse the locator's masking
// of comments, verbatim blocks and inline code without changing source offsets.
;(() => {
  const common = typeof module !== 'undefined'
  const locator = common ? require('./voice-locate') : window.VoiceLocate
  const typos = new Map([
    ['textfb','textbf'], ['texbf','textbf'], ['textbff','textbf'],
    ['textti','textit'], ['texit','textit'], ['emhp','emph'],
    ['sectoin','section'], ['seciton','section'], ['subsectoin','subsection'],
    ['lable','label'], ['capiton','caption'], ['inclduegraphics','includegraphics']
  ])

  function lineStart(source, line) {
    const newline = /\r\n?|\n/g
    for (let i = 1; i < line; i++) if (!newline.exec(source)) return -1
    return newline.lastIndex
  }

  // Refuse a prose fix in math, a nested argument or an unknown environment.
  function prose(prefix) {
    const envs = [], tokens = /\\(begin|end)\s*\{([^{}]+)\}|\\.|\$\$|[$}{]/g
    let math = false, depth = 0, m
    while ((m = tokens.exec(prefix))) {
      if (m[1] === 'begin') envs.push(m[2])
      else if (m[1] === 'end') {
        if (envs.pop() !== m[2]) return false
      } else if (m[0] === '{') depth++
      else if (m[0] === '}') depth--
      else if (['$$', '$', '\\(', '\\)', '\\[', '\\]'].includes(m[0])) math = !math
    }
    return !math && depth === 0 &&
      envs.every(name => /^(document|center|flushleft|flushright|quote|quotation)$/.test(name))
  }

  function inspect(source, issue) {
    if (typeof source !== 'string' || source.length > 1250000 || !Number.isSafeInteger(issue?.line) || issue.line < 1 ||
        typeof issue.message !== 'string' || issue.message.length > 500) return null
    const start = lineStart(source, issue.line)
    if (start < 0) return null
    const newline = /[\r\n]/g
    newline.lastIndex = start
    const stop = newline.exec(source)?.index ?? source.length
    if (stop - start > 6000) return null
    const text = locator.index(source).text
    const row = text.slice(start,stop).trimEnd().replace(/\0+$/, '').trimEnd()
    if (!row.trim() || row.includes('\0') || /\\(?:verb|lstinline)\b/.test(source.slice(start,stop))) return null
    const end = start + row.length
    const result = (replacement, reason) => ({start,end,replacement,reason})
    const prefix = text.slice(0,start), message = issue.message.trim()
    const undefinedCommand = /^Undefined control sequence\.?$/i.test(message)

    // A heading pasted ahead of the class can hide the entire preamble. Only
    // comment out a short, plain block. Never drop it or touch class options.
    if ((undefinedCommand || /Missing \\begin\{document\}/i.test(message)) &&
        !prefix.replace(/\0/g,'').trim() && /^\s*\\(?:sub)*section\*?\{/.test(row)) {
      const head = source.slice(start,start+800)
      const offset = head.search(/\\documentclass\b/)
      const block = head.slice(0,offset)
      if (offset > 0 && block.split('\n').length <= 6 &&
          /^[ \t]*\\(?:sub)*section\*?\{[^\\{}%\r\n]+\}[^\\{}%]*$/.test(block) &&
          /\\begin\{document\}/.test(text.slice(start+offset))) {
        const eol = source.includes('\r\n') ? '\r\n' : '\n'
        const commented = block.replace(/^([^\r\n]+)/gm,'% $1')
        return {start,end:start+offset,replacement:commented+(/\n$/.test(commented) ? '' : eol),
          reason:'章节出现在文档类声明之前。建议注释这几行，保留原文和文档类声明。'}
      }
    }

    if (/^Missing \$ inserted\.?$/i.test(message) && !/[\\^{}$#&=+]|:\/\//.test(row) &&
        /^[^_]*[\p{L}\d]{2}_[\p{L}\d][^_]*$/u.test(row) && prose(prefix)) {
      return result(row.replace('_','\\_'), '正文中有一个未转义的下划线，建议将它按普通字符排版。')
    }
    if (undefinedCommand && row.split('\\').length === 2) {
      const command = /\\([A-Za-z]+)(?=\s*\{)/.exec(row)
      const fixed = typos.get(command?.[1])
      if (fixed) return result(row.replace(command[0],'\\'+fixed), '命令疑似拼错，建议改为 \\' + fixed + '。')
    }

    // A generic failure inside a custom title macro is ambiguous. Only
    // fairmeta is known here to dereference a missing \titlelist.
    const needsTitle = /^(?:LaTeX Error:\s*)?No \\title given\.?$/.test(message) ||
      (undefinedCommand && /\\documentclass(?:\[[^\]]*\])?\{fairmeta\}/.test(prefix))
    if (needsTitle && row.trim() === '\\maketitle' && /\\begin\{document\}/.test(prefix) &&
        !/\\(?:title|titlelist|input|include|subfile|import)\b/.test(prefix)) {
      const indent = row.slice(0,row.indexOf('\\'))
      const eol = prefix.endsWith('\r\n') ? '\r\n' : '\n'
      return result(indent+'\\title{}'+eol+row, '若误删标题，请优先说“撤销”。若要保留空标题，可补一条空标题定义。')
    }

    const mismatch = /^(?:LaTeX Error:\s*)?\\begin\{([A-Za-z]+\*?)\} on input line (\d+) ended by \\end\{([A-Za-z]+\*?)\}\.?$/.exec(message)
    if (mismatch) {
      const [, open, line, close] = mismatch
      const pos = +line < issue.line && +line > 0 ? lineStart(source,+line) : -1
      const block = pos < 0 ? '' : text.slice(pos,start).replace(/^[ \t]+/,'')
      const begin = '\\begin{'+open+'}'
      if (open !== close && open !== 'document' && close !== 'document' &&
          row.trim() === '\\end{'+close+'}' && block.startsWith(begin) && prose(text.slice(0,pos)) &&
          !/\\(?:begin|end)\s*\{/.test(block.slice(begin.length))) {
        return result(row.replace('{'+close+'}','{'+open+'}'), '报错行的结束环境与第 '+line+' 行的开始环境不一致。')
      }
    }
    return result(null, '已定位报错行，无法可靠推断替换内容。')
  }

  if (common) module.exports = {inspect}
  else window.VoiceRepair = {inspect}
})()
