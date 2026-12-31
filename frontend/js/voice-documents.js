'use strict'
// The locator and the reader share a bounded, in-memory cache for ONE project.
// Each lookup gets a new stat snapshot. File contents, parsed blocks and word
// postings have exactly the same lifetime. Nothing is written to the project.
;(() => {
  const maxFiles = 96, maxChars = 3000000
  function create({editor,read,stamps,batch}) {
    let owner, size = 0, epoch = 0
    const files = new Map()
    function drop(path) {
      const previous = files.get(path)
      if (previous) size -= previous.text.length
      files.delete(path)
    }
    function invalidate(path) {
      epoch++
      if (path) drop(path)
      else { owner = null; size = 0; files.clear() }
    }
    function open(doc,current,signal,paths = doc.files) {
      if (owner !== doc) { invalidate(); owner = doc }
      const version = epoch, list = doc.files
      const snapshot = new Map(), accessed = new Map(), prefetched = new Map()
      let loaded = false
      const check = () => {
        if (signal?.aborted || version !== epoch || doc !== owner || list !== doc.files)
          throw Error('项目已变化，请重新定位。')
      }
      // No server round-trip for an editor-only question. Batch metadata
      // checks on first access to another file, including cold dependencies.
      function stamp(path) {
        if (!snapshot.has(path)) {
          const batch = [path]
          for (const name of paths) {
            if (batch.length === maxFiles) break
            if (name !== current && name !== path && !snapshot.has(name) && /\.(tex|ltx)$/i.test(name)) batch.push(name)
          }
          const request = stamps(doc,batch,signal)
          for (const name of batch) snapshot.set(name,request)
        }
        return snapshot.get(path)
      }
      async function get(path) {
        check()
        if (!list.includes(path)) throw Error('文件不在项目中。')
        const local = path === current
        // Keep explicit non-TeX navigation (e.g. a .sty error) uncached.
        if (!local && !/\.(tex|ltx)$/i.test(path)) {
          const text = (await read(doc,path,signal)).replace(/\r\n?/g,'\n')
          check()
          return {text}
        }
        const pre = prefetched.get(path)
        prefetched.delete(path)
        const key = local ? null : pre && !snapshot.has(path) ? pre.stamp : (await stamp(path))[path]
        check()
        if (!local && (!key || typeof key !== 'string')) {
          drop(path)
          throw Error('文件不可用。')
        }
        if (!local) accessed.set(path,key)
        let entry = files.get(path)
        if (!entry || entry.stamp !== key) {
          if (!local) loaded = true
          const raw = local ? editor() : pre?.stamp === key ? pre.text : await read(doc,path,signal)
          const text = local ? raw : raw.replace(/\r\n?/g,'\n')
          check()
          if (typeof text !== 'string' || text.length > 1250000) throw Error('文件太大。')
          if (entry?.text !== text) entry = {text}
          entry.stamp = key
        }
        drop(path)
        files.set(path,entry)
        size += entry.text.length
        while (size > maxChars || files.size > maxFiles) drop(files.keys().next().value)
        return entry
      }
      // Only stage explicit scan targets: literal includes for the reader,
      // or the bounded file scope already chosen by the local locator.
      // Never speculate outside that scope or overwrite an unsaved buffer.
      // Stage cold reads in this query only. The normal version check still
      // runs for every consumed entry before any evidence can be published.
      let budget = maxFiles
      if (batch) get.prime = async paths => {
        check()
        const cold = []
        for (const name of new Set(paths)) {
          if (cold.length >= budget) break
          if (name !== current && !files.has(name) && !prefetched.has(name) &&
              /\.(tex|ltx)$/i.test(name) && list.includes(name)) cold.push(name)
        }
        if (cold.length < 2) return
        budget -= cold.length
        for (let i=0;i<cold.length;i+=32) {
          const group = cold.slice(i,i+32)
          let entries
          try { ({entries} = await batch(doc,group,signal)) }
          catch { check(); return } // Standalone reads also work with an older server.
          check()
          for (const name of group) {
            const item = entries?.[name]
            if (item?.stamp && typeof item.stamp === 'string' && typeof item.text === 'string')
              prefetched.set(name,item)
          }
        }
      }
      // Recheck reads spanning disk I/O before releasing excerpts. A warm
      // query only needs the initial batch. Delayed previews recheck on send.
      get.verify = async (force = false) => {
        check()
        if (!loaded && !force) return true
        const names = [...accessed.keys()]
        for (let i=0;i<names.length;i+=maxFiles) {
          const batch = names.slice(i,i+maxFiles)
          const latest = await stamps(doc,batch,signal)
          check()
          for (const name of batch) if (latest[name] !== accessed.get(name)) {
            drop(name)
            return false
          }
        }
        return true
      }
      return get
    }
    return {open,invalidate}
  }
  if (typeof module !== 'undefined') module.exports = {create}
  else window.VoiceDocuments = {create}
})()
