'use strict'
// Only final *user* speech from the local recognizer, or a question explicitly
// typed in the editor, is allowed into this router. Never assistant transcripts.
;(() => {
  function number(word) {
    word = word.replace(/两/g,'二')
    if (/^\d{1,4}$/.test(word)) return Number(word)
    if (!/^[一二三四五六七八九]?十?[一二三四五六七八九]?$/.test(word)) return 0
    const digit = s => s ? '零一二三四五六七八九'.indexOf(s) : 0
    const [a,b] = word.split('十')
    return b === undefined ? digit(a) : (digit(a) || 1)*10+digit(b)
  }

  function scope(q,previous) {
    q = q.replace(/^问[，,\s]*/,'')
    const pointed = q.match(/^(?:定位到?|找到|跳到)\s*(.{1,100}?)(?:[，,、]|然后|并|再)\s*(?:然后|再|并)?\s*(?:讲|解释|说明|介绍|概括|解读|分析|告诉我|说说)/)
    if (pointed) return pointed[1].trim()
    const named = q.match(/[《“「"]([^》”」"]{1,110})[》”」"]/)
    if (named && /章|节|定位|讲解|介绍|explain|section/i.test(q)) return named[1]
    const formula = q.match(/(?:第\s*[一二三四五六七八九十两0-9]+\s*个\s*(?:公式|方程))|(?:公式|equation)\s*[:：]?\s*(?:eq:)[\w.-]+/i)
    if (formula) return formula[0]
    const heading = q.match(/(引言|摘要|结论|实验结果|实验|方法|讨论|局限性|消融实验|模型架构|相关工作|预训练|后训练|安全评估)(?:这一节|部分|章节|那一节|一节|这[一块个]?[段节]|里|中|主要[讲说写]|[讲说写][的了])/)
    if (heading) return heading[1]
    const label = q.match(/^(?:explain|summari[zs]e|describe|what (?:does|did|is in)) (?:the )?([a-z][\w -]{0,72}?) section\b/i)
    if (label && !/^(?:this|current)$/i.test(label[1])) return label[1]
    if (/这[一個个]?(?:小?节|章)|本节|当前章节|current section|this section/i.test(q)) return '本节'
    if (/这一?段|这[一個个]?部分|这一块|这里|这儿|刚才定位|选区|当前|这个公式|this (?:part|passage|paragraph)|\bhere\b/i.test(q)) return '当前位置'
    if (/整篇|全文|这篇|这份报告|这篇文章|全篇|本文|本论文|这项研究|论文的|这篇技术报告|(?:the|this|whole|entire) (?:paper|article|report|document)\b/i.test(q)) return '全文'
    const title = q.match(/^(?:讲解|讲讲|解释|介绍|概括|总结|解读|分析|explain\b|describe\b|summari[zs]e\b)(?:一下|下)?\s*(?:the )?([^，,。？?]{1,100}?)(?:的内容|章节|这一章|部分|\s+section)?(?:[，,]|$)/i)
    if (title && !/^(?:论文|文章|全文|技术报告|报告|本节|这里|这一段|选区|刚才|一下|这段|这个|它|this|it|the paper)$/i.test(title[1]))
      return title[1].trim()
    if (/^(?:论文|文章|报告|技术报告)|^(?:讲解|介绍|概括|总结|解读)(?:一下)?(?:论文|文章|报告|技术报告)/.test(q)) return '全文'
    if (/^(?:那|所以|为什么|还有|具体|接着|然后|它|他们|what about|why|how about)/i.test(q) && previous) return previous
    return '当前位置'
  }

  function route(raw, previous = '') {
    if (typeof raw !== 'string' || !raw.trim() || raw.length > 600) return {kind:'unclear'}
    const q = raw.trim().replace(/^(?:(?:麻烦|请)(?:你|帮我)?|帮我|你能不能|please\b)[，,\s]*/i,'')
      .replace(/[。！？.!?]+$/,'').trim()
    if (!q || /^(?:不用|不要|别|先别|先不要|停止|取消讲解|等一下|stop\b)/i.test(q)) return {kind:'unclear'}
    if (/[?？]/.test(raw) && /^(?:确认|放弃|撤销|重做|回退|挂断|结束|confirm|undo|redo|discard)/i.test(q))
      return {kind:'unclear'}
    const action = (name,args={}) => ({kind:'action',name,args})
    const page = q.match(/^(?:请)?(?:翻到|跳到|打开|转到|看|显示)?第?\s*([0-9一二三四五六七八九十两]+)\s*页$/)
    if (page && number(page[1])>0) return action('show_page',{page:number(page[1])})
    if (/^(?:重新)?编译(?:一下)?$/.test(q)) return action('compile')
    if (/^编译(?:好了吗|成功了吗|状态|怎么样了)$/.test(q)) return action('get_status')
    const zoom = /^(放大|缩小|重置)(?:一下)?(?:PDF|预览|缩放)?$/i.exec(q)
    if (zoom) return action('zoom_pdf',{action:({'放大':'in','缩小':'out','重置':'reset'})[zoom[1]]})
    const control = /^(暂停|继续|取消|重试)(?:计划|任务|当前步骤)?$/.exec(q)
    if (control) return action('plan_control',{action:({'暂停':'pause','继续':'resume','取消':'cancel','重试':'retry'})[control[1]]})
    if (/^[上下]一段$/.test(q)) return action('share_adjacent_paragraph',{direction:q.startsWith('上')?'previous':'next'})
    if (/^第[一二三四五六七八1-8]个$/.test(q)) return action('locate_source',{query:q})
    const locate = q.match(/^(?:定位到?|跳转到|找到|查找|locate\b|find\b)\s*(.{1,120})$/i)
    if (locate && !/讲|解释|介绍|什么|概括|总结|修改|删除|改成|告诉我|说说|[，,？?]/.test(locate[1]))
      return action('locate_source',{query:locate[1].trim()})
    // Even a perfect transcription never manufactures a review ticket. The
    // original tool and its permission, revision and proposal checks still apply.
    if (/^(?:确认(?:应用|修改|并编译|应用并编译)?|放弃(?:修改)?|取消修改|confirm|discard)$/i.test(q))
      return {kind:'review',apply:/^(?:确认|confirm)/i.test(q)}
    if (/^(?:撤销|回退|撤回|回滚|重做|undo|redo)$/i.test(q))
      return {kind:'history',redo:/^(?:重做|redo)$/i.test(q)}
    if (/^(?:结束通话|结束对话|挂断|hang up|end call)$/i.test(q)) return {kind:'end'}
    if (/^(?:保存|恢复|回到)(?:.*版本|上一版)/.test(q)) return {kind:'version',save:q.startsWith('保存')}
    if (/^(?:先)?(?:把|将|修改|改成|改为|润色|重写|替换|删除|插入|修复|修一下|写|精简|翻译|rewrite|replace|edit|fix|delete)/i.test(q) &&
        !/(?:什么|为何|为什么|吗|如何|怎么|[?？]|讲清楚|讲一?讲|讲解|解释一下|说说)/.test(raw))
      return {kind:'editing',deleting:/删除|删掉|delete/i.test(q)}
    if (/讲|解释|说说|解读|介绍|概括|总结|分析|告诉我|论文|全文|本节|这个部分|什么|哪[一里些]|如何|为什么|为何|怎样|怎么|多少|有何|含义|依据|结论|贡献|局限|结果|问题|吗|[？?]|\b(?:explain|describe|summari[zs]e|what|why|when|how|which|who)\b/i.test(raw))
      return {kind:'question',target:scope(q,previous),question:raw.trim()}
    return {kind:'unclear'}
  }
  function allows(intent,name,args) {
    switch (intent?.kind) {
      case 'review':
        return name === 'review_edit' && /^(?:确认|confirm)/i.test(String(args?.phrase).trim()) === intent.apply
      case 'history': {
        const command = route(args?.phrase)
        return name === 'history_edit' && command.kind === 'history' && command.redo === intent.redo
      }
      case 'version': return name === 'file_version' && (args?.action === 'save') === intent.save
      case 'end': return name === 'end_call'
      case 'editing':
        if (name === 'propose_delete') return intent.deleting
        if (name === 'paper_task' && /讲解|解释|概括|总结|删除|去掉|移除/.test(args?.instruction)) return false
        return ['rewrite_selection','propose_edit','paper_task','paper_plan','read_selection','fix_compile_error','get_status'].includes(name)
      default: return false
    }
  }
  const lib = {route,allows}
  if (typeof module !== 'undefined') module.exports = lib
  else window.VoiceIntent = lib
})()
