import assert from 'node:assert/strict'
import { test } from 'node:test'

const userId = '00000000-0000-4000-8000-000000000001'
const accessToken = 'header.payload.signature'

test('business mutations omit cookies and encode JSON, including empty responses', async (t) => {
  const { apiRequest } = await import('../src/services/apiClient.ts')
  const fetch = t.mock.method(globalThis, 'fetch', async () => new Response(null, { status: 204 }))
  assert.equal(await apiRequest('/auth/logout', { method: 'POST' }), undefined)
  assert.equal(fetch.mock.calls[0].arguments[0], '/api/v1/auth/logout')
  assert.equal(fetch.mock.calls[0].arguments[1].credentials, 'omit')
  assert.equal(fetch.mock.calls[0].arguments[1].cache, 'no-store')
  await apiRequest('/knowledge-bases', { method: 'POST', body: { name: '复习资料' } })
  const options = fetch.mock.calls[1].arguments[1]
  assert.equal(new Headers(options.headers).get('Content-Type'), 'application/json')
  assert.deepEqual(JSON.parse(options.body), { name: '复习资料' })
})

test('Problem Details preserves status, business code, and field errors', async (t) => {
  const { ApiError, apiRequest, describeApiError } = await import('../src/services/apiClient.ts')
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    type: 'urn:zhiyu:problem:validation-failed',
    title: '请求参数不合法',
    status: 422,
    code: 'VALIDATION_FAILED',
    errors: [{ location: 'body', field: 'name', message: '请输入有效名称' }],
  }, { status: 422, headers: { 'Content-Type': 'application/problem+json' } }))
  await assert.rejects(apiRequest('/knowledge-bases', { method: 'POST', body: {} }), (error) => {
    assert.ok(error instanceof ApiError)
    assert.equal(error.status, 422)
    assert.equal(error.code, 'VALIDATION_FAILED')
    assert.deepEqual(error.fieldErrors, [{ location: 'body', field: 'name', message: '请输入有效名称' }])
    assert.equal(describeApiError(error), '请检查输入内容')
    return true
  })
})

test('protected requests and logout pin the Bearer token and account, while restore only pins the token', async (t) => {
  const { apiRequest, createAccountRequests } = await import('../src/services/apiClient.ts')
  const fetch = t.mock.method(globalThis, 'fetch', async () => new Response(null, { status: 204 }))
  const account = createAccountRequests({ userId, accessToken, onInvalidated() {} })
  await account.request('/knowledge-bases')
  await account.request('/knowledge-bases', { method: 'POST', body: { name: '复习资料' } })
  await account.request('/auth/logout', { method: 'POST' })
  await apiRequest('/auth/me', { accessToken })
  const authHeaders = fetch.mock.calls.map(({ arguments: [, options] }) => new Headers(options.headers))
  assert.deepEqual(authHeaders.map((headers) => headers.get('Authorization')), Array(4).fill('Bearer ' + accessToken))
  assert.deepEqual(authHeaders.map((headers) => headers.get('X-Expected-User-Id')), [userId, userId, userId, null])
})

test('a late success from a closed account cannot update the workspace', async (t) => {
  const { createAccountRequests } = await import('../src/services/apiClient.ts')
  let complete
  t.mock.method(globalThis, 'fetch', () => new Promise((resolve) => { complete = resolve }))
  let expired = 0
  const oldAccount = createAccountRequests({ userId, accessToken, onInvalidated: () => { expired += 1 } })
  const pending = oldAccount.request('/knowledge-bases')
  oldAccount.close()
  complete(Response.json({ items: [{ id: 'old-account' }], nextCursor: null }))
  await assert.rejects(pending, { name: 'AbortError' })
  assert.equal(expired, 0)
})

test('only a live account request can trigger expiry and it happens once', async (t) => {
  const { createAccountRequests } = await import('../src/services/apiClient.ts')
  let expired = 0
  const account = createAccountRequests({ userId, accessToken, onInvalidated: () => { expired += 1 } })
  t.mock.method(globalThis, 'fetch', async () => new Response(null, { status: 401 }))
  const results = await Promise.allSettled([account.request('/knowledge-bases'), account.request('/knowledge-bases')])
  assert.deepEqual(results.map((result) => result.status), ['rejected', 'rejected'])
  assert.equal(expired, 1)
})

test('token replacement blocks an old scope before it sends a mutation', async (t) => {
  const { createAccountRequests } = await import('../src/services/apiClient.ts')
  const fetch = t.mock.method(globalThis, 'fetch', async () => new Response(null, { status: 204 }))
  let invalidations = 0
  const account = createAccountRequests({
    userId, accessToken, isCurrent: () => false, onInvalidated: () => { invalidations += 1 },
  })
  await assert.rejects(account.request('/knowledge-bases', { method: 'POST', body: { name: '旧操作' } }), { name: 'AbortError' })
  assert.equal(fetch.mock.calls.length, 0)
  assert.equal(invalidations, 1)
})

test('a late completed request is discarded if another tab replaces its token', async (t) => {
  const { createAccountRequests } = await import('../src/services/apiClient.ts')
  let currentToken = accessToken
  let resolve
  t.mock.method(globalThis, 'fetch', () => new Promise((done) => { resolve = done }))
  let invalidations = 0
  const account = createAccountRequests({
    userId, accessToken, isCurrent: () => currentToken === accessToken, onInvalidated: () => { invalidations += 1 },
  })
  const pending = account.request('/knowledge-bases')
  currentToken = 'new-token'
  resolve(Response.json({ items: [{ id: 'old-library' }], nextCursor: null }))
  await assert.rejects(pending, { name: 'AbortError' })
  assert.equal(invalidations, 1)
})

test('only the current token is removed when expiry or logout completes', async () => {
  const { createTokenStorage } = await import('../src/features/auth/tokenStorage.ts')
  const values = new Map()
  const store = createTokenStorage(() => ({
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, token) => values.set(key, token),
    removeItem: (key) => values.delete(key),
  }))
  store.write('old-token')
  store.write('new-token')
  assert.equal(store.clearIfCurrent('old-token'), false)
  assert.equal(store.read(), 'new-token')
  assert.equal(store.clearIfCurrent('new-token'), true)
  assert.equal(store.read(), null)
})

test('token handling keeps the current tab usable when browser storage fails', async () => {
  const { createTokenStorage } = await import('../src/features/auth/tokenStorage.ts')
  const blocked = createTokenStorage(() => { throw new Error('Storage access denied') })
  assert.equal(blocked.read(), null)
  blocked.write(accessToken)
  assert.equal(blocked.read(), accessToken)
  assert.equal(blocked.clearIfCurrent(accessToken), true)
  assert.equal(blocked.read(), null)
  const quotaExceeded = createTokenStorage(() => ({
    getItem: () => 'older-token',
    setItem() { throw new Error('Storage write blocked') },
    removeItem() { throw new Error('Storage write blocked') },
  }))
  quotaExceeded.write(accessToken)
  assert.equal(quotaExceeded.read(), accessToken)
})

test('directory search follows server cursors with the same parent and query', async () => {
  const { createKnowledgeApi } = await import('../src/features/library/knowledge-base/knowledgeApi.ts')
  const requests = []
  const request = async (path) => {
    const url = new URL(path, 'http://localhost')
    requests.push(url)
    return url.pathname.endsWith('/folders') && !url.searchParams.has('cursor')
      ? { items: [{ id: 'folder-1' }], nextCursor: 'next/+page=' }
      : { items: [{ id: url.pathname.endsWith('/folders') ? 'folder-2' : 'doc-1' }], nextCursor: null }
  }
  const api = createKnowledgeApi(request)
  assert.deepEqual(await api.directory('base-x', 'parent-y', ' RAG 技术 ', new AbortController().signal), {
    folders: [{ id: 'folder-1' }, { id: 'folder-2' }],
    documents: [{ id: 'doc-1' }],
  })
  assert.deepEqual(requests.map((url) => url.pathname).sort(), [
    '/knowledge-bases/base-x/documents',
    '/knowledge-bases/base-x/folders',
    '/knowledge-bases/base-x/folders',
  ])
  for (const url of requests) {
    assert.equal(url.searchParams.get('folderId'), 'parent-y')
    assert.equal(url.searchParams.get('q'), 'RAG 技术')
  }
  assert.equal(requests.find((url) => url.searchParams.has('cursor')).searchParams.get('cursor'), 'next/+page=')
})

test('root reads omit the folder filter and creation sends a nullable parent', async () => {
  const { createKnowledgeApi } = await import('../src/features/library/knowledge-base/knowledgeApi.ts')
  const requests = []
  const api = createKnowledgeApi(async (path, options) => {
    requests.push([new URL(path, 'http://localhost'), options])
    return { items: [], nextCursor: null }
  })
  await api.directory('base-x', null, '', new AbortController().signal)
  assert.equal(requests.every(([url]) => !url.searchParams.has('folderId') && !url.searchParams.has('q')), true)
  await api.createFolder('base-x', null, '根目录文件夹')
  assert.deepEqual(requests.at(-1)[1].body, { parentFolderId: null, name: '根目录文件夹' })
})
