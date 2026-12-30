'use strict'
const {test} = require('node:test')
const assert = require('node:assert/strict')
const {create} = require('../../frontend/js/voice-history')
const doc = {owner:{id:12},filename:'paper/main.tex'}
const edit = { ...doc, start:2, before:'x²', after:'x³' }

test('undo and redo consecutive overlapping edits, deletion and insertion using UTF-16 offsets', () => {
  const h = create()
  const original = '🥥\\title{A}\n末尾'
  let text = original
  function replace(start, before, after) {
    assert.equal(text.slice(start, start + before.length), before)
    text = text.slice(0,start) + after + text.slice(start + before.length)
  }
  function change(start, before, after) {
    replace(start, before, after)
    assert.ok(h.record({...doc, start, before, after}))
    return text
  }
  function replay(dir) {
    assert.ok(h.can(dir, doc))
    const range = h.peek(dir, {...doc,text})
    assert.equal(range.end, range.start + range.expected.length)
    replace(range.start, range.expected, range.replacement)
    assert.ok(h.commit(dir))
    return text
  }
  const first = change(text.indexOf('A'), 'A', '标题\nB')
  const second = change(2, '\\title{标题\nB}\n', '')
  const third = change(2, '', '前言')
  assert.equal(replay('undo'), second)
  assert.equal(replay('undo'), first)
  assert.equal(replay('undo'), original)
  assert.equal(h.can('undo',doc), false)
  assert.equal(replay('redo'), first)
  assert.equal(replay('redo'), second)
  assert.equal(replay('redo'), third)
  assert.equal(h.can('redo',doc), false)
})

test('never apply a history entry to a different project, file or changed range', () => {
  const h = create()
  const current = {...doc,text:'  x³'}
  h.record(edit)
  for (const other of [{...current, owner:{...doc.owner}}, {...current, filename:'other.tex'}]) {
    assert.equal(h.can('undo',other), false)
    assert.equal(h.peek('undo',other), null)
  }
  for (const text of [' x³','  x⁴','  x',null])
    assert.equal(h.peek('undo',{...doc,text}), null)
  assert.equal(h.peek('constructor',current), null)
  assert.deepEqual(h.peek('undo',current), {start:2,end:4,expected:'x³',replacement:'x²'})
  h.record({...edit, filename:'other.tex'})
  assert.equal(h.can('undo',doc), false)
  assert.equal(h.commit('undo'), false)
  assert.ok(h.peek('undo',{...current,filename:'other.tex'}))
  assert.ok(h.commit('undo'))
  assert.equal(h.can('undo',{...doc,filename:'other.tex'}), false)
})

test('only commit a verified edit once, invalidate redo on a new branch', () => {
  const h = create()
  const current = {...doc,text:'  x³'}
  h.record(edit)
  assert.equal(h.commit('undo'), false)
  const range = h.peek('undo',current)
  range.replacement = 'changed preview'
  assert.equal(h.peek('undo',current).replacement,'x²')
  assert.equal(h.commit('redo'), false)
  assert.ok(h.commit('undo'))
  assert.equal(h.commit('undo'), false)
  assert.ok(h.peek('redo',{...doc,text:'  x²'}))
  h.record({...edit,after:'x⁴'})
  assert.equal(h.can('redo',doc), false)
  assert.equal(h.commit('redo'), false)
  assert.ok(h.peek('undo',{...doc,text:'  x⁴'}))
  h.clear()
  assert.equal(h.commit('undo'), false)
  assert.equal(h.can('undo',doc), false)
})

test('empty ranges must be within bounds and invalid writes drop older offsets', () => {
  const h = create()
  h.record({...edit,after:''})
  assert.deepEqual(h.peek('undo',{...doc,text:'  '}), {start:2,end:2,expected:'',replacement:'x²'})
  assert.equal(h.peek('undo',{...doc,text:' '}), null)
  assert.equal(h.commit('undo'), false)
  for (const args of [{owner:null},{filename:''},{start:-1},{start:1.5},{after:null},{before:'a'.repeat(12001)}]) {
    h.record(edit)
    assert.equal(h.record({...edit,...args}), false)
    assert.equal(h.can('undo',doc), false)
  }
})

test('retention is bounded even for many short edits', () => {
  const h = create()
  for (let i = 0; i < 100; i++)
    assert.ok(h.record({...doc, start:0, before:String(i), after:String(i+1)}))
  for (let i = 100; i > 68; i--) {
    assert.equal(h.peek('undo',{...doc,text:String(i)}).replacement,String(i-1))
    assert.ok(h.commit('undo'))
  }
  assert.equal(h.can('undo',doc), false)
})

test('manual overrides and private rewrites remain private across undo and redo', () => {
  const h = create()
  h.record({...edit,privateEdit:true})
  assert.ok(h.peek('undo',{...doc,text:'  x³'}).privateEdit)
  h.commit('undo')
  assert.ok(h.peek('redo',{...doc,text:'  x²'}).privateEdit)
})
