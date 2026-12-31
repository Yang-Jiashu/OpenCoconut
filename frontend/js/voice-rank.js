'use strict'
// File-local postings over already filtered text. Each file has its own
// lifetime in the document cache. Never retain a project or cache answers here.
;(() => {
  const enStop = new Set(('a an the and or as at for from of in on to with by about into '+
    'i we our it its you your me their they this that these those here there now then '+
    'is are was were be been have has had would do does did can could should will '+
    'how why when where what which who whether much many more please tell explain '+
    'describe summarize summarise give summary overview overall whole entire main key '+
    'paper article study report document text full section paragraph passage authors '+
    'author research studies question questions problem work part content says say mean cover covers '+
    'handle address solve discuss show talk use uses used results result findings conclusion conclusions '+
    'contribution contributions points objective focus briefly').split(' '))
  const zhStop = ('请问 请你 能不能 能否 可以 给我 帮我 告诉我 解释 讲讲 讲一讲 说说 讲解 说明 介绍 概括 总结 概述 分析 解读 讲清楚 一下 '+
    '这篇 这份 这项 这个 这一 这段 这里 这块 整篇 整个 全文 全篇 本文 本节 文章 论文 文档 技术报告 报告 作者 '+
    '这部分 部分 章节 段落 内容 当前位置 选区 原文 依据 研究 主要 核心 问题 意思 含义 结果 结论 发现 '+
    '怎么 如何 为什么 什么 哪些 哪个 哪里 为何 多少 几个 有哪些 有没有 是否 怎样 具体 详细 方面 '+
    '总的来说 贡献 创新点 提出了 提到 解决 处理 做了 采用 使用 进行 通过 关于 中的 里的 讲 说 的 了 是 吗 呢 和 与 及').split(' ')

  // Only expand known concepts at lookup time. Aliases must never become
  // part of the quoted source or turn a general overview into a topic query.
  const aliases = new Map()
  for (const group of [
    '方法 method methods approach approaches', '局限 局限性 限制 limitation limitations', '摘要 abstract',
    '预训练 pretraining pretrained pretrain', '后训练 posttraining posttrained',
    '微调 finetune finetuning finetuned', '训练 training trained train',
    '推理 inference', '对齐 alignment', '安全 安全性 safety', '多模态 multimodal',
    '分词 分词器 tokenizer tokenization', '上下文 context', '窗口 window', '长度 length',
    '参数 参数量 parameter parameters', '注意力 attention', '架构 architecture',
    '模型 model models', '数据集 dataset datasets', '语料 语料库 corpus corpora',
    '数据 data', '预处理 preprocess preprocessing preprocessed', '去重 deduplication deduplicated',
    '标注 annotation annotations', '样本 sample samples', '检索 retrieval', '损失 损失函数 loss',
    '学习率 learning-rate', '优化器 optimizer', '消融 ablation ablations',
    '实验 experiment experiments', '基准 benchmark benchmarks', '评估 评价 evaluation evaluated',
    '准确率 accuracy', '精确率 precision', '召回率 recall', '误差 error errors',
    '性能 performance', '效率 efficiency', '吞吐量 throughput', '延迟 latency',
    '内存 memory', '成本 cost costs', '校准 calibration calibrated', '传感器 sensor sensors',
    '温度 temperature', '蒸馏 distillation', '鲁棒性 稳健性 robustness'
  ]) {
    const words = group.split(' ')
    for (const word of words) aliases.set(word,words)
  }
  const han = /[\u3400-\u9fff]/
  const stops = new Set(zhStop)
  // Match multi-character technical terms before stop words inside them,
  // e.g. keep 预处理 intact while ignoring “怎么处理” in a question.
  const split = new RegExp('('+[...zhStop,...aliases.keys()].filter(w=>han.test(w))
    .sort((a,b)=>b.length-a.length).join('|')+')','g')
  const tokens = /[\u3400-\u9fff]+|learning-rate\b|[a-z0-9]+(?:\.\d+)*/g
  function normalize(text) {
    return text.normalize('NFKC').toLowerCase()
      .replace(/\\(?:textbf|textit|mathrm|emph|cite[pt]?|ref|begin|end|mathbf|mathit)\b/g,' ')
      .replace(/\b(pre|post|fine)[\s‐‑–-]+(train\w*|tun\w*|process\w*)\b/g,'$1$2')
      .replace(/\blearning[\s‐‑–-]+rate\b/g,'learning-rate')
  }
  function terms(question) {
    if (typeof question !== 'string') return []
    const result = new Set()
    for (const [span] of normalize(question.slice(0,600)).matchAll(tokens)) {
      if (han.test(span)) {
        for (const part of span.split(split))
          if (part.length >= 2 && !stops.has(part)) result.add(part)
      } else if (!enStop.has(span) && (span.length > 1 || /\d/.test(span))) result.add(span)
    }
    return [...result].slice(0,24)
  }

  function create(blocks) {
    const postings = new Map(), chinese = [], lengths = new Uint32Array(blocks.length)
    // Bound the Chinese vocabulary to 16K buckets even in an OCR-noisy book.
    // Collisions are candidate hints only. Always verify the complete word.
    const pair = (text,i) => (text.charCodeAt(i-1)*31 + text.charCodeAt(i)) & 16383
    // One posting per term/block. The low three bits store saturated term
    // frequency so a repetitive paragraph cannot crowd out stronger evidence.
    function add(term,index) {
      const list = postings.get(term), first = index*8
      if (!list) postings.set(term,[first+1])
      else if (list.at(-1)<first) list.push(first+1)
      else if (list.at(-1)<first+7) list[list.length-1]++
    }
    for (let index=0; index<blocks.length; index++) {
      const text = normalize(blocks[index].text)
      lengths[index] = text.length
      for (const [span] of text.matchAll(tokens)) {
        if (han.test(span)) {
          // Overlapping pairs index unseen names without a segmentation
          // dictionary. Verify longer strings only on candidate paragraphs.
          chinese[index] = text
          for (let i=1;i<span.length;i++) add(pair(span,i),index)
        } else if (!enStop.has(span) && (span.length>1 || /\d/.test(span))) add(span,index)
      }
    }

    function matches(word) {
      if (!han.test(word)) return postings.get(word)
      let rarest
      for (let i=1;i<word.length;i++) {
        const list = postings.get(pair(word,i))
        if (!list) return
        if (!rarest || rarest.length>list.length) rarest = list
      }
      const verified = []
      for (const hit of rarest) {
        const index = hit>>>3, text = chinese[index]
        let count = 0, start = 0
        while (count<7 && (start = text.indexOf(word,start))>=0) {
          count++
          start += word.length
        }
        if (count) verified.push(index*8+count)
      }
      return verified
    }
    function search(question) {
      const keys = terms(question), scores = new Map(), seen = new Set()
      for (const key of keys) {
        const group = aliases.get(key) || [key]
        if (seen.has(group)) continue
        seen.add(group)
        const best = new Map()
        for (const word of group) {
          const list = matches(word)
          if (!list?.length) continue
          // Fixed length scale and bounded local IDF keep scores comparable
          // across files, including a one-paragraph \input and a long chapter.
          const rarity = 1+Math.min(.7,.24*Math.log((lengths.length+1)/(list.length+1)))
          const weight = rarity*(word === key ? 1 : .88)
          for (const hit of list) {
            const index = hit>>>3, tf = hit&7
            const score = weight*2*tf/(tf+.65+.35*lengths[index]/640)
            if (score>(best.get(index) || 0)) best.set(index,score)
          }
        }
        for (const [index,score] of best) scores.set(index,(scores.get(index) || 0)+score)
      }
      return Array.from(scores,([index,score]) => ({index,score}))
        .sort((a,b) => b.score-a.score || a.index-b.index)
    }
    return {search}
  }
  const api = {create,terms}
  if (typeof module !== 'undefined') module.exports = api
  else window.VoiceRank = api
})()
