'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const {create} = require('../../frontend/js/voice-documents')

function fixture() {
  const disk = {'main.tex':'Saved', 'a.tex':'Alpha\r\nBeta', 'b.ltx':'Gamma',
    'draft.tex':'Unrelated', 'style.sty':'Style'}
  const doc = {files:Object.keys(disk)}
  const versions = Object.fromEntries(doc.files.map(path => [path,'v1']))
  const calls = [], reads = []
  const io = {
    editor:()=>doc.unsaved || 'Unsaved',
    read:async (_,path) => {
      reads.push(path)
      return disk[path]
    },
    stamps:async (_,paths) => {
      calls.push(paths)
      return Object.fromEntries(paths.map(path => [path,versions[path]]))
    }
  }
  const cache = create(io)
  const open = (signal,paths) => cache.open(doc,'main.tex',signal,paths)
  return {doc,disk,versions,calls,reads,io,cache,open}
}

test('editor-only questions need no disk access, and an edit drops only that file', async () => {
  const {doc,open,cache,reads,calls} = fixture()
  const first = open(), local = await first('main.tex')
  assert.equal(local.text,'Unsaved')
  assert.strictEqual(await open()('main.tex'),local)
  assert.equal(await first.verify(true),true)
  assert.deepEqual([reads,calls],[[],[]])
  const sibling = await first('a.tex')
  doc.unsaved = 'New draft'
  cache.invalidate('main.tex')
  await assert.rejects(first.verify(true))
  const next = open()
  assert.equal((await next('main.tex')).text,'New draft')
  assert.strictEqual(await next('a.tex'),sibling)
  assert.deepEqual(reads,['a.tex'])
})

test('parallel requests share a metadata batch, then reuse parsed entries without reading unrelated drafts', async () => {
  const {open,calls,reads} = fixture()
  const first = open()
  const [a,b] = await Promise.all([first('a.tex'),first('b.ltx')])
  assert.equal(a.text,'Alpha\nBeta')
  assert.equal(calls.length,1)
  assert.ok(calls[0].includes('a.tex') && calls[0].includes('b.ltx'))
  assert.ok(!calls[0].includes('main.tex') && !calls[0].includes('style.sty'))
  assert.equal(await first.verify(),true)
  assert.deepEqual(calls[1].sort(),['a.tex','b.ltx'])
  const next = open()
  assert.strictEqual(await next('a.tex'),a)
  assert.strictEqual(await next('b.ltx'),b)
  assert.equal(await next.verify(),true)
  assert.equal(calls.length,3)
  assert.deepEqual(reads,['a.tex','b.ltx'])
})

test('a deferred preview rechecks warm entries before sending, refreshing only externally changed files', async () => {
  const {open,versions,disk,reads} = fixture()
  const first = open()
  const a = await first('a.tex'), b = await first('b.ltx')
  const preview = open()
  assert.strictEqual(await preview('a.tex'),a)
  assert.equal(await preview.verify(),true)
  versions['a.tex'] = 'v2'
  disk['a.tex'] = 'External edit'
  assert.equal(await preview.verify(true),false)
  const next = open()
  assert.equal((await next('a.tex')).text,'External edit')
  assert.strictEqual(await next('b.ltx'),b)
  assert.equal(await next.verify(),true)
  assert.deepEqual(reads,['a.tex','b.ltx','a.tex'])
})

test('a missing stamp rejects stale entries and an out-of-project request never reaches disk', async () => {
  const {open,calls,versions,reads} = fixture()
  await assert.rejects(open()('../other.tex'))
  assert.equal(calls.length,0)
  const get = open(), before = await get('a.tex')
  versions['a.tex'] = null
  assert.equal(await get.verify(),false)
  await assert.rejects(open()('a.tex'))
  assert.deepEqual(reads,['a.tex'])
  versions['a.tex'] = 'v1'
  assert.notStrictEqual(await open()('a.tex'),before)
  assert.deepEqual(reads,['a.tex','a.tex'])
})

test('file-list replacement and project changes retire outstanding snapshots even with identical stamps', async () => {
  const {doc,cache,open,disk} = fixture()
  const first = open()
  await first('a.tex')
  doc.files = doc.files.slice()
  await assert.rejects(first('a.tex'))
  const second = open()
  disk['a.tex'] = 'A different paper'
  const other = cache.open({files:doc.files},'main.tex')
  await assert.rejects(second.verify())
  assert.equal((await other('a.tex')).text,'A different paper')
  cache.invalidate()
  await assert.rejects(other('a.tex'))
})

test('aborting a pending read or delayed stamp check discards results even if transport ignores cancellation', async () => {
  const {doc,io} = fixture()
  let release
  const pause = () => new Promise(resolve => { release = resolve })
  const cache = create({...io,read:pause})
  const controller = new AbortController()
  const first = cache.open(doc,'main.tex',controller.signal)
  const pending = first('a.tex')
  await new Promise(resolve => setImmediate(resolve))
  controller.abort()
  release('Expired')
  await assert.rejects(pending)
  const next = cache.open(doc,'main.tex')('a.tex')
  await new Promise(resolve => setImmediate(resolve))
  release('Fresh')
  assert.equal((await next).text,'Fresh')

  const abort = new AbortController()
  let held = false
  const get = create({...io,stamps:(...args)=>held ? pause() : io.stamps(...args)})
    .open(doc,'main.tex',abort.signal)
  await get('a.tex')
  held = true
  const verify = get.verify(true)
  abort.abort()
  release({'a.tex':'v1'})
  await assert.rejects(verify)
})

test('large archives split metadata into bounded batches while loading only requested source files', async () => {
  const {doc,versions,disk,calls,reads,open} = fixture()
  const paths = Array.from({length:200},(_,i)=>'section/'+i+'.tex')
  doc.files.push(...paths)
  for (const path of paths) {
    disk[path] = path
    versions[path] = 'v1'
  }
  const get = open(undefined,paths)
  for (const path of [paths[0],paths[95],paths[199]]) await get(path)
  assert.equal(await get.verify(),true)
  assert.ok(calls.every(batch => batch.length<=96 && batch.every(path => paths.includes(path))))
  assert.deepEqual(reads,[paths[0],paths[95],paths[199]])
})
