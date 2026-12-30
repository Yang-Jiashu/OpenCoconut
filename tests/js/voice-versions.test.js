'use strict'
const {test} = require('node:test')
const assert = require('node:assert/strict')
const {dispatch,protocol} = require('../../frontend/js/voice-tools')
const {resolve} = require('../../frontend/js/voice-versions')

test('file version commands require native hands-free consent and exact schema', () => {
  const actions = {version:(...args) => args}
  const input = {action:'restore',title:'送审前'}
  for (const opts of [{},{microphone:true},{confirm:true}])
    assert.ok(dispatch(actions,'file_version',input,protocol(false,opts).tools).error)
  const enabled = protocol(true,{microphone:true,confirm:true}).tools
  const run = args => dispatch(actions,'file_version',args,enabled)
  assert.deepEqual(run(input),['restore','送审前'])
  assert.deepEqual(run({action:'previous',title:''}),['previous',''])
  for (const args of [{...input,title:'  '},{...input,title:'x'.repeat(81)},{...input,title:'x\ny'},
    {...input,action:'undo_restore'},{...input,action:'delete'},{...input,key:'k'}]) assert.ok(run(args).error)
  for (const phrase of ['别恢复到上一版','撤销回滚吗','如果我说恢复到上一版'])
    assert.ok(dispatch(actions,'history_edit',{phrase},enabled).error)
})

test('choose exact, unique names and a previous revision with different bytes', () => {
  const a = {named:true,title:'送审前',current:false}, b = {named:false,current:true,title:'送审前'}
  assert.equal(resolve([b,a],'restore','送审前').item,a)
  assert.equal(resolve([b,b,a],'previous','').item,a)
  assert.equal(resolve([b,a,{...a,compiled:true}],'compiled','').item.compiled,true)
  assert.throws(() => resolve([a,b],'compiled',''),/编译通过/)
  assert.throws(() => resolve([a,a],'restore','送审前'),/同名/)
  assert.throws(() => resolve([a],'restore','送审'),/没有找到/)
  assert.throws(() => resolve([b],'previous',''),/上一版/)
  assert.throws(() => resolve([a],'undo_restore',''),/没有可撤销/)
})
