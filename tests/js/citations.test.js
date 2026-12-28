const test = require('node:test')
const assert = require('node:assert/strict')
const {parse, search, insertion, collect} = require('../../frontend/js/citations.js')

test('nested fields, quoted commas, comments and parentheses keep entries intact', () => {
  const entries = parse([
    '% @article{hidden, title={Comment}}',
    '@string{journal="Some Journal"}',
    '@comment{ @book{invisible, title={Ignore}} }',
    '@article{Garcia:2025,',
    '  title = {New {AI}, \\textit{Methods} \\& Results},',
    '  AUTHOR = "García, Ana and 王琳", year = 2025,',
    '  url={https://example.invalid/a%20b} }',
    '@book(another, title="Third (revised), edition", author={Lee})'
  ].join('\n'), 'lit/main.bib')
  assert.deepEqual(entries.map(row => row.key), ['Garcia:2025', 'another'])
  assert.equal(entries[0].title, 'New AI, Methods & Results')
  assert.equal(entries[1].title, 'Third (revised), edition')
  assert.equal(entries[1].file, 'lit/main.bib')
  for (const q of ['garcia', 'ANA 2025', 'methods 王琳', 'cia:20']) assert.deepEqual(search(entries, q), [entries[0]])
  assert.deepEqual(search(entries, 'unknown'), [])
})

test('only usable citation keys enter the editor and limits apply', () => {
  const src = '@article{unsafe\\input, title={x}}\n@book{a%bad\n}\n@misc{ok_1}\n@misc{文献-2}'
  assert.deepEqual(parse(src, 'test.bib').map(row => row.key), ['ok_1', '文献-2'])
  assert.equal(parse(src, 'test.bib', 1).length, 1)
  assert.equal(parse('@book{broken, title = {not finished', 'test.bib').length, 0)
})

test('inserts a citation at the cursor or a key in an existing citation command', () => {
  for (const [source, expected] of [['文献|。','\\cite{new}'],['\\cite{|}','new'],['\\citep[p. 3]{old|}',',new'],
    ['\\textcite{|old}','new,'],['\\cite{a, |b}','new,'],['\\textbf{a|}','\\cite{new}']]) {
    assert.equal(insertion(source.replace('|',''),source.indexOf('|'),'new'),expected)
  }
})

test('reads the unsaved current bibliography from the editor, never from disk', async () => {
  const paths = ['main.tex','other.BIB','pending.bib','bad.bib']
  const result = await collect(paths, 'pending.bib', () => '@book{editing}', async path => {
    if (path === 'bad.bib') throw Error('unreadable')
    assert.equal(path, 'other.BIB')
    return '@misc{other}'
  }, new AbortController().signal)
  assert.deepEqual(result.entries.map(row => row.key), ['editing','other'])
  assert.equal(result.skipped, 1)
  assert.equal(result.files, 3)
})

test('cancelling an old project discards late results and no bibliography triggers no read', async () => {
  const controller = new AbortController()
  let reads = 0
  const read = async () => { reads++; controller.abort(); return '@book{stale}' }
  assert.equal((await collect(['main.tex'], 'main.tex', null, read, controller.signal)).files, 0)
  assert.equal(reads, 0)
  assert.equal(await collect(['a.bib','b.bib'], 'main.tex', null, read, controller.signal), undefined)
  assert.equal(reads, 1)
})

test('completion replaces only the current token and preserves options, sibling keys and braces', () => {
  const {completion} = require('../../frontend/js/citations.js')
  for (const [source, kind, query, expected] of [
    ['中文 \\cite{|','cite','','中文 \\cite{KEY}'],
    ['\\citep[see][p. 7]{old, an|other}','cite','an','\\citep[see][p. 7]{old, KEY}'],
    ['\\textcite{garcia|,old}','cite','garcia','\\textcite{KEY,old}'],
    ['\\eqref{eq:|a}','ref','eq:', '\\eqref{KEY}'],
    ['\\Cref{fig:1, |}','ref','','\\Cref{fig:1, KEY}'],
    ['\\% \\autoref*{a|}','ref','a','\\% \\autoref*{KEY}']
  ]) {
    const line = source.replace('|',''), result = completion(line,source.indexOf('|'))
    assert.equal(result.kind, kind)
    assert.equal(result.query, query)
    assert.equal(line.slice(0,result.from) + 'KEY' + (result.close ? '}' : '') + line.slice(result.to), expected)
  }
  for (const line of ['\\label{a','% \\ref{a','\\\\cite{a','\\verb!\\ref{a!','normal','\\ref{a}']) {
    assert.equal(completion(line, line.length), undefined, line)
  }
  const long = 'a'.repeat(100000) + '\\cite{key'
  assert.equal(completion(long, long.length).from, 100006)
  assert.equal(completion('%' + long, long.length + 1), undefined)
})

test('coalesces reads and discards requests after a project switch or a new file list', async () => {
  const {cache} = require('../../frontend/js/citations.js')
  const signals = []
  const index = cache(async (owner, signal) => { signals.push(signal); return owner.id })
  const a = {id:'A', files:['a.bib']}, b = {id:'B', files:['a.bib']}
  assert.equal(index.load(a),index.load(a))
  assert.equal(signals.length, 1)
  a.files = ['a.bib','b.bib']
  assert.equal(await index.load(a), 'A')
  assert.ok(signals[0].aborted)
  assert.equal(await index.load(b), 'B')
  assert.ok(signals[1].aborted)
  index.clear()
  assert.ok(signals[2].aborted)
})
