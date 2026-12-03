import assert from 'node:assert/strict'
import { test } from 'node:test'

test('citation preview sends both version and chunk through the account request', async () => {
  const { createDocumentApi } = await import('../src/features/library/knowledge-base/documentApi.ts')
  const requests = []
  const api = createDocumentApi(async (...args) => { requests.push(args) })
  const signal = new AbortController().signal
  await api.preview('doc/1', signal, { documentVersionId: 'version 2', chunkId: 'chunk#3' })
  assert.deepEqual(requests, [[
    '/documents/doc%2F1/preview?documentVersionId=version+2&chunkId=chunk%233', { signal },
  ]])
})

test('only valid explicit citation numbers become inline links, including repeated numbers', async () => {
  const { splitCitationContent } = await import('../src/features/library/knowledge-chat/citationContent.ts')
  const first = { id: 'two', number: 2 }
  const legacy = { id: 'legacy' }
  assert.deepEqual(splitCitationContent('来源[2]。旧[1]，重复[2]\n[2 ', [first, legacy]), [
    '来源', first, '。旧[1]，重复', first, '\n[2 ',
  ])
  assert.deepEqual(splitCitationContent('[2 ', [first]), ['[2 '])
})

test('exact offsets select the intended repeat and preserve CRLF and UTF-16 positions', async () => {
  const { findCitationText } = await import('../src/features/library/knowledge-base/citationText.ts')
  const source = '😀\r\n第二行。\r\n第二行。'
  const excerpt = '第二行。'
  const start = source.lastIndexOf(excerpt)
  assert.deepEqual(findCitationText(source, excerpt, { startOffset: start, endOffset: start + excerpt.length }),
    { start, end: start + excerpt.length })
  assert.equal(findCitationText(source, excerpt), undefined)
})

test('wrapped PDF text can be located across text items and ambiguous matches are omitted', async () => {
  const { findCitationText } = await import('../src/features/library/knowledge-base/citationText.ts')
  assert.deepEqual(findCitationText('标题\nAgentic\nRAG 介绍\n后文', 'Agentic RAG 介绍'), { start: 3, end: 17 })
  assert.equal(findCitationText('Agentic RAG\nAgentic\nRAG', 'Agentic RAG'), undefined)
})
