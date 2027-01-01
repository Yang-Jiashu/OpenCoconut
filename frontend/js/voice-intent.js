'use strict'
// Local recognition, typed requests and validated tool arguments share the
// same router. Never act on the assistant's spoken transcript.
;(() => {
  function number(word) {
    word = word.replace(/两/g,'二')
    if (/^\d{1,4}$/.test(word)) return Number(word)
    const digit = s => s ? '零一二三四五六七八九'.indexOf(s) : 0
    const parts = word.match(/^(?:([一二三四五六七八九])千)?(?:零?([一二三四五六七八九])百)?(?:零?([一二三四五六七八九]?)十)?零?([一二三四五六七八九])?$/)
    if (!parts) return 0
    const [,thousands,hundreds,tens,ones] = parts
    return digit(thousands)*1000 + digit(hundreds)*100 + (tens === '' ? 1 : digit(tens))*10 + digit(ones)
  }

  const ordinalWords = 'first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth'.split(' ')
  const cardinalWords = 'one two three four five six seven eight nine ten eleven twelve'.split(' ')
  const numeric = '[0-9零一二三四五六七八九十百千两]+'
  const ordinal = '(?:\\d+(?:st|nd|rd|th)|'+ordinalWords.join('|')+')'
  const cardinal = '(?:'+numeric+'|(?:'+cardinalWords.join('|')+')\\b)'
  // “图二” is a printed label. “第二张图” asks for reading order, which
  // can differ from figure numbering, particularly on a specified page.
  const references = {
    page:new RegExp('(?:第?\\s*('+numeric+')\\s*页|\\bpage\\s*('+cardinal+')|\\b('+ordinal+')\\s+page\\b)','gi'),
    figure:new RegExp('(?:图表?(?!一共)|\\bfig(?:ure)?\\.?)\\s*(?:no\\.?|#)?\\s*('+cardinal+')','gi'),
    ordinal:new RegExp('(?:第\\s*('+numeric+')\\s*[张幅副个]?\\s*(?:插?图(?!标|注|例|题)|图片|figure)|\\b('+ordinal+')\\s+(?:figure|image|chart|diagram|fig)\\b)','gi')
  }
  const combinedFigure = new RegExp('(?:图|fig(?:ure)?s?\\.?)\\s*'+numeric+'\\s*(?:[.\\-–、和到至]|and|to)\\s*'+numeric)
  const pickOrdinal = new RegExp('^(?:(?:就是|就选|就|选|是)?第\\s*('+numeric+')\\s*[张幅个](?:插?图片?)?|(?:the )?('+ordinal+')(?: (?:one|figure|image))?)[。.!！]?$')
  const pickLabel = new RegExp('^(?:图|fig(?:ure)?\\.?)\\s*('+cardinal+')[。.!！]?$')
  function reference(match) {
    const word = match.slice(1).find(Boolean)
    return ordinalWords.indexOf(word)+1 || cardinalWords.indexOf(word)+1 || number(word.replace(/(st|nd|rd|th)$/,''))
  }
  const regions = [
    ['top-left',/左上|(?:top|upper)[ -]?left/],['top-right',/右上|(?:top|upper)[ -]?right/],
    ['bottom-left',/左下|(?:bottom|lower)[ -]?left/],['bottom-right',/右下|(?:bottom|lower)[ -]?right/],
    ['left',/左[侧边半]|图左|\bleft\b/],['right',/右[侧边半]|图右|\bright\b/],
    ['top',/顶部|顶端|上半|页眉|\b(?:top|upper|header)\b/],
    ['bottom',/底部|底端|下半|页脚|\b(?:bottom|lower|footer)\b/],
    ['center',/中间|中央|中心|\b(?:middle|center|centre)\b/]
  ]
  const appearance = /logo|图标|图例|标志|徽标|商标|标识|曲线|箭头|坐标轴|[横纵xy]\s*(?:轴|坐标)|配色|颜色|形状|布局|排版|版面|版式|字体|字号|底色|背景色|\b(?:icon|legend|symbol|axis|axes|colou?rs?|layout|font|shape)\b/i
  const sourceWords = /代码|源码|源文件|(?:la)?tex\s*文件|图注定义|哪一?行|第几行|源位置|\b(?:source|code|definition)\b/i
  // "页的右上角" and "页上那张图的右上角" use different coordinate
  // systems. Do not parse the first character of 图标 as an illustration.
  function withinFigure(q) {
    const noun = /(?:插图|图[片像](?!文件)|图表|示意图|曲线图|流程图|配图|图(?=上|中|里|内|的|它|[左右]|[，,]|$)|(?:张|幅|个)图(?!标|例|案)|\b(?:figure|fig\.?|picture|illustration|plot|diagram|chart|image)\b)/.exec(q)
    if (!noun) return false
    // "页右上角的图片" addresses the page, "图片右上角" the image.
    const before = q.slice(0,noun.index)
    return !/页/.test(before) || !regions.some(([,pattern])=>pattern.test(before))
  }
  function figureAddress(q) {
    const figures = Array.from(q.matchAll(references.figure),reference)
    const ordinals = Array.from(q.matchAll(references.ordinal),reference)
    if (figures.length+ordinals.length>1 || combinedFigure.test(q) ||
        figures.includes(0) || ordinals.includes(0)) return null
    if (figures.length) return {figure:figures[0]}
    if (ordinals.length) return {ordinal:ordinals[0]}
    return withinFigure(q) ? {pageFigure:true} : {}
  }
  const edits = /修改|改成|改为|改一下|改掉|换成|替换|润色|重写|删除|移除|去掉|隐藏|拿掉|抹掉|去除|插入|添加|删掉|精简|翻译|修复|\b(?:rewrite|edit|change|replace|delete|remove|hide|insert|translate)\b/i

  // Extract a proposal, never permission to write. Keep the user's exact
  // spelling (including case-sensitive TeX labels) out of ASR normalization.
  const deletion = /删(?:除|掉|去|了)?|去掉|移除|\b(?:delete|remove)\b/i
  const replacement = /(?:修?改|更改|替换|换|变|重写|改写)(?:成|为)|\b(?:to|with)\s+/i
  const moreVerbs = /改(?!进|善|变|过|了|的)|编辑|修一?下|修正|调整|缩短|压缩|扩写|优化|简化|补充|加上|换掉|重排|变成|写(?:一[个段句篇]|个|段|成)|\b(?:fix|revise|polish|shorten|rephrase|update)\b/i
  const editVerb = new RegExp([edits.source,deletion.source,moreVerbs.source].join('|'),'i')
  const polite = /^(?:(?:请|麻烦|劳烦|你|您|能不能|能否|能|可以|可不可以|帮我|给我|我想让你|我想|我希望你|我需要你|(?:could|can|would) you\b|please\b)[，,\s]*)+/i
  const formulaOrdinal = new RegExp('第\\s*'+numeric+'\\s*(?:个|条|处)?\\s*(?:行间|独立|显示)?(?:公式|方程式?)')
  const pdfParagraph = new RegExp('(?:第?\\s*'+numeric+'\\s*页|本页|这页|这一页|当前页|首页)\\s*的?\\s*第\\s*'+numeric+'\\s*段')
  function editTarget(address) {
    const q = address.trim()
    if (/(?:PDF|预览).{0,6}(?:选区|选段|选中)|\bPDF selection\b/i.test(q)) return 'PDF选区'
    const paragraph = q.match(pdfParagraph)
    // A file-relative equation number must not stand in for a page-
    // relative equation. Likewise for captions, headings and the main title.
    if (/第.+[章节]|章节|(?:节|部分|图|表)的?标题|logo|图标|图注|表注|[图表]\s*[\d一二三四五六七八九十]+/i.test(q)) return null
    if (/页/.test(q) && (formulaOrdinal.test(q) || /(?:标题|题目)/.test(q) && !/(?:第[一1]页|首页)/.test(q))) return null
    if (paragraph) return paragraph[0].replace(/\s|的/g,'').replace('首页','第一页').replace('这一页','这页')
    const line = q.match(/[\w./-]+\.l?tex\s*[:：]\s*\d+|(?:[\w./-]+\.l?tex\s*的?)?第\s*[\d零一二两三四五六七八九十百千]+\s*行/i)
    if (line) return line[0]
    const label = q.match(/(?:eq|fig|tab|sec):[\w.-]+/i)
    if (label) return label[0]
    const formula = q.match(formulaOrdinal)
    if (formula) return formula[0].replace(/\s/g,'').replace(/([\d零一二两三四五六七八九十百千])(?=公式|方程)/,'$1个')
    if (/选区|选段|选中|这(?:一?段|句话|个公式|部分|里|一块)|当前(?:段落|公式)|\b(?:selection|selected|this paragraph)\b/i.test(q)) return '选区'
    if (/副标题|\bsubtitle\b/i.test(q)) return '副标题内容'
    if (/标题|题目|\btitle\b/i.test(q)) return /定义|命令|宏|\bdefinition\b/i.test(q) ? '标题定义' : '标题内容'
    if (/摘要|\babstract\b/i.test(q)) return '摘要内容'
    const field = q.match(/作者|日期|关键词|关键字/)
    if (field) return field[0]+'内容'
    return /页|章节|图|\.tex\b|第.+段/.test(q) ? null : ''
  }

  function editRequest(raw,hint = '') {
    if (typeof raw !== 'string' || !raw.trim() || raw.length > 600 || raw.includes('\0') || logo(raw)) return null
    let q = raw.trim().replace(/[。！？!?]+$/,'').trim().replace(polite,'')
      .replace(/[，,\s]*(?:可以吗|好吗|行吗|吗|吧|呢)$/,'').trim()
    // A polite request can end in a question mark. Advice, prohibitions,
    // history and review turns must never become a new editing proposal.
    const command = q.replace(/[“「"][^”」"]*[”」"]/g,'')
    if (!editVerb.test(command)) return null
    if (/别|不(?:要|用|准|想|需要|允许|是让|必|能|可|再|去|改|修|删|润色|翻译)|暂不|禁止|无需|无法|没(?:有)?(?:改|修|删)|撤销|回退|撤回|回滚|重做|确认|取消|放弃|\b(?:undo|redo|confirm|cancel|never|not|don['’]?t)\b/i.test(command) ||
        /怎么|如何|怎样|是否|什么|为何|哪[些个里]|建议|应该|需要|有必要|有没有|是不是|改过|改了|改动了|已经|修改(?:前|后|历史|记录|权限|功能|能力)|\b(?:how|why|what|should|suggest|advice|explain|describe)\b/i.test(command) ||
        /^(?:先|只|仅)?(?:问|解释|讲解|分析|告诉我|说说|讲讲|了解|知道|检查|我来|能讲解)|^(?:修改|编辑|改)(?:功能|能力|权限)?$/.test(q)) return null
    // A leading "look at ..." supplies a fallback address, not the verb
    // passed to the coding agent. Never turn a list into a single edit.
    const look = /^(?:先)?(?:看(?:一下|看|下)?|查看|定位到?|找到|打开|翻到)\s*(.{1,100}?)(?:[，,]\s*(?:然后|并|再)?|然后|并|再)\s*(?:再|帮我)?/.exec(q)
    if (look) q = q.slice(look[0].length).trim().replace(polite,'')
    const verb = editVerb.exec(q)
    if (!verb) return null
    const before = q.slice(0,verb.index).trim().replace(/^(?:先|再|直接|只|仅|继续|重新|现在)+/,'')
    if (before && !/^(?:把|将|在|eq:|fig:)/i.test(before) &&
        !/(?:标题|题目|摘要|公式|方程|平方|立方|作者|关键词|选区|选段|段|句|行|页|部分|它|这里|这个)(?:帮我|给我|再|请|直接|只)?$/.test(before)) return null
    const address = q.split(replacement,1)[0]
    const multiple = /(?:然后|并且|接着|再|[，,；;])\s*(?:把|将|改|修|润色|重写|删|翻译|精简|调整)/.test(q.slice(verb.index)) ||
      /(?:然后|并且|接着|再|[，,；;])\s*(?:标题|摘要|作者|关键词|第.+公式).{0,8}(?:改|修|润色|重写|删|翻译|精简|调整)/.test(q.slice(verb.index)) ||
      /(?:标题|摘要|公式|作者|关键词)(?:和|及|、|与)(?:标题|摘要|第|公式|作者|关键词)/.test(address)
    const fallback = typeof hint === 'string' && hint.trim().length <= 120 && !hint.includes('\0') ? hint.trim() : ''
    // An explicit but unsupported address cannot inherit an old selection.
    let target = editTarget(address)
    if (target === '' && look) target = editTarget(look[1])
    if (target === '') target = /^(?:(?:论文|文章|报告)?的?(?:主?标题|题目)|(?:paper |main )?title)$/i.test(fallback)
      ? '标题内容' : fallback
    if (!target || multiple) target = ''
    // Removing a word *within* a title is an edit, not a title deletion.
    const object = q.replace(deletion,'').replace(/^(?:把|将|整个|论文|文章|的|\s)+/,'').trim()
    const remove = deletion.test(q) && !multiple &&
      /^(?:主?标题(?:的?定义)?|题目|摘要|选区|选段|这段|PDF选区|title|selection)?$/i.test(object)
    return {target,instruction:remove ? '删除' : q}
  }

  // Normalize script variants. Phonetic repairs below are for reading only.
  const glyphs = {圖:'图',頁:'页',標:'标',誌:'志',註:'注',張:'张',幾:'几',個:'个',這:'这',號:'号',
    節:'节',論:'论',講:'讲',說:'说',總:'总',結:'结',預:'预',訓:'训',練:'练',數:'数',據:'据',樣:'样',
    兩:'两',軸:'轴',線:'线',當:'当',對:'对',應:'应',們:'们',側:'侧',裡:'里',裏:'里',寫:'写',麼:'么',處:'处',請:'请',問:'问',
    幫:'帮',發:'发',傳:'传',僅:'仅',機:'机',別:'别',後:'后',刪:'删',麥:'麦',邁:'迈',識:'识',譯:'译',編:'编',隱:'隐',該:'该',將:'将',轉:'转',開:'开',換:'换',確:'确'}
  // Only a short asset stem reaches the local recognizer. Never put a
  // project path, TeX source or provider-generated instruction into its prompt.
  function logoTerms(files) {
    const terms = new Set()
    for (const path of files || []) {
      const match = /^(?:([a-z][a-z0-9]{1,19})[-_]logo|logo[-_]([a-z][a-z0-9]{1,19}))\.(?:pdf|png|jpe?g|eps)$/i.exec(path.split('/').pop())
      if (!match) continue
      const word = match[1] || match[2]
      if (/^(?:delete|remove|cancel|keep|confirm|undo|redo|logo|discard|apply|stop|ignore|end)$/i.test(word)) continue
      terms.add(word[0].toUpperCase()+word.slice(1))
      if (terms.size===3) break
    }
    return [...terms]
  }
  // Keep a document-relative ordinal separate from PDF page and figure
  // numbers. Do this before generic page navigation strips the object.
  function follow(question,prior) {
    if (!prior) return
    const memory = typeof module !== 'undefined' && module.exports ?
      require('./document-objects') : window.DocumentObjects
    return memory.follow(question,prior)
  }
  function documentQuery(question,hint = '') {
    if (typeof question !== 'string' || !question.trim() || question.length > 600) return null
    const parser = typeof module !== 'undefined' && module.exports ?
      require('./voice-document-query') : window.VoiceDocumentQuery
    const object = hint ? parser.parseParts(hint,question) : parser.parse(question)
    if (!object) return null
    const target = {ask:'document',document:object}
    if (object.error) target.error = object.error
    if (object.page) target.page = object.page
    if (object.currentPage) target.currentPage = true
    return {kind:'visual',question,target,noImage:true}
  }

  function heard(raw,previous,prior) {
    if (typeof raw === 'string' && raw.length <= 600) {
      const normalized = raw.replace(/[\u3400-\u9fff]/g,c=>glyphs[c] || c)
        .replace(/^刊(?=第[一二三四五六七八九十百千零两0-9]+页[。.!！?？\s]*$)/,'看')
        .replace(/(第[一二三四五六七八九十百千零两0-9]+)[耶诶](?=[。.!！?？\s]*$)/,'$1页')
        .replace(/(哪一?|第几)夜/g,'$1页')
        .replace(/(第[一二三四五六七八九十0-9]+)章[譜谱](?=在(?:哪一?页|第几页|哪里)|的?图注)/,'$1张图')
        .replace(/^(请问|请看|看一下)?[突途涂土徒](?=[一二三四五六七八九十0-9]+.{0,8}(?:左|右|图标|图例|图注|哪一?页|第几页))/,'$1图')
        .replace(/(第[一二三四五六七八九十百千零两0-9]+)[月也耶业](?=的?第[一二三四五六七八九十百千零两0-9]+[个张幅]?[图表])/g,'$1页')
        .replace(/图柱(?=是什么|写了什么|怎么写|[?？。]|$)/,'图注')
      // A month is only a page homophone for an isolated navigation command.
      if (/^(?:请)?(?:定位到|跳转到|翻到|切换到)第[一二三四五六七八九十百千零两0-9]+月[。.!]?$/.test(normalized))
        return route(normalized.replace('月','页'),previous,prior)
      if (normalized !== raw) {
        const intent = route(normalized,previous,prior)
        if (intent.kind === 'visual' || intent.kind === 'question' &&
            (coordinate(intent.target) || ['全文','本节'].includes(intent.target))) return intent
      }
    }
    return route(raw,previous,prior)
  }

  // An explicit local-only request overrides the call's optional image
  // provider. It must survive punctuation, polite wording and follow-ups.
  function noImage(q) {
    return /(?:别|禁止|无需|不)[^，。！？,.!?]{0,14}(?:[发传](?:这张|原|任何|页面|那张)?图|发送|[发传][给出到]|上传|共享|分享|截取|截图|截屏|看图|用图|视觉模型)/.test(q) ||
      /(?:只|仅)(?:看|查|读|用)(?:pdf\s*)?(?:源码|代码|文字|图注|原文|正文)|(?:只|仅)(?:在|限)(?:本机|本地)/i.test(q) ||
      /\b(?:don['’]?t|do not|never)\s+(?:send|upload|share|use|screenshot|capture)\b|\b(?:local|text|source) only\b/i.test(q)
  }
  const jump = '(?:定位到?|跳转到|跳到|翻到|转到|打开|显示|切换到|切到|到)'
  const jumpOnly = new RegExp('^(?:首先|先)?(?:'+jump+'(?:一下)?)?(?:pdf)?第?('+numeric+')页$')
  const jumpPrefix = new RegExp('^(?:首先|先)?'+jump+'(?:一下)?(?:pdf)?(第?'+numeric+'页)[,、。;]*(?:然后|接着|并且|并|再)?(?:再)?')
  function navigation(raw) {
    if (typeof raw !== 'string' || raw.length > 120) return
    const simple = raw.replace(/[\u3400-\u9fff]/g,c=>glyphs[c] || c)
    const m = visualQuery(simple).replace(polite,'').replace(/\s+/g,'').replace(/[。.!]+$/,'').match(jumpOnly)
    if (m && number(m[1])) return number(m[1])
  }

  // A tool can split a single spoken address between target and instruction.
  // Do not drop a page constraint or count an identical address twice.
  function logoParts(hint,raw) {
    if (!hint || !raw || typeof hint !== 'string' || typeof raw !== 'string') return raw
    const q = normalized(raw), h = normalized(hint)
    if (q.length>600 || h.length>600) return hint+' '+raw
    if (q.includes(h) || /^(?:当前位置|当前|选区|这里|当前页|这页|本页|pdf|selection)$/.test(h)) return raw
    if (!/logo|[标標][志誌识識]|徽标|商标|图标/.test(q+h)) return raw
    const page = navigation(h)
    const pages = [...visualQuery(q).matchAll(references.page)]
    if (page && pages.length && pages.every(m=>reference(m) === page)) return raw
    if (page) return '定位到第'+page+'页，'+raw
    // A complete instruction can repeat a shorter mark name or location.
    if (q.replace(/\s/g,'').includes(h.replace(/\s/g,''))) return raw
    // A provider can repeat the same address in numerals and in words.
    // Only remove identical constraints from a simple, noun-only target.
    const mark = /^((?:第?[零一二三四五六七八九十百千两0-9]+页)?)(?:的)?([左右][上下]角)?(?:的)?([a-z][a-z0-9]{1,29}?)?(?:的)?(?:标志|徽标|商标|标识|图标|logo)?$/.exec(h.replace(/\s/g,''))
    if (mark) {
      const [,sheet,corner,token] = mark
      const brand = token === 'logo' ? '' : token
      if (sheet && pages.some(m=>reference(m)!==navigation(sheet)) ||
          corner && regions.slice(0,4).some(([,re])=>re.test(q) && !re.test(corner)))
        return hint+' '+raw
      const words = q.match(/[a-z][a-z0-9]*/g) || []
      if (brand && words.some(x=>x!==brand && x!==brand+'logo' && !['logo','pdf'].includes(x)))
        return hint+' 和 '+raw
      const rest = (pages.length ? '' : sheet)+(corner && !q.includes(corner) ? corner : '')+
        (brand && !words.includes(brand) && !words.includes(brand+'logo') ? brand : '')
      return rest+(/logo|标志|徽标|商标|标识|图标/.test(q) ? '' : '标志')+' '+raw
    }
    return hint+' '+raw
  }
  // A normal visual context (e.g. a previous figure) cannot authorize an
  // edit. Only the live viewer can resolve an explicit “that logo” request.
  function logo(raw, deletion = false, resolveMark, resolveCorrection) {
    if (typeof raw !== 'string') return null
    let q = normalized(raw.replace(/[\u3400-\u9fff]/g,c=>glyphs[c] || c)).replace(/首页|封面页?/g,'第一页')
    // The second utterance may begin with "then" after a separate jump.
    q = q.replace(/^(?:然后|接着)[,\s]*(?=(?:请|帮我|把|将|删|去掉|移除|隐藏))/,'')
    // Compiling is already part of an accepted edit. Never treat a tail
    // like “然后重新编译” as permission to apply, or strip any other action.
    q = q.replace(/\s*[,。;]?\s*(?:之?后|然后|并且|接着|并|再|让它)\s*[,。]?\s*(?:再)?(?:重新)?编译(?:一下)?[。.!]*$/,'')
    const command = q.replace(/\s/g,'').replace(/[。.!]+$/,'').replace(/^(?:请|麻烦)?(?:帮我|给我)?(?:把|将)?/,'')
    const verb = /^(?:删[掉除了]?|去掉|隐藏|移除|去除)|(?:给我|给|帮我)?(?:删[掉除了]?|去掉|隐藏|移除|去除)$/
    const object = command.replace(verb,'')
    if (resolveMark && q.length<=120 && (object!==command || deletion && object) &&
        (object || /^(?:删除|删掉|去掉|隐藏|移除|去除)$/.test(command)) &&
        /^(?:(?:刚才|刚刚)(?:你?说的|提到的|的)?)?(?:(?:这个|那个)(?:标志|logo|徽标|商标|标识|图标)?|它|标志)?$/.test(object) &&
        (object!=='标志' || /刚才|刚刚/.test(command))) {
      const mark = resolveMark()
      if (mark) return mark
      if (/标志|logo|徽标|商标|标识|图标/.test(object))
        return {error:'上个标志的位置或品牌未能核实，请再指定页码和页角。'}
    }
    // Accept only a navigation prefix followed by one ordinary logo edit.
    // All other conjunctions, conflicts and approvals still go through the
    // single-object checks below.
    const compact = q.replace(polite,'').replace(/\s/g,'')
    const jumpTo = compact.match(jumpPrefix)
    if (jumpTo && /删|移除|去掉|隐藏|拿掉|抹掉|去除/.test(compact.slice(jumpTo[0].length))) {
      const rest = compact.slice(jumpTo[0].length)
      if (!/^(?:再|请|帮我|给我|把|将|直接|顺便|删|移除|去掉|隐藏|拿掉|抹掉|去除)/.test(rest) ||
          /(?:标题|摘要|修改|替换|翻到|定位|讲解|改写|解释|添加|插入|编译|回退|确认)/.test(rest))
        return /logo|标志|徽标|商标|标识|图标/.test(rest) ? {error:'请只指定一个待移除的标志。'} : null
      q = jumpTo[1]+rest
    }
    // “对，删掉左上角那个” is a new location request, not approval.
    const correction = /^(?:对(?:的)?,?)?(?:请)?(?:帮我)?(?:把)?(删掉|删除|去掉|移除|隐藏)?([左右][上下])角的?那个(标志|logo|徽标|图标)?(删掉|删除|去掉|移除|隐藏)?[。.!]?$/.exec(q.replace(/\s+/g,''))
    if (correction && (deletion || correction[1] || correction[4])) {
      const region = regions.find(([,pattern])=>pattern.test(correction[2]))[0]
      const prior = resolveCorrection?.(region)
      if (prior) return prior
      if (!correction[3] || /^对/.test(q))
        return {error:'请重新指定标志的页码、页角和品牌。'}
    }
    if (!/logo|标志|徽标|商标|标识|图标/.test(q)) return null
    if (!deletion && !/删|移除|去掉|隐藏|拿掉|抹掉|去除|\b(?:remove|hide|delete)\b/.test(q)) return null
    const refused = {error:'请单独指定一页的一个标志，例如“去掉第一页左上角的 Meta logo”。'}
    if (noImage(q) || /不|别|取消|保留|所有|每页|全文|替换|改成|文件|什么|怎么|能否|[?？吗]|(?:\.pdf|\.tex|\.cls|\.sty)\b|\b(?:don['’]?t|not|never|keep|all|every|instead|replace|how)\b/.test(q) ||
        /[上下哪那另]一?页|最后一页|和|以及|还有|然后|确认|回退|标题|摘要|修改|改写|插入|编译|\b(?:and|next|previous|last)\b/.test(q))
      return refused
    // Only treat a phonetic spelling as a brand when it qualifies a mark.
    // It remains a constraint on visual evidence, never evidence by itself.
    const text = q.replace(/首页|封面页?/g,'第一页').replace(/这一页/g,'这页')
      .replace(/(?:麦塔|迈塔|梅塔|麦达)(?=\s*的?\s*(?:这个|那个)?\s*(?:logo|标志|徽标|商标|标识|图标))/g,'meta')
    const pages = [...text.matchAll(references.page)]
    const address = figureAddress(text)
    if (!address) return refused
    // A bare page corner refers to the visible PDF, never a previous
    // answer, the desktop, a figure or an unparsed page expression.
    const implicit = !pages.length && !Object.keys(address).length &&
      !/页|第|桌面|窗口|屏幕|电脑|应用|浏览器|图片|插图|图里|图上|图中|\b(?:pages?|desktop|window|screen|app)\b/.test(text)
    const here = implicit || /本页|这页|当前页|\b(?:this|current) page\b/.test(text)
    const corners = regions.slice(0,4).filter(([,pattern])=>pattern.test(text))
    if (pages.length + Number(here) !== 1 || corners.length > 1 ||
        /[一二三四五六七八九十0-9]\s*(?:和|、|到|至|[-–])\s*第?[一二三四五六七八九十0-9]/.test(text)) return refused
    const page = here ? null : reference(pages[0])
    if (!here && !page) return refused
    const other = text.replace(references.page,' ').replace(references.figure,' ')
      .replace(references.ordinal,' ').replace(corners[0]?.[1] || /^$/,' ')
    const words = (other.match(/[a-z][a-z0-9]*/g) || []).filter(word =>
      !/^(?:the|a|on|of|in|at|from|corner|logo|this|current|page|pdf|please|remove|delete|hide|only|figure|image|picture|chart|diagram|inside)$/.test(word))
    // Speech recognition may join a brand to the trailing word "logo".
    // Preserve the brand for visual verification and reject competing marks.
    if (words.length > 2 || words.length === 2 && words[0].endsWith('logo')) return refused
    if (words.length) words[words.length-1] = words[words.length-1].replace(/(.)logo$/,'$1')
    const brand = words.join('')
    if (corners.length && !brand && !Object.keys(address).length) {
      // Unknown brands or other Chinese modifiers cannot silently become
      // a request to remove whichever mark occupies this corner.
      const remainder = other.replace(/请|麻烦|帮我|给我|把|将|删除|删[掉了]?|去掉|移除|隐藏|拿掉|抹掉|去除|标志|徽标|商标|标识|图标|这个|那个|角|的|上方|方|本页|这页|当前页|直接|一下|先|再|给|在|上/g,'')
      if (/[\u3400-\u9fff]/.test(remainder)) return refused
    }
    if (!corners.length) {
      // A page-wide search requires an explicit brand. Never silently widen
      // a spatial, figure-relative or multiple-object command to a whole page.
      if (!brand || Object.keys(address).length || !/^[a-z][a-z0-9]{1,29}$/.test(brand) ||
          /左|右|上方|下方|上面|下面|顶部|底部|中间|中央|页眉|页脚|边缘|角落|第|表格|桌面|窗口|屏幕|电脑|应用|浏览器|标题|摘要|正文|插图|多个|两个|全部|再删|并删|、|\\|\b(?:top|bottom|upper|lower|left|right|center|middle|header|footer|desktop|window|screen)\b/.test(other) ||
          /[上下]半|页[顶底]|[上下]边|[上下]侧|[上下]端|[上下面]部/.test(text) ||
          (q.match(/删|移除|去掉|隐藏|拿掉|抹掉|去除|\b(?:remove|hide|delete)\b/g)||[]).length>1)
        return refused
      return {page,brand}
    }
    return {page,...address,region:corners[0][0],brand}
  }
  // Only decide whether to ask a follow-up. Punctuation and garbled
  // verbs cannot grant an edit or change a previously verified address.
  function unclearLogo(text,page,region,brand) {
    if (typeof text !== 'string' || text.length > 100 || !page || !region || !brand) return false
    const phrase = normalized(text.replace(/[\u3400-\u9fff]/g,c=>glyphs[c] || c))
      .replace(/[,、。.!\s]/g,'')
    if (/不|别|取消|保留|[?吗]|确认|放弃|什么|哪|怎么|颜色|大小|解释|修改|换成|回退/.test(phrase)) return false
    const match = /^(.+[左右][上下]角.{0,30}(?:标志|徽标|标识|图标|logo))[\u3400-\u9fff]{1,4}$/.exec(phrase)
    if (!match) return false
    const address = logo(match[1],true)
    return !!(address && address.page === page && address.region === region && address.brand === brand &&
      !address.figure && !address.ordinal && !address.pageFigure)
  }
  function normalized(raw) {
    return raw.normalize('NFKC').trim().toLowerCase()
      .replace(/([\u3400-\u9fff])\s+(?=[\u3400-\u9fff])/g,'$1')
      .replace(/([哪这那上下每另])一页/g,'$1页') // 哪一页 and 这一页 must never imply page 1.
  }
  const here = /本页|这个?页|当前页|\b(?:this|current) page\b/
  function visualQuery(raw) {
    // The 图 in “截图” is a capture verb, not an illustration on this page.
    return normalized(raw).replace(/首页|封面页?/g,'第一页')
      .replace(/截(?:一?张|个|一?下|取一张)?图|屏幕截图/g,'截屏')
  }
  // Resolve a visual overview before text extraction. Keep questions about
  // a specific paragraph, figure, corner or a simple page jump out of it.
  function pageView(q) {
    const pages = Array.from(q.matchAll(references.page),reference)
    if (pages.length > 1 || pages.includes(0)) return false
    const cmd = q.replace(references.page,'页').replace(here,'页')
      .replace(/[。.!?，,\s]+/g,'')
      .replace(/^(?:麻烦|请问|请|你|帮我|给我|帮忙|能否|能不能|能|可以|我想|please)+/,'')
      .replace(/(?:吗|吧|呢|好吗|可以吗)$/,'')
      .replace(/(?:这篇论文|这份报告|论文|文档|pdf)(?:的)?/,'')
      .replace(/(截屏)(?:并|再|然后)?(?:告诉我|读出|念出|说出)(?:论文的?)?标题(?:是什么)?$/,'$1')
      .replace(/发?给我(?:看看?)?$/,'')
    if (!pages.length && !here.test(q)) return /^(?:截屏(?:一下)?|(?:takea)?screenshot)$/.test(cmd)
    const overview = cmd.replace(/^(?:在|从|看一?看|看一?下|看到|看见|描述一下|描述|说说|告诉我|这个|把|现在)/,'')
      .replace(/^页面?(?:上面?|里|中|的)?(?:你|给我)?(?:能|可以)?/,'')
    const visualQuestion = /^(?:看(?:到|见)了?(?:些|点)?什么|都?有些?什么(?:东西)?|有哪些东西|看起来怎么样|看起来像什么|是?什么样子?的?|长(?:什么|啥)样子?|看一下)$/
    return /^(?:看(?:一?看|一?下|一眼|到|见)?|查看(?:一下)?|描述(?:一下)?)页(?:的?(?:画面|样子|截屏))?$/.test(cmd) ||
      visualQuestion.test(overview) ||
      /^(?:what(?:can|do|did)yousee|whatisvisible|whatis)(?:on|in)(?:the)?页$/.test(cmd) ||
      /^whatdoes(?:the)?页looklike$/.test(cmd) ||
      /^(?:把|将|给|为)?(?:页的?(?:截屏|截取|截一下|截下|截下来)|(?:截屏|截取|截下|截)(?:一下)?页)$/.test(cmd) ||
      /^(?:lookat|inspect|screenshot|takeascreenshotof|capture)(?:the)?页$/.test(cmd)
  }
  function pageViewRequested(question) {
    if (typeof question !== 'string' || question.length > 600) return false
    const q = visualQuery(question)
    return !noImage(q) && pageView(q)
  }
  // A question about a page's appearance is itself a request to inspect
  // that page. This never promotes a crop, a selection or an ambiguous
  // figure to a full page. Sharing permission is checked by the caller.
  function inspectPage(intent) {
    const t = intent?.target, question = intent?.question
    if (!t || t.ask !== 'visual' || t.error || !t.page && !t.currentPage || t.region || t.selection ||
        t.paragraph || t.figure || t.ordinal || t.pageFigure || intent.noImage ||
        typeof question !== 'string' || question.length > 600) return false
    const q = visualQuery(question)
    if (noImage(q) || sourceWords.test(q) || edits.test(q) || editRequest(question) ||
        /选区|选中|第.{1,5}段|第.{1,5}行|[上下]一页|[多两几]页|全文|整篇|所有页|屏幕|桌面/.test(q) ||
        [...q.matchAll(references.page)].length > 1) return false
    if (t.scan) {
      // An image-only PDF needs vision to summarize a whole page. A failed
      // keyword search or an unreadable passage does not grant this scope.
      const cmd = q.replace(references.page,'页').replace(here,'页').replace(/[。.!?，,\s]+/g,'')
      return /^(?:请|你|帮我|给我|麻烦)*(?:(?:概括|总结|解读|介绍|讲讲|讲解)(?:一下)?页(?:的?(?:主要)?内容)?|页(?:主要)?(?:讲|说|写|介绍)了?(?:什么|啥)|页的?(?:主要)?内容是什么)$/.test(cmd)
    }
    return pageView(q) || appearance.test(q) || /画面|表格|\btable\b/.test(q)
  }
  const tableOrder = new RegExp('(?:第\\s*('+numeric+')\\s*[张个份]?\\s*表(?:格)?(?!现|达|述|明)|\\b('+ordinal+')\\s+table\\b)','gi')
  function pageObjects(query) {
    const objects = []
    for (const [kind,re] of [['figure',references.ordinal],['table',tableOrder]]) {
      for (const hit of query.matchAll(re))
        objects.push({kind,ordinal:reference(hit),at:hit.index})
    }
    return objects.sort((a,b)=>a.at-b.at).map(({kind,ordinal})=>({kind,ordinal}))
  }
  // A printed label (图 7) is document-wide. An ordinal after an explicit
  // PDF jump refers to that page until the user moves or changes editions.
  function pageRequest(q,prior,target) {
    let items = pageObjects(q)
    const explicit = items.length > 0
    if (!items.length && prior?.items?.length &&
        /^(?:那|再看|换成|换到|那么|还有)?第?[\d零一二三四五六七八九十百千两]+页(?:呢|的呢|怎么样)?[。?!]*$/.test(q))
      items = prior.items
    if (!items.length && prior?.items?.length===1 && prior.items[0].kind==='table' &&
        /^(?:那|刚才)?(?:它|这个表|这张表|该表|表中|表里|其中)/.test(q) && !target.page)
      items = prior.items
    if (!items.length || /全文|整篇|全篇|整份|文中|文档中|这篇论文|第几页|哪页|[上下]一?页|最后一页|(?:whole|entire) (?:paper|document)/.test(q)) return
    if (!target.page && !here.test(q) && prior?.page && (prior.navigated || prior.items || prior.prose && !prior.selection))
      target.page = prior.page
    const hasTable = items.some(it=>it.kind==='table')
    if (!hasTable && items.length===1 && explicit) return
    if (!target.page && !here.test(q) && !hasTable) return
    if (target.figure || sourceWords.test(q) || /图注定义|素材|图片路径|引用|\\(?:ref|label)/.test(q)) return
    if (appearance.test(q) || regions.some(([,re])=>re.test(q))) {
      if (items.length>1 || hasTable) return {error:'请单独指定图表和要查看的区域。'}
      return
    }
    if (!items.every(x=>x.ordinal>0) || items.length>8) return {error:'请指定有效的页内图表顺序，每次最多 8 个。'}
    if (!target.page && !here.test(q) && /第.{0,10}页|[哪那另]页/.test(q)) return {error:'请明确指定一页 PDF。'}
    const place = target.page ? {page:target.page} : {currentPage:true}
    return {ask:'items',...place,items}
  }
  function visual(raw,prior,allowCurrent = false) {
    if (typeof raw !== 'string' || !raw.trim() || raw.length > 600) return null
    const q = visualQuery(raw)
    // Named paths, labels and edits retain their own routing and review.
    if (/^(?:(?:请|麻烦)(?:你|帮我)?|帮我|please )?(?:别|先别|不用|不要|停止|取消|stop\b)/.test(q) && !noImage(q) ||
        /\\(?:label|ref|caption|includegraphics)|\.(?:tex|pdf|png|jpg|svg)\b|fig:[\w-]/.test(q) ||
        edits.test(q) || editRequest(raw)) return null
    const target = {ask:'visual'}
    const result = {kind:'visual',question:raw.trim(),target}
    if (noImage(q)) result.noImage = true
    const clarify = error => ({...result,target:{ask:target.ask,error}})
    for (const [field,pattern] of Object.entries(references)) {
      const values = new Set(Array.from(q.matchAll(pattern),reference))
      if (values.size > 1) {
        if (field === 'ordinal' && !target.figure) {
          const batch = pageRequest(q,prior,target)
          if (batch) return {...result,target:batch}
        }
        return clarify('请一次指定一张图或一页 PDF。')
      }
      if (values.size) target[field] = [...values][0]
      if (target[field] === 0) return clarify('请指定有效的图号或页码。')
    }
    const group = pageRequest(q,prior,target)
    if (group) return {...result,target:group}
    // Keep the scope of a local screenshot request even if a previous
    // question concerned an unrelated figure. The refusal remains binding.
    const view = result.noImage ? q.replace(/(?:只|仅)(?:在|限)(?:本机|本地)|(?:不要?|别|禁止)(?:发图|(?:发送|上传|共享|分享)(?:图片?)?)/g,'') : q
    if (pageView(view)) {
      if (!target.page) target.currentPage = true
      return result
    }
    const source = sourceWords.test(q)
    const asset = /图片?文件|哪[个张幅]文件|文件(?:名|在哪)|路径|素材|原图|图源|includegraphics|\b(?:asset|image file|file name|filename|path)\b/.test(q)
    const refs = /引用|提[到及].{0,4}图|正文.{0,8}(?:提到|解释|描述|讨论)|\b(?:cited?|refer(?:s|enced?)?|mentions?)\b/.test(q)
    const pointing = /[那这该](?:一?[个张幅副])?图(?!标|例|注)|(?:刚才|前面)的?图|图[中里上]|(?:this|that|the) (?:figure|image|chart|diagram)\b/.test(q)
    const caption = /图注|图题|图的标题|caption\b/.test(q) ||
      (target.figure || target.ordinal || pointing || (prior?.figure || prior?.ordinal) && /它的|its\b/.test(q)) && /标题|title\b/.test(q)
    const captionText = /(?:图注|图题|caption\b).{0,16}(?:里|中|提到|提及|写|包含|mention|say|contain)|(?:mention|say|contain).{0,18}caption\b/.test(q)
    const above = /上方|(?:上面|前面|之前).{0,8}(?:段[落话]?|文字|那行|句子|正文|说了|写了|写的|写着)|\babove\b/.test(q)
    const detail = appearance.test(q) || !result.noImage && /截屏|screenshot/.test(q)
    const corners = regions.slice(0,4).filter(([,pattern])=>pattern.test(q))
    if (corners.length > 1) return clarify('请一次指定一个角落。')
    const region = regions.find(([,pattern]) => pattern.test(q))?.[0]
    const pageQuestion = /哪[个]?页|第几页|在几页|在哪[里儿]|在哪(?:呢|啊|呀)?[?。!]*$|页码|(?:what|which) page\b|\bwhere (?:is|can i find)\b/.test(q)
    const currentPage = here.test(q) ||
      allowCurrent && !prior && !target.figure && !target.ordinal && !target.page && !pageQuestion && (detail || !!region) &&
      !/它|刚才|刚刚|那张|上图|页|第|另[一张幅个]|[上下]一?张|全文|全篇|整篇|公式|方程|\b(?:it|its|that|page|formula|equation|next|previous)\b/.test(q)
    if (!target.figure && !target.ordinal && (target.page || currentPage) &&
        (withinFigure(q) || caption && !detail && !region)) target.pageFigure = true
    const hasFigure = target.figure || target.ordinal || target.pageFigure
    const paragraph = q.match(new RegExp('第\\s*('+numeric+')\\s*段|\\bparagraph\\s+(\\d+)'))
    if (prior?.prose && !target.page && !currentPage && !hasFigure && !detail && !region && !pointing &&
        !caption && !pageQuestion && /^(?:那|它|所以|刚才|what about|how about|why )/.test(q) &&
        !/论文|全文|整篇|第.+[章节段]|选区|当前位置|全篇|公式|section|paper\b/.test(q)) {
      target.page = prior.page
      if (prior.paragraph) target.paragraph = prior.paragraph
      target.ask = 'text'
      target.followup = true
      target.query = q.replace(/^(?:那|它|所以|刚才|what about|how about)\s*/,'')
      return result
    }
    const followText = q.replace(/^(?:请问|麻烦|请|帮我|你能不能|请帮我|打开|定位到?|跳到|转到|找到|please\b|open\b|locate\b|go to\b|[,，\s])+/,'')
    const sourceBack = (prior?.figure || prior?.ordinal) && (source || asset || refs) &&
      /^(?:那|它|这个图|这张图|该图|对应|哪|what|where|which|its)/.test(followText) && !/公式|表格|章节|当前|全文|整篇|论文/.test(q)
    const referenceBack = sourceBack || prior && (above || /上图|那张|上面.{0,8}(?:对应|写的|信息|内容)|它.{0,5}(?:表示|代表|说明|画了|展示|指什么|什么意思|颜色|形状)|what does it (?:show|mean|depict)|what colou?r is it/.test(q))
    if (target.figure && target.ordinal || combinedFigure.test(q))
      return clarify('请一次指定一个完整的图号。')
    if (/(?:第几|哪一?)[张幅个]图(?!标|例|注|片文件|文件)/.test(q) && !hasFigure && !target.page)
      return clarify('请指定图号或页码。')
    if (!hasFigure && !target.page && !currentPage && !pointing && !detail &&
        !(prior && (caption || pageQuestion || region || referenceBack))) return null
    if (!hasFigure && !pointing && !detail) {
      if (!target.page && !currentPage && /公式|方程|章节|这一?节|摘要|引言|参考文献|\b(?:formula|equation|section)\b/.test(q)) return null
      if (!target.page && !currentPage && /论文|文章|\bpaper\b/.test(q)) return null
      if (/^(?:定位到?|找到|查找|locate |find )(?:图注|caption)$/.test(q)) return null
    }
    const figureRequest = hasFigure || pointing || sourceBack
    if (figureRequest && source) target.ask = 'source'
    else if (figureRequest && asset) target.ask = 'asset'
    else if (caption && captionText && !region) target.ask = 'caption'
    else if (figureRequest && refs && !detail && !region && !above) target.ask = 'references'
    else if (pageQuestion && !detail && (hasFigure || pointing || prior)) target.ask = 'page'
    else if (caption && !detail) target.ask = 'caption'
    else if (above && !detail && !region && (hasFigure || pointing || prior)) target.ask = 'above'
    else if (!detail && !region && /定位|找到|跳到|打开|翻到|转到|显示(?!了|的|出)|查找|\b(?:locate|find|show|go to)\b/.test(q) &&
        !/解释|介绍|分析|讲|什么|哪些|含义|告诉我|\b(?:what|why|explain|describe)\b/.test(q)) target.ask = 'locate'
    else if ((hasFigure || pointing || prior?.figure && referenceBack) && !detail && !region && !above &&
        !/画面|图片中|图[中里内]|颜色|形状|图案|标记|子图|[（(][a-z][)）]|\b(?:colou?r|shape|pixel)\b/.test(q) &&
        !/下方|下面/.test(q) && (hasFigure || !prior?.region || !/上面/.test(q))) target.ask = 'explain'
    // A region qualifies a visual observation even when its verb is
    // "locate". Do not reduce a corner request to a caption lookup.
    if (region && !source && !asset && !refs) {
      target.ask = 'visual'
      target.region = region
    }
    if (!hasFigure && !detail && !region && !pointing && target.ask === 'visual' &&
        (target.page || currentPage) && !/画面|图片|插图|图像|截图|图表|表格|image|picture|table\b/.test(q)) {
      target.ask = 'text'
      target.query = q.replace(references.page,' ').replace(/本页|这个?页|当前页|\b(?:this|current) page\b|pdf/gi,' ').replace(/^[,\s]+/,'').trim()
      if (paragraph) {
        target.paragraph = number(paragraph[1] || paragraph[2])
        target.query = target.query.replace(paragraph[0],'').trim()
      }
    }
    if (currentPage && !target.page) target.currentPage = true
    if (hasFigure || target.page || currentPage) return result
    // An unparsed number may be a different figure or page. Never silently
    // inherit the last crop in that case, even if a corner was recognized.
    if (prior && /[0-9二三四五六七八九十百千]|第[一两]|另[一张幅个]|下一?张|上一?张/.test(q))
      return clarify('没有听清新的图号或页码，请说“图二”或“第三页右上角”。')
    if (pageQuestion && detail || /[上下]页/.test(q))
      return clarify('请先指定要检查的页码或图号。')
    if (!prior || !prior.page && !prior.figure && !prior.ordinal)
      return clarify('请先指定图号或页码，例如“图一”或“第二页右上角”。')
    target.followup = true
    if (prior.page) target.page = prior.page
    if (prior.figure) target.figure = prior.figure
    else if (prior.ordinal) target.ordinal = prior.ordinal
    else if (prior.pageFigure || prior.pendingFigure || prior.page && withinFigure(q)) target.pageFigure = true
    if (!target.region && prior.region && target.ask === 'visual' && !pointing) target.region = prior.region
    return result
  }

  const sectionNumber = new RegExp('(?:第\\s*('+numeric+'(?:[.．]'+numeric+'){0,2})\\s*节(?:的?第\\s*('+numeric+')\\s*段)?|\\bsection\\s+(\\d+(?:\\.\\d+){0,2})(?:[ ,]+paragraph\\s+(\\d+))?)','i')
  function coordinate(q) {
    const match = sectionNumber.exec(q)
    if (!match) return
    const parts = (match[1] || match[3]).split(/[.．]/).map(number)
    const paragraph = match[2] || match[4]
    return {parts,paragraph:paragraph && number(paragraph),label:match[0]}
  }
  function scope(q,previous) {
    q = q.replace(/^问[，,\s]*/,'')
    const position = coordinate(q)
    if (position) return position.label
    const source = q.match(/(?:^|[\s「“]|讲解|解释|看看|告诉我)([a-z0-9_\-./]+\.l?tex)\s*(?:的?第\s*([0-9零一二两三四五六七八九十百千]+)\s*行|[:：]\s*(\d+))/i)
    if (source) return source[1]+':'+number(source[2] || source[3])
    if (/全文|整篇|(?:论文|文章|报告|文档)(?:中|里)|\b(?:across|in) (?:the |this )?(?:paper|document)\b/i.test(q) &&
        !/这一?节|这一?段|本节|选区|当前位置|公式/.test(q)) return '全文'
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

  // The local transcript, typed questions and split model tool arguments
  // share this reader. A cursor or an old PDF selection is only a fallback.
  // This function never grants access to pixels, text or an edit range.
  function resolveQuestion(target,question,prior,context = {}) {
    if (typeof question !== 'string' || !question.trim() || question.length > 600) return null
    question = question.trim()
    const hint = typeof target === 'string' ? target.trim() : ''
    if (hint.length > 600) return null
    const normalize = s => normalized(s).replace(/首页|封面页?/g,'第一页')
    const q = normalize(question), h = normalize(hint)
    const joined = h && !q.includes(h) ? h+'，'+q : q
    if (edits.test(joined) || editRequest(question) ||
        /[删刪]|改(?!进|善|变了)|重排|修一下|调整|挪到|移到|换掉|加上|放弃|撤销|回退|重做|确认应用|\b(?:undo|redo|fix|move|add|revise|polish)\b/.test(joined)) return null
    const local = noImage(joined)
    if (!local && /^(?:请|麻烦)?(?:别|先别|不要|不用|取消|停止|stop\b)/.test(q)) return null
    const document = follow(question,prior) || documentQuery(question,hint)
    if (document) return document
    const command = route(question)
    if (!['question','visual','unclear'].includes(command.kind) && coordinate(question)?.label !== question) return null

    // Resolve a clarification within the original page, not in global
    // figure order. Never carry an edit or widen a local-only request.
    const pending = prior?.pendingFigure
    if (pending && prior.page) {
      const order = q.match(pickOrdinal)
      const choice = order || q.match(pickLabel)
      if (choice) {
        const n = reference(choice)
        if (!n) return null
        return {kind:'visual',question:pending.question,
          target:{page:prior.page,ask:pending.ask,...(pending.region ? {region:pending.region} : {}),
            ...(order ? {ordinal:n} : {figure:n})},
          ...(local || pending.noImage ? {noImage:true} : {})}
      }
    }

    // A physical address in the user's question outranks a separate
    // tool hint, which may have guessed a label, filename or section.
    const physical = q.match(references.page) || here.test(q)
    const sameObject = prior && !prior.prose && !prior.selection &&
      /^(?:那|它|这张图|该图|刚才的图|what about\b|how about\b|its\b)|\b(?:it|its|that figure)\b/.test(q)
    const namedFigure = (q.match(references.figure) || q.match(references.ordinal) || q.match(tableOrder)) && !h.match(references.page)
    if (physical || sameObject || namedFigure) {
      const direct = visual(question,prior,true)
      if (direct && (physical || direct.target.followup || namedFigure)) {
        if (local) direct.noImage = true
        return direct
      }
    }

    const inferred = command.kind === 'question' ? command.target : scope(question.replace(/[。！？.!?]+$/,''))
    const generic = /^(?:当前位置|当前|选区|here|current|selection)$/.test(h)
    const fallback = generic && inferred !== '当前位置' ? inferred : hint || inferred
    const source = name => ({kind:'question',target:name,question})
    const explicit = coordinate(question) || coordinate(hint)
    if (explicit) return source(explicit.label)
    if (/\.l?tex:\d+$/i.test(inferred)) return source(inferred)
    if (/\.(?:l?tex|cls|sty|bib)\b|\\(?:label|ref|cite|includegraphics)|(?:fig|eq):[\w-]/.test(joined))
      return source(hint || inferred)
    if (/本节|这一?节|这一?章|章节|\bsection\b/.test(joined)) return source(fallback)

    const page = /页|\bpage\b/
    const selection = /选中|选区|选段|划选|划线|高亮的?(?:这段|文字|内容)|\b(?:selection|selected|highlighted)\b/
    const chosen = selection.test(q) || selection.test(h) && inferred !== '全文' && !page.test(q)
    const pointing = /这一?(?:段|部分|句)|这里|此处|\bthis (?:passage|paragraph|sentence)\b/.test(joined)
    const pixels = appearance.test(joined) || regions.some(([,pattern]) => pattern.test(joined))
    const wantsSource = sourceWords.test(joined) || /光标|编辑器|\beditor\b/.test(joined)
    const selected = () => ({kind:'pdfSelection',question})
    // A request about the appearance of selected words uses their actual
    // rectangle. Never broaden an expired selection to a whole page.
    if (!wantsSource && pixels && !page.test(joined) && !regions.some(([,re]) => re.test(joined)) &&
        !joined.match(references.figure) && !joined.match(references.ordinal) &&
        (selection.test(q) || /(?:pdf|预览).*选/.test(h) && !/图/.test(q)) &&
        (context.selection || /pdf|预览/.test(joined)))
      return {...selected(),pixels:true,noImage:local}
    if (!wantsSource && !pixels && (chosen && /pdf|预览/.test(joined) ||
        context.selection?.text?.trim() && (chosen || pointing && !page.test(joined)))) return selected()

    // Only include hints that can actually locate a PDF object. In
    // particular, a generic "当前位置" must not break a follow-up.
    const anchor = page.test(h) || appearance.test(h) || /图|\b(?:fig(?:ure)?|image|diagram|chart)\b/.test(h) ||
      regions.some(([,pattern]) => pattern.test(h))
    const query = anchor || h.match(tableOrder) ? joined : q
    if (query.length > 600) return null
    const intent = visual(query,prior,Number.isInteger(context.page) && context.page > 0)
    if (wantsSource && !['source','asset','references','caption'].includes(intent?.target.ask))
      return source(anchor ? inferred : fallback)
    if (intent) {
      // Preserve the exact selection on a follow-up. Never silently widen a
      // question about an expired selection to the page it was on.
      if (intent.target.followup && intent.target.ask === 'text' && prior?.selection)
        return prior.selection === context.selection ? selected() : null
      intent.question = question
      if (local) intent.noImage = true
      return intent
    }
    return command.kind === 'unclear' && !hint ? null : source(fallback)
  }

  function route(raw, previous = '', priorVisual = null) {
    if (typeof raw !== 'string' || !raw.trim() || raw.length > 600) return {kind:'unclear'}
    const q = raw.trim().replace(/^(?:(?:麻烦|请)(?:你|帮我)?|帮我|你能不能|please\b)[，,\s]*/i,'')
      .replace(/[。！？.!?]+$/,'').trim()
    if (!q || /^(?:不用|不要|别|先别|先不要|停止|取消讲解|等一下|stop\b)/i.test(q)) return {kind:'unclear'}
    if (/[?？]/.test(raw) && /^(?:确认|放弃|撤销|重做|回退|挂断|结束|hang up|end call|confirm|undo|redo|discard)/i.test(q))
      return {kind:'unclear'}
    const action = (name,args={}) => ({kind:'action',name,args})
    const removing = logo(raw)
    if (removing) return removing.error || raw.length>120 ? {kind:'unclear'} : action('propose_delete',{query:raw})
    const document = follow(raw,priorVisual) || documentQuery(raw)
    if (document) return document
    const page = navigation(q)
    if (page) return action('show_page',{page})
    if (/^(?:重新)?编译(?:一下)?$/.test(q)) return action('compile')
    if (/^编译(?:好了吗|成功了吗|状态|怎么样了)$/.test(q)) return action('get_status')
    const zoom = /^(放大|缩小|重置)(?:一下)?(?:PDF|预览|缩放)?$/i.exec(q)
    if (zoom) return action('zoom_pdf',{action:({'放大':'in','缩小':'out','重置':'reset'})[zoom[1]]})
    const control = /^(暂停|继续|取消|重试)(?:计划|任务|当前步骤)?$/.exec(q)
    if (control) return action('plan_control',{action:({'暂停':'pause','继续':'resume','取消':'cancel','重试':'retry'})[control[1]]})
    if (/^[上下]一段$/.test(q)) return action('share_adjacent_paragraph',{direction:q.startsWith('上')?'previous':'next'})
    if (/^第[一二三四五六七八1-8]个$/.test(q)) return action('locate_source',{query:q})
    const edit = editRequest(raw)
    if (edit) return {kind:'editing',deleting:edit.instruction === '删除'}
    const image = visual(raw,priorVisual)
    if (image) return image
    if (coordinate(q)?.label === q) return action('locate_source',{query:q})
    const locate = q.match(/^(?:定位到?|跳转到|找到|查找|locate\b|find\b)\s*(.{1,120})$/i)
    if (locate && !/讲|解释|介绍|什么|概括|总结|修改|删除|改成|告诉我|说说|[，,？?]/.test(locate[1]))
      return action('locate_source',{query:locate[1].trim()})
    // Even a perfect transcription never manufactures a review ticket. The
    // original tool and its permission, revision and proposal checks still apply.
    if (/^(?:确认(?:应用|修改|并编译|应用并编译)?|放弃(?:修改)?|取消修改|confirm|discard)$/i.test(q))
      return {kind:'review',apply:/^(?:确认|confirm)/i.test(q)}
    if (/^(?:撤销|回退|撤回|回滚|重做|undo|redo)$/i.test(q))
      return {kind:'history',redo:/^(?:重做|redo)$/i.test(q)}
    if (/^(?:结束|结束通话|结束对话|挂断|hang up|end call)$/i.test(q)) return {kind:'end'}
    if (/^(?:保存|恢复|回到)(?:.*版本|上一版)/.test(q)) return {kind:'version',save:q.startsWith('保存')}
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
  const lib = {route,allows,visual,heard,reference,documentQuery,coordinate,logo,unclearLogo,logoParts,logoTerms,navigation,resolveQuestion,pageViewRequested,inspectPage,editRequest}
  if (typeof module !== 'undefined') module.exports = lib
  else window.VoiceIntent = lib
})()
