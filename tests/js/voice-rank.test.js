'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const {create,terms} = require('../../frontend/js/voice-rank')

const search = (...texts) => create(texts.map(text => ({text}))).search
const order = rows => rows.map(row => row.index)

test('topic detection discards overview language and never includes alias expansions', () => {
  for (const q of ['',null,'这篇论文主要讲了什么？','请概括整篇技术报告的核心贡献。',
    '这篇文章研究了什么，有什么结论？','这里怎么做的？','请讲讲这一节。','你能不能给我讲讲这篇论文？',
    'What does this paper cover?', 'Please summarize the entire document.']) {
    assert.deepEqual(terms(q),[],q)
    assert.deepEqual(search('A summary of this paper. 这篇论文的核心贡献。')(q),[],q)
  }
  assert.deepEqual(terms('全文怎么处理 zebrafish？'),['zebrafish'])
  assert.deepEqual(terms('请解释预处理和准确率，ZEBRAFISH zebrafish。'),['预处理','准确率','zebrafish'])
  assert.deepEqual(terms('How did they measure Ｆ１ and 32.7%?'),['measure','f1','32.7'])
  assert.ok(terms('关键词 '+Array.from({length:70},(_,i)=>'token'+i).join(' ')).length<=24)
})

test('ranker builds a snapshot once and looks up only indexed terms on later turns', () => {
  let reads = 0
  const blocks = ['The control group.', 'The zebrafish cohort.', 'Pilot results.'].map(text=>
    Object.freeze({get text() { reads++; return text }}))
  const {search} = create(Object.freeze(blocks))
  assert.equal(reads,3)
  assert.deepEqual(order(search('全文怎么处理 ZEBRAFISH？')),[1])
  assert.deepEqual(order(search('control')),[0])
  assert.deepEqual(search('xenograft'),[])
  assert.deepEqual(search('zebra'),[])
  assert.equal(reads,3)
  assert.deepEqual(create([]).search('zebrafish'),[])
  assert.deepEqual(Object.keys(search('pilot')[0]).sort(),['index','score'])
})

test('Chinese phrase matching verifies order, adjacency and the whole term after bucket lookup', () => {
  const name = '斑马鱼'
  // Changing the first point by +1 and second by -31 yields the same
  // two-character bucket. The unrelated string must not match.
  const other = String.fromCharCode(name.charCodeAt(0)+1,name.charCodeAt(1)-31)
  const find = search('斑马生境与马鱼分布。', '观察斑马鱼胚胎的生长。',other)
  assert.deepEqual(order(find('全文怎么处理斑马鱼？')),[1])
  assert.deepEqual(order(find('斑马')),[0,1])
  assert.deepEqual(order(find(other)),[2])
  assert.deepEqual(find('马斑鱼'),[])
})

test('bilingual aliases match technical phrases and prefer literal versus translated evidence', () => {
  const find = search('Pre-training corpus and model architecture.',
    'We preprocessed the corpus.', 'The ablation experiments measured accuracy.',
    '微调的学习率需要调整。','The learning rate was fixed during fine-tuning.')
  assert.deepEqual(order(find('预训练')),[0])
  assert.deepEqual(order(find('预处理')),[1])
  assert.deepEqual(order(find('pre-processing')),[1])
  assert.deepEqual(order(find('消融实验的准确率是多少？')),[2])
  assert.deepEqual(order(find('学习率')),[3,4])
  assert.deepEqual(order(find('fine-tuning')),[4,3])
  assert.deepEqual(order(find('微调')),[3,4])
  assert.deepEqual(order(find('未知药物')),[])
})

test('term rarity, length and frequency matter without per-file score normalization', () => {
  const find = search('zephyr','common','common','common','common','common')
  const rows = find('common zephyr')
  assert.deepEqual(order(rows),[0,1,2,3,4,5])
  assert.ok(rows[0].score>rows[1].score)
  const short = search('entropy')('entropy')[0].score
  const repeated = search('entropy entropy')('entropy')[0].score
  const long = search('entropy '+'padding '.repeat(90))('entropy')[0].score
  assert.ok(repeated>short && short>long && long>0)
  assert.deepEqual(order(search('entropy '.repeat(100),'entropy zephyr')('entropy zephyr')),[1,0])
  assert.deepEqual(find('zephyr'),find('zephyr zephyr'))
})

test('a rare term remains reachable near the end of a long file', () => {
  const blocks = Array.from({length:1000},()=>({text:'background '.repeat(55)}))
  blocks[998].text += ' Unique_Sentinel. 独特标记。'
  const {search} = create(blocks)
  assert.deepEqual(order(search('sentinel')),[998])
  assert.deepEqual(order(search('独特标记')),[998])
})
