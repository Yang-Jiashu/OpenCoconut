'use strict'
// Resolve spoken PDF addresses before generic page navigation. This parser
// grants no editor access and never opens a URI. A page in the references
// section is an ordinal within that section, not a physical PDF page.
;(() => {
  const digits = '[零一二三四五六七八九十百千两0-9]+'
  const cardinal = '(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|[0-9]+)'
  const ordinal = '(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|[0-9]+(?:st|nd|rd|th))'
  const pages = new RegExp('第?('+digits+')页|\\bpage\\s*('+cardinal+')\\b|\\b('+ordinal+')\\s+page\\b','gi')
  const order = new RegExp('第('+digits+')[个条处]|\\b('+ordinal+')\\b','gi')
  const here = /这(?:个)?页|本页|当前页|\b(?:this|current) page\b/i
  const range = new RegExp(digits+'(?:和|到|至|、|[-–])第?'+digits+'页')
  const quotation = /[“「《"]([^”」》"\n]{1,140})[”」》"]/g
  const ignored = /不要|别|不用|不想|取消|停下|放弃|确认|重做|缩小|放大|重置|截图|截屏|回退|撤销|编译|删|去掉|拿掉|移除|隐藏|修复|修改|改(?:成|为|掉|动|写|一下)|编辑|替换|调[整换]|换[成掉]|重写|润色|翻译|添加|加入|插入|加上|图|表格|第.{1,8}表|标志|标识|徽标|商标|公式|方程|选区|选中|光标|源文件|第.{1,7}[段行节]|\\|\.(?:tex|cls|sty|bib)\b|\b(?:do not|don't|never|stop|undo|redo|compile|zoom|capture|screenshot|add|remove|delete|replace|change|update|insert|edit|rewrite|revise|hide|translate|polish|logo|figure|chart|table|equation|formula|selection|paragraph)\b/i
  const locate = /定位|找到|找找|帮我找|查找|寻找|搜索|高亮|跳转?到|转到|翻到|在哪|哪里|哪儿|位置|\b(?:locate|find|highlight|go to|jump to|where)\b/i
  const lead = /^(?:请问|请|你|能不能|能否|可以|帮我|给我|麻烦|我想|想要|我需要|先|定位到?|跳转?到|翻到|转到|找到?|查找|寻找|搜索|查一下|高亮|显示|告诉我|看看?|打开|一下|那么|再|然后|在|把我|把|从|页面|我的|它的|那一个|这一个|那个|这个|PDF|这篇论文|这份报告|论文|文末|文章|报告|文档|里边|里面|上面|上|中|里|内|的|[,。:、\s]|\b(?:can you|could you|help me|please|locate|jump to|go to|find|highlight|where is|what is|show me|show|on|in|at|the|of)\b)+/i
  const tail = /(?:的|去|在哪(?:里|儿|一页)?|哪一?页|第几页|是什么|是什么地址|的位置|是啥|怎么写的|那里|那个|这个|呢|啊|吧|吗|一下|[,。:.!?\s])+$/
  const alias = {網:'网',嗎:'吗',問:'问',發:'发',處:'处',邊:'边',題:'题',應:'应',對:'对',說:'说',裡:'里',體:'体',碼:'码',頭:'头',開:'开',從:'从',條:'条',頁:'页',個:'个',這:'这',裏:'里',當:'当',轉:'转',參:'参',獻:'献',鏈:'链',連:'连',結:'结',標:'标',誌:'志',圖:'图',請:'请',幫:'帮',刪:'删',換:'换',別:'别',兩:'两',譯:'译'}
  function clean(text) {
    return text.normalize('NFKC').replace(/[\u3400-\u9fff]/g,c=>alias[c] || c)
      .replace(/\s+/g,' ').replace(/([\u3400-\u9fff]) | (?=[\u3400-\u9fff])/g,'$1')
      .replace(/([这那哪上下每另])一页/g,'$1页').replace(/首页|封面页/g,'第一页')
      .replace(/(第[零一二三四五六七八九十百千两0-9]+)[业耶夜](?=.{0,12}(?:链接|连接|网站|网址|web\s*site))/gi,'$1页')
      .replace(/(?:超?连结|超链接|超连接|连接(?=地址|在哪|是什么|[。!?]|$))/g,'链接').trim()
  }
  // Speech can put the verb after the address. Strip only a terminal
  // navigation request, preserving arbitrary labels and quoted text.
  const noun = q => q
    .replace(/(?:在|到)?[,，\s]*(?:请)?(?:你)?(?:帮我|给我)?(?:定位到?|高亮|找出来|找一下|找找|跳转过去|跳过去)(?:一下)?[。.!?啊吧呢\s]*$/,'')
    .replace(/(?:是?从(?:第几|哪一?)页开始的?|(?:是|在)(?:第几|哪一?)页)[。.!?\s]*$/,'')
    .replace(tail,'').replace(lead,'').trim()
  function number(match) {
    const intent = typeof module !== 'undefined' ? require('./voice-intent') : window.VoiceIntent
    return intent.reference(match.map(x=>x?.toLowerCase()))
  }
  const conflict = {error:'请指定一个页码和一个要定位的对象。'}
  const list = /^(?:参考文献|引用文献|文献引用|引用|参考资料|文献|references?|bibliography|citations?)(?:的?(?:列表|清单|部分|章节|起始|开头|开始|所在|页)| (?:section|list))?$/i
  const site = /^(?:官方(?:网站|网页|主页)|官网|网址|网站|主页|网站地址|网页地址|web\s*site|homepage|official (?:web)?site)$/i
  const label = /^(?:日期|发布日期|发表日期|出版日期|日期栏|作者|作者名|标题|题目|Date|Authors?|Title)$/i
  const link = /(?:网址|网站|官网|主页|链接|(?:github|gitlab|代码仓库|项目)地址|\b(?:web\s*site|homepage|URL|(?:hyper)?link)\b)/i
  const linkSuffix = /(?:的?(?:这个|那个)?(?:网址|链接)|\s*\b(?:URL|(?:hyper)?link)\b)$/i
  const citation = /^(?:在?正文(?:中|里)?的?)?(?:第一(?:次|个|处|条)|首次|最早|首个|首处)(?:出现的?)?(?:正文(?:中|里)?的?)?(?:文献引用|引用(?:的?(?:参考)?文献)?|引文)(?:出现)?(?:的?(?:地方|位置|页码|标记|出处|条目|文献))?$|^first (?:in[ -]text )?citation(?: in (?:the )?(?:body|text|paper))?$/i
  function parse(text) {
    if (typeof text !== 'string' || text.length > 600 || !text.trim() || text.includes('\0')) return null
    const quotes = [...text.matchAll(quotation)]
    // Quoted page numbers are literal search text.
    // Correct common ASR homophones only within this read-only grammar.
    // Literal search strings and all edit instructions remain untouched.
    const q = clean(text.replace(quotation,' □ '))
      .replace(/[订訂定][位为為](?=到|一下|第|本页|这页|参考|引用|正文)/g,'定位')
      .replace(/[证證]文(?=.{0,10}引用)/g,'正文')
      .replace(/文[现現縣县](?=条目|列表|第|的第)/g,'文献')
    if (ignored.test(q)) return null
    const name = noun(q)
    if (!quotes.length && /引用|引文|\bcitation\b/i.test(q)) {
      const dest = /对应|所指|指向|出处|条目|文末|跳转到哪|\b(?:entry|refers to|points to)\b/i.test(q)
      const source = name.replace(/的?(?:所?对应|所指向?|指向|跳转到)(?:的|哪一?[篇条]|哪里)?(?:文末)?(?:参考)?(?:文献|引用)?(?:条目|位置)?$/,'')
        .replace(/(?:的)?(?:文末)?(?:参考)?文献条目$/,'').replace(/^(?:reference |bibliography )?entry (?:for|of) (?:the )?/i,'')
      if (citation.test(source)) return {kind:dest ? 'citationEntry' : 'citation'}
    }
    const hits = [...q.matchAll(pages)]
    const nums = hits.map(number)
    const physical = nums.length || here.test(q)
    const shortened = q.replace(pages,' ').replace(here,' ').replace(/\b(?:on|in|at) (?:the )?[\s.?!]*$/i,'')
    let object = noun(shortened)
    const bibliography = !quotes.length && list.test(object)
    const field = physical && label.test(object) && (locate.test(q) || !/^(?:标题|题目|title)$/i.test(object))
    if (!bibliography && !field && !link.test(q) && !quotes.length &&
        (!physical || !locate.test(q) || !object)) return null
    if (nums.some(n=>!n) || new Set(nums).size>1 || range.test(q) || nums.length && here.test(q)) return conflict
    if (bibliography) {
      if (here.test(q) || /\bon (?:the )?(?:page|[a-z]+ page)\b/i.test(q) || hits.length && hits[0].index < q.search(/引用|参考|文献|\b(?:references?|bibliography|citations?)\b/i) &&
          !/(?:页的?(?:参考文献|引用)部分|page(?:\s*[a-z0-9]+)? of (?:the )?(?:references|bibliography|citations))/i.test(q))
        return {error:'请指定文末参考文献的页码，或说“正文第一次引用”。'}
      return {kind:'bibliography',ordinal:nums[0] || 1}
    }
    const address = nums.length ? {page:nums[0]} : {currentPage:true}
    const orders = [...object.matchAll(order)]
    const pick = orders.length ? {ordinal:number(orders[0])} : {}
    if (orders.length) object = noun(object.replace(order,' '))
    if (quotes.length>1 || orders.length>1 || orders.length && !pick.ordinal) return conflict
    if (link.test(q)) {
      if (/第几[条个]|几个|所有|全部/.test(q)) return {error:'请指定链接标签或序号。'}
      let query = object.replace(/的?地址$/,'').replace(linkSuffix,'').replace(/(?:这个|那个|的|\s)+$/,'').trim()
      if (quotes.length) query = quotes[0][1]
      if (site.test(query)) query = 'website'
      if (/^(?:网页|外部|超|hyper|web|所有|全部)$/i.test(query)) query = ''
      if (query.length>120 || /(?:和|以及|还有|、|\band\b)/i.test(query)) return conflict
      return {kind:'link',...address,query,...pick}
    }
    if (quotes.length && (physical || locate.test(q)))
      return {kind:'text',...address,query:quotes[0][1],...pick}
    if (field) {
      const query = /^(?:出版日期|日期栏)$/.test(object) ? 'Date' : object
      return {kind:'text',...address,query,field:true,...pick}
    }
    if (physical && locate.test(q) && /^[a-z0-9][a-z0-9 .’'+_/-]{1,119}$/i.test(object) &&
        !/^(?:here|this|that|there|it|abstract|introduction|section|contents?|page|pdf)\b/i.test(object))
      return {kind:'text',...address,query:object,...pick}
    return null
  }

  // Resolve the page later against the current PDF edition, even when a
  // provider supplies the label and the page as separate arguments.
  function parseParts(hint,question) {
    const direct = parse(question)
    if (typeof hint !== 'string' || !hint.trim() || hint.length>600 ||
        typeof question !== 'string' || question.length>600 || ignored.test(clean(question))) return direct
    const q = clean(question)
    if (direct && !direct.currentPage || here.test(q) || !q) return direct
    const h = clean(hint)
    if (direct) {
      const page = [...h.matchAll(pages)]
      if (page.length===1 && number(page[0])) {
        const {currentPage:_,...object} = direct
        return {...object,page:number(page[0])}
      }
      return direct
    }
    if (noun(q.replace(pages,' ')) === '' && !here.test(q)) {
      const page = [...q.matchAll(pages)]
      if (page.length) {
        if (page.length!==1 || !parse(h) || [...h.matchAll(pages)].length) return null
        return parse(h+' '+page[0][0])
      }
      return parse(h)
    }
    if (noun(h.replace(pages,' ')) === '') return parse(h+' '+q)
    return null
  }
  const api = {parse,parseParts}
  if (typeof module !== 'undefined') module.exports = api
  else window.VoiceDocumentQuery = api
})()
