import assert from 'node:assert/strict'
import { test } from 'node:test'

test('directory file actions call the protected preview, download and delete endpoints', async () => {
  const { createDocumentApi } = await import('../src/features/library/knowledge-base/documentApi.ts')
  const calls = []
  const api = createDocumentApi(async (...args) => { calls.push(args) })
  const signal = new AbortController().signal
  await api.preview('document-1', signal)
  await api.download('document-1', signal)
  await api.remove('document-1')
  assert.deepEqual(calls, [
    ['/documents/document-1/preview', { signal }],
    ['/documents/document-1/download', { signal }],
    ['/documents/document-1', { method: 'DELETE' }],
  ])
})

test('multipart uploads keep the account bearer and idempotency key without forcing a content type', async (t) => {
  const { createAccountRequests } = await import('../src/services/apiClient.ts')
  const { createDocumentApi } = await import('../src/features/library/knowledge-base/documentApi.ts')
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({
    documentId: 'document-1', jobId: 'job-1',
  }, { status: 202 }))
  const account = createAccountRequests({ userId: 'owner', accessToken: 'token', onInvalidated() {} })
  const file = new File(['# 标题'], '资料.md', { type: 'text/markdown' })
  const api = createDocumentApi(account.request)
  assert.deepEqual(await api.upload(file, { knowledgeBaseId: 'base', folderId: null }, 'key'), {
    documentId: 'document-1', jobId: 'job-1',
  })
  const [path, options] = fetch.mock.calls[0].arguments
  assert.equal(path, '/api/v1/documents')
  const headers = new Headers(options.headers)
  assert.equal(headers.get('Authorization'), 'Bearer token')
  assert.equal(headers.get('X-Expected-User-Id'), 'owner')
  assert.equal(headers.get('Idempotency-Key'), 'key')
  assert.equal(headers.get('Content-Type'), null)
  assert.equal(options.body.get('knowledgeBaseId'), 'base')
  assert.equal(options.body.get('folderId'), null)
  assert.equal(options.body.get('file').name, '资料.md')
})

test('new QA turns preserve the original question and explicit per-turn web authorization', async () => {
  const { createChatApi } = await import('../src/features/library/knowledge-chat/chatApi.ts')
  const requests = []
  const api = createChatApi(async (...args) => { requests.push(args) })
  await api.submit('chat', { question: '  保留原问题\n', scope: { type: 'document', documentId: 'doc' }, allowWeb: false }, 'key')
  assert.deepEqual(requests[0], ['/knowledge-chat/sessions/chat/turns', {
    method: 'POST', body: { question: '  保留原问题\n', scope: { type: 'document', documentId: 'doc' }, allowWeb: false },
    idempotencyKey: 'key',
  }])
})

test('progress-reporting transfers abort with their account and preserve the scoped headers', async () => {
  const { createAccountRequests } = await import('../src/services/apiClient.ts')
  const { createDocumentApi } = await import('../src/features/library/knowledge-base/documentApi.ts')
  let active
  const sentHeaders = new Headers()
  const previous = globalThis.XMLHttpRequest
  globalThis.XMLHttpRequest = class {
    upload = {}
    open(method, path) { this.method = method; this.path = path }
    setRequestHeader(name, value) { sentHeaders.set(name, value) }
    send(body) { active = this; this.body = body }
    abort() { this.onabort(); this.onloadend() }
  }
  try {
    const account = createAccountRequests({ userId: 'owner', accessToken: 'token', onInvalidated() {} })
    const api = createDocumentApi(account.request)
    const progress = []
    const pending = api.upload(new File(['# 标题'], '资料.md'), {
      knowledgeBaseId: 'base', folderId: 'folder',
    }, 'retry-key', (percent) => progress.push(percent))
    active.upload.onprogress({ lengthComputable: true, loaded: 40, total: 100 })
    assert.deepEqual(progress, [40])
    assert.equal(active.path, '/api/v1/documents')
    assert.equal(active.body.get('folderId'), 'folder')
    assert.equal(sentHeaders.get('Authorization'), 'Bearer token')
    assert.equal(sentHeaders.get('X-Expected-User-Id'), 'owner')
    assert.equal(sentHeaders.get('Idempotency-Key'), 'retry-key')
    account.close()
    await assert.rejects(pending, { name: 'AbortError' })
  } finally {
    if (previous) globalThis.XMLHttpRequest = previous
    else delete globalThis.XMLHttpRequest
  }
})
