'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const {match,physical} = require('../../frontend/js/voice-figure-lookup')

const first = {label:'fig:alpha',line:5,captionLine:9,endLine:11,path:'img.tex',caption:'Alpha'}
const second = {label:'',caption:'Long title',shortCaption:'Beta'}
const index = {figures:[first,second]}
const rows = [
  {number:'7',label:'fig:alpha',page:'ii',caption:'Alpha'},
  {number:'8',label:'',page:'ii',caption:'Beta'}
]

test('printed number, list order, page ordinal and uncompiled source order stay distinct',() => {
  assert.equal(match(index,rows,{figure:1}),null)
  assert.equal(match(index,rows,{figure:7}).source,first)
  assert.equal(match(index,rows,{figure:8}).source,second)
  assert.equal(match(index,rows,{ordinal:1}).number,7)
  assert.equal(match(index,rows,{page:3,ordinal:1}),null)
  assert.deepEqual(match(index,[],{ordinal:2}),{source:second})
  assert.equal(match(index,[],{figure:1}),null)
})

test('reject ambiguous captions and duplicate labels, and never guess after a partial traversal',() => {
  assert.equal(match(index,[...rows,rows[0]],{figure:7}).ambiguous,true)
  assert.equal(match({figures:[first,first]},rows,{figure:7}),null)
  assert.equal(match({figures:[second,second]},rows,{figure:8}),null)
  const incomplete = {...index,partial:true}
  assert.equal(match(incomplete,[],{ordinal:1}),null)
  assert.equal(match(incomplete,rows,{figure:8}),null)
  assert.equal(match(incomplete,rows,{figure:7}).source,first)
  assert.equal(match(incomplete,[{...rows[0],caption:'Other'}],{figure:7}),null)
})

test('suppressing the first list entry cannot make the second float the first',() => {
  const short = rows.slice(1)
  assert.deepEqual(match(index,short,{ordinal:1}),{source:first})
  assert.equal(match(index,short,{ordinal:2}).source,second)
  assert.equal(match(index,short,{ordinal:2}).number,8)
  assert.equal(match({...index,partial:true},short,{ordinal:1}),null)
})

test('float moves independently from body text, and conflicting physical pages abstain',() => {
  const map = {'img.tex':[[4,2,0,0],[6,3,70,90],[9,3,72,130],[12,2,0,0]]}
  assert.deepEqual(physical(first,map,3),{page:3,points:[[72,130]]})
  assert.equal(physical(first,map,2),null)
  assert.equal(physical(first,{'img.tex':[[4,2,0,0]]},3),null)
  map['img.tex'].push([10,2,0,0])
  assert.equal(physical(first,map,3),null)
})

test('a repeated number needs a unique physical page, a global ordinal survives follow-up',() => {
  const repeated = [rows[0],{...rows[1],number:'7'}]
  const target = {figure:7,page:4}
  const locate = f=>({page:f===first ? 2 : 4})
  assert.equal(match(index,repeated,{figure:7},locate).ambiguous,true)
  assert.equal(match(index,repeated,target,locate).source,second)
  assert.equal(match(index,repeated,target,()=>({page:4})).ambiguous,true)
  assert.equal(match(index,repeated,target,f=>f===second ? {page:4} : null).ambiguous,true)
  assert.equal(match(index,repeated,{ordinal:2}).ordinal,2)
  assert.equal(match(index,repeated,{ordinal:2}).source,second)
})
