'use strict'
;(() => {
  // Keep only the changed ranges. The editor must clear this history on
  // unrelated writes, including native undo, since they can move an offset.
  const maxSteps = 32, maxRange = 12000
  function create() {
    const undo = [], redo = []
    let owner, filename, prepared
    const stack = dir => dir === 'undo' ? undo : dir === 'redo' ? redo : null

    function clear() {
      undo.length = redo.length = 0
      owner = filename = prepared = null
    }

    function record(edit) {
      prepared = null
      const {start, before, after} = edit || {}
      if (!edit?.owner || typeof edit.filename !== 'string' || !edit.filename ||
          !Number.isSafeInteger(start) || start < 0 ||
          typeof before !== 'string' || typeof after !== 'string' ||
          Math.max(before.length, after.length) > maxRange) {
        // An untracked write invalidates offsets for all older edits.
        clear()
        return false
      }
      if (owner !== edit.owner || filename !== edit.filename) clear()
      if (before === after) return false
      owner = edit.owner
      filename = edit.filename
      redo.length = 0
      undo.push({start, before, after, privateEdit:!!edit.privateEdit})
      if (undo.length > maxSteps) undo.shift()
      return true
    }

    function can(dir, doc) {
      return !!stack(dir)?.length && doc?.owner === owner && doc.filename === filename
    }

    function peek(dir, doc) {
      prepared = null
      if (!can(dir, doc) || typeof doc.text !== 'string') return null
      const {start, before, after, privateEdit} = stack(dir).at(-1)
      const expected = dir === 'undo' ? after : before
      const end = start + expected.length
      // slice() alone would accept an out-of-bounds empty insertion.
      if (end > doc.text.length || doc.text.slice(start, end) !== expected) return null
      prepared = dir
      return {start, end, expected, replacement:dir === 'undo' ? before : after,
        ...(privateEdit ? {privateEdit:true} : {})}
    }

    // Only the editor calls commit, synchronously after replacing the range.
    function commit(dir) {
      if (!prepared || prepared !== dir) return false
      prepared = null
      const dest = dir === 'undo' ? redo : undo
      dest.push(stack(dir).pop())
      return true
    }

    return {record, can, peek, commit, clear}
  }

  if (typeof module !== 'undefined') module.exports = {create}
  else window.VoiceHistory = {create}
})()
