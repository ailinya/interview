import type { ApiRequest } from '../../services/apiClient'
import type { DocumentLocation, JobFailure, JobStatus } from '../library/knowledge-base/documentApi'

export type Page<T> = { items: T[]; nextCursor: string | null }
export type CollectionInput =
  | { inputType: 'url'; url: string }
  | { inputType: 'keywords'; keywords: string }
  | { inputType: 'goal'; goal: string }

export type CollectionTask = {
  id: string
  input: CollectionInput
  status: JobStatus
  resultStatus: 'complete' | 'partial' | 'empty' | null
  materialCount: number
  failedSourceCount: number
  failure: JobFailure | null
  createdAt: string
  updatedAt: string
}

export type ToolCall = {
  id: string
  sequence: number
  toolName: string
  status: 'running' | 'succeeded' | 'failed'
  elapsedMs: number | null
  sourceUrl: string | null
  summary: string | null
  failure: JobFailure | null
  startedAt: string
}

export type MaterialSummary = {
  id: string
  sourceUrl: string
  sourceName: string | null
  title: string
  summary: string
  tags: string[]
  publishedAt: string | null
  collectedAt: string
  favorite: boolean
}

export type Material = MaterialSummary & { bodyText: string }
export type OrganizationInput = {
  materialIds: string[]
  title?: string
  instructions?: string
  focus?: string
  outline?: string[]
}
export type OrganizationTask = {
  id: string
  status: JobStatus
  articleId: string | null
  failure: JobFailure | null
  createdAt: string
  updatedAt: string
}
export type ArticleSummary = {
  id: string
  title: string
  summary: string
  currentVersionId: string
  createdAt: string
  updatedAt: string
}
export type ArticleSource = { materialId: string; title: string; url: string }
export type Article = ArticleSummary & { markdown: string; sources: ArticleSource[] }
export type ArticleVersionSummary = {
  id: string
  articleId: string
  version: number
  title: string
  createdAt: string
}
export type ArticleVersion = ArticleVersionSummary & { summary: string; markdown: string; sources: ArticleSource[] }
export type ArticleEdits = { title: string; markdown: string }
export type ArticleSnapshot = { article: Article; etag: string }
type ArticleDeletion = { scope: 'selected'; articleIds: string[] } | { scope: 'all' }

const collection = '/collection-tasks'
const materials = '/collected-materials'
const organizations = '/material-organizations'
const articles = '/articles'
const at = (path: string, id: string) => `${path}/${encodeURIComponent(id)}`

export type CollectionApi = ReturnType<typeof createCollectionApi>

export function createCollectionApi(request: ApiRequest) {
  function list<T>(path: string, cursor: string | null, signal?: AbortSignal,
    filters: Record<string, string> = {}, limit = 20) {
    const query = new URLSearchParams({ limit: String(limit), ...filters })
    if (cursor) query.set('cursor', cursor)
    return request<Page<T>>(`${path}?${query}`, { signal })
  }

  async function readArticle(id: string, options: Parameters<ApiRequest>[1]): Promise<ArticleSnapshot> {
    let etag: string | null = null
    const article = await request<Article>(at(articles, id), {
      ...options, onResponseHeaders: (headers) => { etag = headers.get('ETag') },
    })
    if (!etag || !/^"[^"]*"$/.test(etag)) throw new Error('文章响应缺少有效的版本标识')
    return { article, etag }
  }

  return {
    collections: (cursor: string | null, signal?: AbortSignal) => list<CollectionTask>(collection, cursor, signal),
    collect: (body: CollectionInput, idempotencyKey: string) =>
      request<CollectionTask>(collection, { method: 'POST', idempotencyKey, body }),
    collection: (id: string, signal?: AbortSignal) => request<CollectionTask>(at(collection, id), { signal }),
    retryCollection: (id: string, idempotencyKey: string) =>
      request<CollectionTask>(`${at(collection, id)}/retry`, { method: 'POST', idempotencyKey }),
    tools: (id: string, cursor: string | null, signal?: AbortSignal) =>
      list<ToolCall>(`${at(collection, id)}/tool-calls`, cursor, signal, {}, 100),
    candidates: (id: string, cursor: string | null, signal?: AbortSignal) =>
      list<MaterialSummary>(`${at(collection, id)}/materials`, cursor, signal, {}, 100),
    materials: (query: string, favorite: boolean, cursor: string | null, signal?: AbortSignal) =>
      list<MaterialSummary>(materials, cursor, signal, {
        ...(query.trim() ? { q: query.trim() } : {}),
        ...(favorite ? { favorite: 'true' } : {}),
      }),
    material: (id: string, signal?: AbortSignal) => request<Material>(at(materials, id), { signal }),
    favorite: (id: string, favorite: boolean, signal?: AbortSignal) =>
      request<MaterialSummary>(at(materials, id), { method: 'PATCH', body: { favorite }, signal }),
    organize: (body: OrganizationInput, idempotencyKey: string) =>
      request<OrganizationTask>(organizations, { method: 'POST', idempotencyKey, body }),
    organization: (id: string, signal?: AbortSignal) =>
      request<OrganizationTask>(at(organizations, id), { signal }),
    retryOrganization: (id: string, idempotencyKey: string) =>
      request<OrganizationTask>(`${at(organizations, id)}/retry`, { method: 'POST', idempotencyKey }),
    articles: (query: string, cursor: string | null, signal?: AbortSignal) =>
      list<ArticleSummary>(articles, cursor, signal, query.trim() ? { q: query.trim() } : {}),
    article: (id: string, signal?: AbortSignal) => readArticle(id, { signal }),
    saveArticle: (id: string, body: ArticleEdits, ifMatch: string, signal?: AbortSignal) =>
      readArticle(id, { method: 'PATCH', body, ifMatch, signal }),
    deleteArticle: (id: string) => request<void>(at(articles, id), { method: 'DELETE' }),
    deleteArticles: (body: ArticleDeletion, idempotencyKey: string) =>
      request<{ deletedCount: number }>(`${articles}/batch-delete`, { method: 'POST', body, idempotencyKey }),
    versions: (id: string, cursor: string | null, signal?: AbortSignal) =>
      list<ArticleVersionSummary>(`${at(articles, id)}/versions`, cursor, signal),
    version: (id: string, versionId: string, signal?: AbortSignal) =>
      request<ArticleVersion>(at(`${at(articles, id)}/versions`, versionId), { signal }),
    importArticle: (id: string, body: DocumentLocation & { articleVersionId: string }, idempotencyKey: string) =>
      request<{ documentId: string; jobId: string }>(
        `${at(articles, id)}/imports`, { method: 'POST', body, idempotencyKey },
      ),
  }
}
