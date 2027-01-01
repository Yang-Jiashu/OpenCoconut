'use strict'
// Execution receipts describe facts checked by the editor. They cannot
// authorize a write, and contain no source, history text or model output.
;(() => {
  const terminal = new Set(['verified','cancelled','stale','failed'])
  const operations = new Set(['edit','restore','undo','redo','compile'])

  function create({snapshot,source,output,onChange = () => {}}) {
    let sequence = 0, generation = 0, latest
    // Only opaque, single-use handles live on a pending proposal. Neither
    // a copied ID nor a reconstructed review object can advance a task.
    const tickets = new WeakMap()
    const live = t => t && t.generation === generation && !terminal.has(t.stage)
    function same(t,s,checkRevision = true) {
      return t.generation === generation && t.owner === s.owner && t.session === s.session &&
        t.file === s.file && (!checkRevision || t.revision === s.revision)
    }
    function publish(t,stage,reason) {
      if (!live(t)) return t?.receipt
      t.stage = stage
      const result = {id:t.id,operation:t.operation,stage,revision:t.revision}
      if (reason) result.reason = reason
      if (t.sourceVerified) result.sourceVerified = true
      if (stage === 'verified') {
        result.pdfVerified = true
        result.pages = t.pages
        result.visible = t.visible
      }
      t.receipt = Object.freeze(result)
      // A superseded async completion may unblock its own caller, but may
      // never take over another operation's live task status.
      if (latest === t && same(t,snapshot())) onChange(t.receipt)
      return t.receipt
    }
    function begin(operation = 'edit') {
      if (!operations.has(operation)) throw Error('Invalid operation')
      const {owner,session,file,revision} = snapshot()
      latest = {id:++sequence,generation,operation,owner,session,file,revision}
      const token = Object.freeze({id:latest.id})
      tickets.set(token,latest)
      publish(latest,'preparing')
      return token
    }
    function review(token, switched = false) {
      const ticket = tickets.get(token)
      if (!live(ticket) || ticket.stage !== 'preparing' || !['edit','restore'].includes(ticket.operation)) return false
      const s = snapshot()
      // A verified mark can be defined in a class file. Rebind only at
      // proposal creation, after the caller has checked the loaded source.
      if (switched) ticket.file = s.file
      if (!same(ticket,s)) {
        publish(ticket,'stale')
        return false
      }
      latest = ticket
      publish(ticket,'review')
      return true
    }
    // Stopping a call leaves an ordinary diff for local review. Never
    // transfer its speech approval across a disconnect or a source change.
    function manual(token) {
      const ticket = tickets.get(token), s = snapshot()
      if (ticket?.stage !== 'review' || ticket.operation !== 'edit' ||
          s.owner !== ticket.owner || s.file !== ticket.file || s.revision !== ticket.revision) return
      if (same(ticket,s)) return token
      ticket.stage = 'cancelled'
      const fresh = begin()
      if (review(fresh)) return fresh
    }
    function cancel(token) {
      const ticket = tickets.get(token)
      if (['preparing','review'].includes(ticket?.stage)) publish(ticket,'cancelled')
    }
    function failed(token) {
      const t = tickets.get(token)
      if (t?.stage === 'preparing') publish(t,'failed','preflight')
    }
    function authorize(t) {
      if (!live(t)) return false
      if (t.stage !== (['undo','redo'].includes(t.operation) ? 'preparing' : 'review')) return false
      if (!same(t,snapshot())) {
        publish(t,'stale')
        return false
      }
      latest = t
      publish(t,'applying')
      return true
    }
    function applied(t,verified) {
      const s = snapshot()
      if (!live(t) || !same(t,s,false)) {
        publish(t,'stale')
        return false
      }
      const advanced = s.revision > t.revision
      t.revision = s.revision
      if (!advanced || !verified) {
        publish(t,'failed','source')
        return false
      }
      t.sourceVerified = true
      publish(t,'applied')
      return true
    }
    // Compare both untouched sides as well as the replacement. An editor
    // hook may reject or transform a command without throwing an exception.
    function replace(token,{start,before,after},write) {
      const t = tickets.get(token)
      if (!['edit','undo','redo'].includes(t?.operation) || !authorize(t)) return false
      const original = source()
      if (typeof before !== 'string' || typeof after !== 'string' ||
          !Number.isSafeInteger(start) || start < 0 || start+before.length > original.length ||
          original.slice(start,start+before.length) !== before || before === after) {
        publish(t,'failed','range')
        return false
      }
      try { write() } catch { return applied(t,false) }
      return applied(t,source() === original.slice(0,start)+after+original.slice(start+before.length))
    }
    async function restore(token,write,matches) {
      const t = tickets.get(token)
      if (t?.operation !== 'restore' || !authorize(t)) return
      try {
        const label = await write()
        if (applied(t,matches(source()))) return label
      } catch (error) {
        publish(t,'failed','restore')
        throw error
      }
    }
    async function compile(token,build,active = () => true,page) {
      const t = tickets.get(token)
      const current = () => live(t) && same(t,snapshot()) && active()
      if (!current() || t.stage !== (t.operation === 'compile' ? 'preparing' : 'applied'))
        return {stage:'stale'}
      publish(t,'building')
      let result
      try {
        await build()
        if (current()) result = await output(t.revision,current,page)
      } catch { /* A failed save, compiler or renderer is not a verified PDF. */ }
      if (!current()) {
        publish(t,'stale')
        return {stage:'stale'}
      }
      if (!result || !Number.isSafeInteger(result.pages) || result.pages < 1)
        return publish(t,'failed',result?.renderError ? 'render' : 'compile')
      t.pages = result.pages
      t.visible = !!result.visible
      return publish(t,'verified')
    }
    return {begin,review,manual,cancel,failed,replace,restore,compile,
      status:() => latest && same(latest,snapshot()) ? latest.receipt : undefined,
      reset() { generation++; latest = undefined }}
  }

  // A full build can finish before PDF.js has replaced its fallback canvas.
  // Wait for the visible sheet of the same edition. A collapsed preview has
  // only the verified full PDF; it must not claim pixels have been shown.
  function previewReady(view,valid,desired,timeout = 12000) {
    const root = view.root, doc = view.doc, edition = root.dataset.documentId
    if (!doc || !edition || !valid()) return
    const inspect = () => {
      if (!valid() || view.doc !== doc || root.dataset.documentId !== edition) return null
      const page = desired || view.proofPage()
      if (!page && (!root.clientWidth || !root.clientHeight)) return {pages:doc.numPages,visible:false}
      const sheet = root.children[page-1]
      if (desired && (!sheet || sheet.offsetTop >= root.scrollTop+root.clientHeight ||
          sheet.offsetTop+sheet.offsetHeight <= root.scrollTop)) return {renderError:true}
      if (sheet?.dataset.state === 'error') return {renderError:true}
      if (view.proof || sheet?.dataset.state !== 'ready') return
      const canvas = sheet.querySelector('canvas[data-state="ready"]')
      if (canvas && canvas.dataset.documentId === edition && canvas.dataset.renderId === root.dataset.renderId)
        return {pages:doc.numPages,visible:true}
    }
    const now = inspect()
    if (now !== undefined) return now
    return new Promise(resolve => {
      function finish(value) {
        observer.disconnect()
        clearTimeout(timer)
        root.removeEventListener('scroll',check)
        resolve(value)
      }
      function check() {
        const value = inspect()
        if (value !== undefined) finish(value)
      }
      const timer = setTimeout(() => finish(inspect() ?? {renderError:true}),timeout)
      const observer = new MutationObserver(check)
      observer.observe(root,{subtree:true,childList:true,attributes:true,attributeFilter:['data-document-id','data-state','data-render-id']})
      root.addEventListener('scroll',check,{passive:true})
    })
  }

  const api = {create,previewReady}
  if (typeof module !== 'undefined') module.exports = api
  else window.VoiceExecution = api
})()
