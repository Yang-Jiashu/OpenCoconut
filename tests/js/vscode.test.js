const {test} = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const {mainFile,errors,newer} = require('../../vscode/common')
const root = path.resolve('project'), main = path.join(root,'main.tex'), chapter = path.join(root,'sections','intro.tex')

test('main file magic comments stay in the trusted workspace',()=>{
  assert.equal(mainFile(chapter,'% !TeX root = ../main.tex\nText',root),main)
  assert.equal(mainFile(chapter,'Text',root),chapter)
  assert.throws(()=>mainFile(main,'% !TeX root = ../other.tex',root))
  assert.throws(()=>mainFile(main,'% !TeX root = preview.pdf',root))
})
test('compiler errors use zero-based lines and exclude unrelated files',()=>{
  assert.deepEqual(errors(main,'error: ./sections/intro:4: Undefined control sequence\nerror: ../other.tex:8: ignored'),
    [{file:chapter,line:3,message:'Undefined control sequence'}])
})
test('extension checks only newer stable tags',()=>{
  assert.ok(newer('v1.10.0','1.9.1'))
  for (const tag of ['v0.0.1','v0.1.0','v2.0.0-rc1','v2.1','v01.0.0','v../file']) assert.ok(!newer(tag,'0.1.0'))
})
