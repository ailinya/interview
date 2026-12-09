import assert from 'node:assert/strict'
import { test } from 'node:test'

test('article reads and saves carry the exact next ETag and scoped account headers', async (t) => {
  const { createAccountRequests } = await import('../src/services/apiClient.ts')
  const { createCollectionApi } = await import('../src/features/collection/collectionApi.ts')
  const responses = ['"v1"', '"v2"']
  const fetch = t.mock.method(globalThis, 'fetch', async () =>
    Response.json({ id: 'article' }, { headers: { ETag: responses.shift() } }))
  const account = createAccountRequests({ userId: 'owner', accessToken: 'token', onInvalidated() {} })
  const api = createCollectionApi(account.request)
  const { etag } = await api.article('article')
  assert.equal(etag, '"v1"')
  const saved = await api.saveArticle('article', { title: '笔记', markdown: '# 新正文' }, etag)
  assert.equal(saved.etag, '"v2"')
  const [path, options] = fetch.mock.calls[1].arguments
  assert.equal(path, '/api/v1/articles/article')
  assert.equal(options.method, 'PATCH')
  assert.equal(options.headers.get('If-Match'), '"v1"')
  assert.equal(options.headers.get('Authorization'), 'Bearer token')
  assert.equal(options.headers.get('X-Expected-User-Id'), 'owner')
  assert.deepEqual(JSON.parse(options.body), { title: '笔记', markdown: '# 新正文' })
})

test('material pagination keeps filters and article import pins the selected version and folder', async () => {
  const { createCollectionApi } = await import('../src/features/collection/collectionApi.ts')
  const calls = []
  const api = createCollectionApi(async (...args) => calls.push(args))
  await api.materials('事务', true, 'next+page')
  await api.importArticle('note', { articleVersionId: 'v1', knowledgeBaseId: 'base', folderId: 'folder' }, 'same-request')
  const [path, query] = calls[0][0].split('?')
  assert.equal(path, '/collected-materials')
  assert.deepEqual(Object.fromEntries(new URLSearchParams(query)), {
    limit: '20', q: '事务', favorite: 'true', cursor: 'next+page',
  })
  assert.deepEqual(calls[1], ['/articles/note/imports', {
    method: 'POST', idempotencyKey: 'same-request',
    body: { articleVersionId: 'v1', knowledgeBaseId: 'base', folderId: 'folder' },
  }])
})

test('article formatting preserves fenced code and Markdown hard breaks', async () => {
  const { formatMarkdown, editMarkdown } = await import('../src/features/collection/organization/markdownEditing.ts')
  const text = '\n#   标题\r\n\r\n\r\n段落  \r\n换行\r\n\r\n```js\r\n  let x = 1;  \r\n\r\n\r\n```\r\n\r\n'
  assert.equal(formatMarkdown(text), '# 标题\n\n段落  \n换行\n\n```js\n  let x = 1;  \n\n\n```\n')
  assert.equal(editMarkdown('首行\n次行', 0, 5, 'ordered').value, '1. 首行\n2. 次行')
  assert.equal(editMarkdown('正文', 0, 2, 'bold').value, '**正文**')
})

test('reformatting an unfinished fenced block leaves its existing code whitespace intact', async () => {
  const { formatMarkdown } = await import('../src/features/collection/organization/markdownEditing.ts')
  assert.equal(formatMarkdown('#   标题\n\n~~~text\n  body  \n\n'), '# 标题\n\n~~~text\n  body  \n\n')
})

test('stale article saves surface a 412 without an automatic overwrite', async (t) => {
  const { createAccountRequests } = await import('../src/services/apiClient.ts')
  const { createCollectionApi } = await import('../src/features/collection/collectionApi.ts')
  const fetch = t.mock.method(globalThis, 'fetch', async () =>
    new Response(JSON.stringify({ code: 'ARTICLE_VERSION_CONFLICT' }), {
      status: 412, headers: { 'Content-Type': 'application/problem+json' },
    }))
  const account = createAccountRequests({ userId: 'owner', accessToken: 'token', onInvalidated() {} })
  await assert.rejects(createCollectionApi(account.request).saveArticle('note', {
    title: '草稿', markdown: '本地正文',
  }, '"old"'), { status: 412, code: 'ARTICLE_VERSION_CONFLICT' })
  assert.equal(fetch.mock.callCount(), 1)
})

test('retry keeps the original collection ID and batch delete uses distinct explicit scopes', async () => {
  const { createCollectionApi } = await import('../src/features/collection/collectionApi.ts')
  const requests = []
  const api = createCollectionApi(async (...args) => requests.push(args))
  await api.retryCollection('collection-id', 'retry-key')
  await api.deleteArticles({ scope: 'selected', articleIds: ['article-1', 'article-2'] }, 'selection-key')
  await api.deleteArticles({ scope: 'all' }, 'all-key')
  assert.deepEqual(requests, [
    ['/collection-tasks/collection-id/retry', { method: 'POST', idempotencyKey: 'retry-key' }],
    ['/articles/batch-delete', { method: 'POST', body: {
      scope: 'selected', articleIds: ['article-1', 'article-2'],
    }, idempotencyKey: 'selection-key' }],
    ['/articles/batch-delete', { method: 'POST', body: { scope: 'all' }, idempotencyKey: 'all-key' }],
  ])
})
