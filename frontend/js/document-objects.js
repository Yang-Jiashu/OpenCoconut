'use strict'
// A session-local graph of verified addresses. Its public handles are
// read-only references, not source selections or authorization to edit.
// Keep selectors locally. Do not copy excerpts, URLs or PDFs into handles.
;(() => {
  const address = typeof module !== 'undefined' ? require('./document-address') : window.DocumentAddress
  const index = typeof module !== 'undefined' ? require('./voice-pdf-index') : window.VoicePDFIndex
  const query = typeof module !== 'undefined' ? require('./voice-document-query') : window.VoiceDocumentQuery
  const handles = new WeakMap()
  const positive = n=>Number.isSafeInteger(n) && n>0
  const rectangle = box=>Array.isArray(box) && box.length===4 &&
    box.every(n=>Number.isFinite(n) && n>=0 && n<=1) && box[0]<box[2] && box[1]<box[3]
  const documentKinds = new Set(['link','text','bibliography','citation','citationEntry'])
  const maxNodes = 48
  const isItem = x=>x && (x.kind==='figure' || x.kind==='table') && positive(x.ordinal)
  const frozen = Object.freeze

  function accepts(target,hit,doc) {
    if (!target || !hit || target.error || hit.error || !positive(hit.page) ||
        doc && hit.page>doc.numPages || !rectangle(hit.box)) return false
    if (target.ask==='document') {
      const selector = target.document
      if (!documentKinds.has(selector?.kind) || selector.page && target.page && selector.page!==target.page) return false
      const page = target.page || selector.page
      if (target.currentPage && !page) return false
      // Verify *which* selector produced the result. A whole-page hit
      // or a result on the right sheet for a different query must fail.
      if (!index.proves({...selector,page},hit,doc)) return false
      if (selector.kind==='link' && !hit.url || selector.kind==='text' && !hit.text) return false
    }
    return !!address.bind('check',target,hit)
  }

  // Explicit selectors are kept only in the local graph. Re-run them on
  // every follow-up, even when all page contents are already cached.
  function pin(target) {
    const d = target.document
    const page = target.page || d?.page
    if (!documentKinds.has(d?.kind) || target.error || target.page && d.page && d.page!==target.page ||
        d.currentPage && !page || page!=null && !positive(page) || d.ordinal!=null && !positive(d.ordinal)) return null
    return frozen({kind:d.kind,...(page ? {page} : {}),...(d.ordinal ? {ordinal:d.ordinal} : {}),
      ...(typeof d.query==='string' ? {query:d.query} : {}),...(d.field ? {field:true} : {})})
  }
  function sourceLink(source) {
    const {path,line} = source || {}
    if (typeof path!=='string' || path.length>512 || !positive(line) || /[\\:\x00-\x1f]/.test(path) ||
        path.split('/').some(part=>!part || part.startsWith('.'))) return null
    return frozen({path,line})
  }
  function keyOf(location) {
    return location && [location.page,location.scope,location.figure,location.box?.join(',')].join('/')
  }
  function create() {
    let edition,serial=0,generation=0
    const nodes = new Map(), identities = new WeakMap()
    function clear() {
      ++generation
      nodes.clear()
      edition = undefined
    }
    function at(location) {
      if (!location) return
      if (identities.has(location)) {
        const identity = identities.get(location)
        return identity.generation===generation ? nodes.get(identity.key) : null
      }
      if (location.edition===edition) return nodes.get(keyOf(location))
    }
    function associate(location,source) {
      const node = at(location), link = sourceLink(source)
      if (!node || !link) return false
      node.source = link
      return true
    }
    function remember(version,target,result) {
      if (!version || !target || !result || target.error) return null
      if (edition!==version) { clear(); edition = version }
      const {location,candidates,source} = result
      const page = result.page || target.page
      if (!positive(page) || location && (location.edition!==edition || location.page!==page ||
          !rectangle(location.box))) return null
      const exposed = {page}
      let selector,items,requested
      if (target.ask==='document') {
        selector = pin(target)
        if (!selector || (!location && !positive(candidates))) return null
        if (location && (result.error || selector.kind!==location.scope ||
            selector.page && selector.page!==(location.origin?.page || location.page) ||
            selector.ordinal && selector.ordinal!==location.ordinal)) return null
        if (!location && (!result.error || page!==selector.page || !['link','text'].includes(selector.kind))) return null
        if (location) exposed.navigated = true
      } else if (result.items) {
        if (!Array.isArray(result.items) || !result.items.length || result.items.length>8 ||
            result.items.some(hit=>!isItem(hit) || hit.page!==page || !positive(hit.number) ||
              hit.error || !rectangle(hit.box))) return null
        const input = target.items || [{kind:'figure',ordinal:target.ordinal}]
        if (!Array.isArray(input) || input.length>8 || !input.every(isItem) || target.page && target.page!==page ||
            !result.items.every(hit=>input.some(x=>x.kind===hit.kind && x.ordinal===hit.ordinal))) return null
        items = frozen(result.items.map(({kind,ordinal,number})=>frozen({kind,ordinal,number})))
        requested = exposed.items = frozen(input.map(({kind,ordinal})=>frozen({kind,ordinal})))
        if (items.length===1 && items[0].kind==='figure') exposed.figure = items[0].number
      } else {
        if (!location && !(rectangle(result.box) && sourceLink(source)) || target.page && target.page!==page) return null
        const figure = location?.figure || result.figure
        if (target.figure && target.figure!==figure) return null
        if (positive(figure)) exposed.figure = figure
        else if (positive(target.ordinal)) exposed.ordinal = target.ordinal
        if (location?.region) exposed.region = location.region
      }

      const key = location ? keyOf(location) : 'turn/'+(++serial)
      const previous = nodes.get(key)
      const node = {selector,items,requested,candidates,location,source:sourceLink(source) || previous?.source}
      // An entry can lead back to its exact marker, even if its source
      // and destination are hundreds of pages apart.
      if (location?.origin) node.marker = frozen({...selector,kind:'citation'})
      nodes.delete(key)
      if (nodes.size>=maxNodes) nodes.delete(nodes.keys().next().value)
      nodes.set(key,node)
      const handle = frozen(exposed)
      identities.set(handle,{generation,key})
      // A speculative provider read can rediscover the same rectangle
      // with a different label while the transcript is still decoding.
      // Preserve the selector of the *original* turn until invalidation.
      const versionId = generation
      handles.set(handle,()=>versionId===generation && nodes.has(key) ? node : null)
      return handle
    }
    return {clear,remember,associate,source:location=>at(location)?.source || null}
  }

  function locate(question,selector) {
    const target = {ask:'document',document:{...selector}}
    if (selector.page) target.page = selector.page
    return {kind:'visual',question,target,noImage:true}
  }
  const ask = (question,error)=>({kind:'visual',question,target:{ask:'document',error},noImage:true})
  const names = {
    link:'链接|网址|网站|地址|URL|link|website',
    text:'原文|文字|字段|日期|作者|标题|text|field',
    citation:'引文|引用|引用标记|citation',
    citationEntry:'文献|条目|文献条目|参考文献|entry|reference',
    bibliography:'参考文献|文献列表|bibliography|references'
  }
  const ordinal = /^(?:第?([一二三四五六七八九十百千零两0-9]+)|(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|\d+(?:st|nd|rd|th)))$/i
  function position(word,current) {
    if (/^(?:(?:下|后)一?|next)$/i.test(word)) return current+1
    if (/^(?:(?:上|前)一?|previous|prev)$/i.test(word)) return current-1
    const match = word.match(ordinal)
    return match && query.number(match)
  }
  function follow(question,prior) {
    return relative(question,handles.get(prior)?.(),prior)
  }
  // Only classify a dependent step. Its actual selector must be resolved
  // again from a live handle after the preceding step has succeeded.
  function dependency(question,selector) {
    if (!documentKinds.has(selector?.kind)) return null
    const marker = selector.kind==='citationEntry' && {...selector,kind:'citation'}
    return relative(question,{selector,marker})
  }
  function relative(question,node,prior) {
    if (!node || typeof question!=='string' || question.length>180) return null
    const raw = query.clean(question).replace(/[?!.。]+$/,'')
    const q = raw.replace(/^(?:请问|请|帮我|再|给我|那就|我想要|我选|就选|选|看看?|找(?:到|一下)?|定位到?|跳转?到|翻到|回到|切换到|打开|显示|那么|那(?!个|一[个张条处])|[, ]|(?:what about|how about|what is|what was|where is|please|find|go to|show|the)\s+)+/i,'')
      .replace(/(?:呢|吧|啊|吗|呀|一下)+$/,'').trim()
    if (!q) return null
    if (node.items) {
      const single = node.items.length===1 && node.items[0]
      const m = q.match(/^(.*?)(?:个|张|幅|条)?(图|表|表格|figure|table)?(?:讲的?是什么|讲了什么|说了什么|的内容|的结果|是什么意思)?$/i)
      if (!m) return null
      const kind = m[2] ? (/图|figure/i.test(m[2]) ? 'figure' : 'table') : single?.kind
      const current = node.items.find(item=>item.kind===kind)
      const repeat = /^(?:(?:刚才|刚刚)的?)?(?:这|那|该|它|this|that|it)$/i.test(m[1])
      if (repeat && !kind) return ask(question,'请明确要追问图还是表。')
      if (repeat && !current) return ask(question,'刚才未定位该对象，请明确指定第几个。')
      const number = repeat ? current?.ordinal : position(m[1].trim(),current?.ordinal || 1)
      if (number==null) return null
      if (number<1) return ask(question,'当前已经是第一项。')
      // Preserve the order of a mixed request even if one of the
      // requested objects was missing. Never renumber the successes.
      const slot = !m[2] && !repeat && node.requested.length>1
      const item = slot ? node.requested[number-1] : kind && {kind,ordinal:number}
      if (!item) return ask(question,'请核对上次找到的图表顺序。')
      return {kind:'visual',question,target:{ask:'items',page:prior.page,
        items:[{kind:item.kind,ordinal:item.ordinal}]}}
    }
    const d = node.selector
    if (!d) return null
    // A follow-up must be a complete read-only reference. Never inherit
    // a write, a confirmation, an edit range or an extra sharing grant.
    if (d.kind==='citation' &&
        /^(?:它|这处引用|这条引文|该引用|刚才的引用)?(?:所?对应|所指向?|指向|的出处|的来源)(?:的|哪一?[条篇])?(?:文末)?(?:参考)?(?:文献|条目|文献条目|出处|哪里)?$/.test(q))
      return locate(question,{...d,kind:'citationEntry'})
    if (node.marker && /^(?:刚才的?|它的?|对应的?|原来?的?)?(?:正文中?的?)?(?:引用|引文|引用标记|引用位置|引用处|标记)$/.test(q))
      return locate(question,node.marker)
    const name = new RegExp('(?:的?(?:'+names[d.kind]+'))$','i')
    const phrase = q.replace(/(?:的?(?:地址|网址))?(?:是什么|在哪(?:儿|里|一?页)?|在第几页|是啥|是多少|是哪一个|写了什么|什么内容|指向哪里)$/,'').trim()
    const word = phrase.replace(name,'').trim()
    const repeat = /^(?:(?:刚才|刚刚|前面|刚才定位到)的?)?(?:它|其|该|这里|这(?:一?[处个条页段])?|那(?:一?[处个条页段])?|this|that|it)?$/i
    if (phrase && repeat.test(word) && (word || phrase!==q || /^(?:刚才|刚刚|它|这|那|该)/.test(raw))) {
      if (node.candidates) return ask(question,'请先从候选位置中指定第几个。')
      return locate(question,d)
    }
    if (d.kind==='bibliography') {
      const page = word.match(/^(.+?)\s*(?:页|page)$/i)
      if (!page || /^(?:请|帮我)?(?:翻到|跳转?到|打开|定位到?|回到)?第?[一二三四五六七八九十百千零两0-9]+页$/.test(raw)) return null
      const next = position(page[1].trim(),d.ordinal || 1)
      if (next==null) return null
      return next>0 ? locate(question,{kind:d.kind,ordinal:next}) : ask(question,'已在参考文献的第一页。')
    }
    const count = word.replace(/(?:[个条处次]| one)$/i,'').trim()
    const pageOrder = d.kind==='link' && !node.candidates
    const current = pageOrder && node.location?.index || d.ordinal || 1
    const next = position(count,current)
    if (next==null) return null
    if (next<1) return ask(question,'请指定从第一项开始的序号。')
    return locate(question,{...d,...(pageOrder ? {query:''} : {}),ordinal:next})
  }
  const api = {create,accepts,follow,dependency,bound:handle=>!!handles.get(handle)?.()}
  if (typeof module!=='undefined') module.exports=api
  else window.DocumentObjects=api
})()
