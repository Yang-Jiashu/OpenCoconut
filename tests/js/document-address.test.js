'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const {plan,bind,describe} = require('../../frontend/js/document-address')

test('physical pages and visual questions constrain evidence before source lookup', () => {
  const target = {figure:7,ask:'caption'}
  assert.equal(plan(target).sourceFirst,true)
  for (const location of [{page:1},{currentPage:true}]) {
    assert.deepEqual(plan({...target,...location}),{scope:'figure',pixels:false,source:true,sourceFirst:false})
  }
  for (const location of [{region:'top-right'},{ask:'visual'}]) {
    assert.deepEqual(plan({...target,...location}),{scope:'figure',pixels:true,source:false,sourceFirst:false})
  }
  assert.equal(plan({page:1,paragraph:2,ask:'text'}).scope,'paragraph')
  assert.equal(plan({selection:{},ask:'visual'}).scope,'selection')
})

test('object-relative addresses freeze only geometry and identity for the current PDF', () => {
  const target = {page:1,pageFigure:true,ask:'visual',region:'top-right'}
  const hit = {page:1,figure:7,basis:'graphic',objectBox:[.1,.6,.4,.9],box:[.24,.6,.4,.76],caption:'private'}
  const address = bind('edition-1',target,hit)
  assert.equal(describe(address),'PDF 第 1 页 · 图 7 · 右上角')
  assert.equal(address.evidence,'pixels')
  assert.equal(address.edition,'edition-1')
  for (const item of [address,address.box,address.objectBox]) assert.ok(Object.isFrozen(item))
  hit.box[0] = 0
  assert.equal(address.box[0],.24)
  assert.ok(!JSON.stringify(address).includes('private'))
})

test('a stale page, mismatched label, other corner or a sheet crop cannot stand in for a figure', () => {
  const target = {page:1,figure:7,ask:'visual',region:'top-right'}
  const hit = {page:1,figure:7,basis:'graphic',objectBox:[.1,.6,.4,.9],box:[.24,.6,.4,.76]}
  for (const patch of [{page:2},{figure:1},{basis:'page'},{objectBox:null},
    {box:[.1,.6,.2,.7]},{box:[.45,0,1,.55]},{box:hit.objectBox},{box:[NaN,0,1,1]}])
    assert.equal(bind('edition-1',target,{...hit,...patch}),null)
  assert.equal(bind('',target,hit),null)
  assert.equal(bind('edition-1',{page:1,ask:'visual'},hit),null)
})
