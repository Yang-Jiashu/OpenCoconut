'use strict'
// A document address names a rendered object, not an edit range. The caller
// owns the document and edition IDs and any separate, verified source link.
;(() => {
  const positive = n => Number.isSafeInteger(n) && n > 0
  const rect = box => Array.isArray(box) && box.length === 4 &&
    box.every(n => Number.isFinite(n) && n >= 0 && n <= 1) && box[0] < box[2] && box[1] < box[3]
  const inside = (box,parent) => box.every((n,i)=>i<2 ? n >= parent[i]-1e-6 : n <= parent[i]+1e-6)
  const unit = [0,0,1,1]
  const copy = box => Object.freeze(box.slice())
  const regions = {'top-left':'左上角','top-right':'右上角','bottom-left':'左下角','bottom-right':'右下角',
    top:'上方',bottom:'下方',left:'左侧',right:'右侧',center:'中间'}

  function matchesRegion(box,parent,region) {
    if (!Object.hasOwn(regions,region) || !inside(box,parent) || box.every((v,i) => v === parent[i])) return false
    // Allow the crop to overlap the midline for context. Its centre must
    // still fall in the requested part of this object, not of the sheet.
    const x = ((box[0]+box[2])/2-parent[0])/(parent[2]-parent[0])
    const y = ((box[1]+box[3])/2-parent[1])/(parent[3]-parent[1])
    if (region === 'center') return Math.abs(x-.5)<.1 && Math.abs(y-.5)<.1
    return (!region.includes('left') || x<.5) && (!region.includes('right') || x>.5) &&
      (!region.includes('top') || y<.5) && (!region.includes('bottom') || y>.5)
  }

  // An explicit physical page always constrains retrieval before any source
  // lookup. A compiled SyncTeX point may locate a caption, never a logo.
  const documentLabels = {link:'链接',text:'指定文字',bibliography:'参考文献',citation:'正文首次引用',
    citationEntry:'首次引用对应的文献条目'}
  function plan(target) {
    if (target.ask === 'document' && Object.hasOwn(documentLabels,target.document?.kind))
      return {scope:target.document.kind,pixels:false,source:false,sourceFirst:false}
    const figure = !!(target.figure || target.ordinal || target.pageFigure)
    const scope = target.selection ? 'selection' : figure ? 'figure' : target.paragraph ? 'paragraph' : 'page'
    const pixels = target.ask === 'visual' || !!target.region
    const source = !pixels && ['source','asset','references','caption','explain'].includes(target.ask)
    const pageBound = !!(target.page || target.currentPage || target.pageFigure || target.selection)
    const sourceFirst = figure && !pageBound && (source || ['page','locate'].includes(target.ask))
    return {scope,pixels,source,sourceFirst}
  }

  // Store only opaque version identity and normalized top-left coordinates.
  // Never cache a canvas, user text, provider message or mutable PDF.js box.
  function bind(edition,target,hit) {
    const {scope,pixels} = plan(target)
    if (!edition || !positive(hit?.page) || target.figure && hit.figure !== target.figure || !rect(hit.box)) return null
    if (target.ask === 'document') {
      // The cited entry can be many pages away. Its page constraint is
      // attached to the marker, never checked against the destination.
      const entry = scope === 'citationEntry', reference = entry && hit.origin
      if (entry && (!positive(reference?.page) || !rect(reference.box) || hit.basis!=='destination')) return null
      const page = entry ? reference.page : hit.page
      if (!Object.hasOwn(documentLabels,scope) || hit.figure ||
          target.document.page && page!==target.document.page || target.page && page!==target.page ||
          !['annotation','text','destination','heading','outline'].includes(hit.basis)) return null
      const ordinal = target.document.ordinal
      if (ordinal!=null && (!positive(ordinal) || hit.ordinal && hit.ordinal!==ordinal)) return null
      return Object.freeze({edition,page:hit.page,scope,basis:hit.basis === 'annotation' ? 'annotation' : 'text',
        evidence:'pdf-text',objectBox:copy(hit.box),box:copy(hit.box),
        ...(ordinal ? {ordinal} : {}),...(positive(hit.index) ? {index:hit.index} : {}),
        ...(entry ? {origin:Object.freeze({page,box:copy(reference.box)})} : {})})
    }
    if (target.page && hit.page!==target.page) return null
    const figure = scope === 'figure'
    if (figure && !['graphic','caption-estimate'].includes(hit.basis)) return null
    if (!figure && (hit.figure || hit.basis === 'graphic' || hit.basis === 'caption-estimate')) return null
    const parent = figure ? hit.objectBox : target.selection?.box || unit
    if (!rect(parent)) return null
    // The whole caption and its title may sit outside the figure body.
    // A requested corner, however, must be strictly inside that body.
    if (target.region && !matchesRegion(hit.box,parent,target.region)) return null
    const basis = figure ? hit.basis : scope === 'page' ? 'page' : 'text'
    return Object.freeze({edition,page:hit.page,scope,basis,
      evidence:pixels ? 'pixels' : 'pdf-text',objectBox:copy(parent),box:copy(hit.box),
      ...(positive(hit.figure) ? {figure:hit.figure} : {}),
      ...(positive(target.ordinal) ? {ordinal:target.ordinal} : {}),
      ...(target.region ? {region:target.region} : {})})
  }
  function describe(address) {
    const {scope,page,figure,region} = address
    const parts = ['PDF 第 '+page+' 页']
    if (scope === 'figure') parts.push(figure ? '图 '+figure : '本页插图')
    if ((scope==='citation' || scope==='citationEntry') && address.ordinal) {
      const anchor = address.origin ? '第 '+address.origin.page+' 页' : ''
      parts.push(anchor+'第 '+address.ordinal+' 处引用'+(scope==='citationEntry' ? '对应的文献条目' : ''))
    } else if (Object.hasOwn(documentLabels,scope)) parts.push(documentLabels[scope])
    if (scope==='citation' && address.basis==='text') parts.push('按文中格式估计')
    if (scope === 'selection') parts.push('选中文字')
    if (region) parts.push(regions[region])
    return parts.join(' · ')
  }
  const api = {plan,bind,describe}
  if (typeof module !== 'undefined') module.exports = api
  else window.DocumentAddress = api
})()
