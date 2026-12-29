'use strict'
const {test} = require('node:test')
const assert = require('node:assert/strict')
const {tools, capture, matches, dispatch, pageImage, protocol} = require('../../frontend/js/voice-tools')

function editor(text) {
  return {text, getOption:() => false, listSelections:() => [{}],
    getCursor(end) { return {line:0,ch:end === 'from' ? 0 : this.text.length} },
    indexFromPos:p => p.ch, getRange(a,b) { return this.text.slice(a.ch,b.ch) }}
}

test('bind edits to project, file, revision and exact selected bytes', () => {
  const project = {id:1}, cm = editor('论文')
  const target = capture(cm,project,'main.tex',8)
  const check = () => matches(target,cm,project,'main.tex',8)
  assert.ok(check())
  assert.ok(!matches(target,cm,{...project},'main.tex',8))
  assert.ok(!matches(target,cm,project,'other.tex',8))
  assert.ok(!matches(target,cm,project,'main.tex',9))
  cm.text = '报告'
  assert.ok(!check())
  cm.text = '论文'
  cm.getOption = () => true
  assert.ok(!check())
})

test('limit shared ranges, support insertion and never collect surrounding text', () => {
  const cm = editor('')
  assert.equal(capture(cm,{},'m.tex',1).text, '')
  cm.text = 'private'
  cm.getCursor = () => ({line:0,ch:1})
  assert.equal(capture(cm,{},'m.tex',1).text,'')
  assert.throws(() => capture(cm,{},'run.py',1))
  assert.throws(() => capture(editor('x'.repeat(6001)),{},'m.tex',1))
  cm.listSelections = () => [{},{}]
  assert.throws(() => capture(cm,{},'m.tex',1))
})

test('only allow editor tool schemas, never model-driven approvals, sharing or desktop actions', () => {
  const names = tools.map(t => t.name)
  const actions = new Proxy({}, {get() { throw Error('reached a restricted action') }})
  for (const name of ['apply','send_page','click','run','__proto__','toString','open_file','share','delete']) {
    assert.ok(!names.includes(name))
    assert.ok(dispatch(actions,name,{}).error)
  }
  for (const [name,args] of [['compile',{force:true}],['propose_edit',{}],['propose_edit',{replacement:' '}],
    ['propose_edit',{replacement:'a'.repeat(12001)}],['propose_edit',{replacement:'x',from:0,to:10}],
    ['show_page',{page:'8'}],['go_to_line',{line:1.5}],['show_page',{page:0}],['zoom_pdf',{action:'toString'}],
    ['read_selection',{file:'secret.tex'}],['compile',null]]) {
    assert.ok(dispatch(actions,name,args).error)
  }
})

test('valid calls pass only explicit primitive arguments to each action', () => {
  const events = []
  const actions = new Proxy({}, {get:(_,key) => (...args) => events.push([key,...args])})
  dispatch(actions,'propose_edit',{replacement:'$x^2$\r\nText'})
  dispatch(actions,'show_page',{page:3})
  dispatch(actions,'go_to_line',{line:2})
  dispatch(actions,'zoom_pdf',{action:'in'})
  dispatch(actions,'compile',{})
  dispatch(actions,'get_status',{})
  dispatch(actions,'select_paragraph',{})
  dispatch(actions,'read_selection',{})
  assert.deepEqual(events,[['propose','$x^2$\nText'],['page',3],['line',2],['zoom','in'],['build'],['status'],['paragraph'],['read']])
})

test('one tool compiles and navigates, and delegation requires a scoped tool set', () => {
  const actions = {build:page => ({page}), rewrite:instruction => ({instruction}), cancelRewrite:() => 'stopped'}
  assert.deepEqual(dispatch(actions, 'compile_and_show', {page:6}), {page:6})
  for (const page of [0, -1, 1.1, '2', 2**53]) assert.ok(dispatch(actions,'compile_and_show',{page}).error)
  const args = {instruction:'精简'}
  assert.ok(dispatch(actions, 'rewrite_selection', args).error)
  assert.ok(dispatch(actions, 'cancel_rewrite', {}, protocol(false).tools).error)
  const enabled = protocol(true).tools
  for (const bad of [{...args, text:'secret'}, {}, {instruction:' '}, {instruction:'x'.repeat(601)}])
    assert.ok(dispatch(actions,'rewrite_selection',bad,enabled).error)
  assert.deepEqual(dispatch(actions, 'rewrite_selection', args, enabled), args)
  assert.equal(dispatch(actions, 'cancel_rewrite', {}, enabled), 'stopped')
  assert.ok(!protocol(false).tools.some(t => t.name === 'rewrite_selection'))
})

test('page sharing respects the channel budget and clears temporary pixels', () => {
  const source = {width:3000, height:4000}
  const canvas = {
    getContext:() => ({fillRect(){},drawImage(input){ assert.equal(input, source) }}),
    toDataURL() { return 'data:image/jpeg;base64,' + 'a'.repeat(this.height * 10) }
  }
  global.document = {createElement:() => canvas}
  try {
    assert.equal(pageImage(source,5000),undefined)
    assert.ok(pageImage(source,10000).length < 10000)
    assert.equal(canvas.height,0)
    assert.equal(canvas.width,0)
  } finally { delete global.document }
})
