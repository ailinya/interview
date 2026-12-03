import type { ApiRequest } from '../../../services/apiClient'
import type { Document } from './knowledgeApi'

export type JobStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'cancelled'
export type JobFailure = { code: string; message: string; retryable: boolean }
export type DocumentLocation = { knowledgeBaseId: string; folderId: string | null }
export type DocumentJob = {
  id: string
  documentId: string
  status: JobStatus
  stage: 'queued' | 'parse' | 'chunk' | 'embed' | 'vector_index' | 'text_index' | 'publish'
  progressPercent: number | null
  attempt: number
  failure: JobFailure | null
  createdAt: string
  startedAt: string | null
  finishedAt: string | null
}

type Submission = { documentId: string; jobId: string }
type DocumentUrl = { url: string }
type DocumentTextPreview = { text: string; truncated: boolean }
export type CitationDocument = { documentVersionId: string; chunkId: string }
export type CitationBox = { x: number; y: number; width: number; height: number }
export type CitationLocation = {
  excerpt: string
  pageNumber?: number
  headingPath?: string[]
  startOffset?: number
  endOffset?: number
  startLine?: number
  endLine?: number
  boxes?: CitationBox[]
}
export type DocumentPreview = (DocumentUrl | DocumentTextPreview) & { citation?: CitationLocation }

export type DocumentApi = ReturnType<typeof createDocumentApi>

export function createDocumentApi(request: ApiRequest) {
  const documents = '/documents'
  const jobs = `${documents}/jobs`
  const path = (id: string) => `${documents}/${encodeURIComponent(id)}`
  const jobPath = (id: string) => `${jobs}/${encodeURIComponent(id)}`

  return {
    upload(file: File, location: DocumentLocation, idempotencyKey: string, onUploadProgress?: (percent: number) => void) {
      const body = new FormData()
      body.set('file', file)
      body.set('knowledgeBaseId', location.knowledgeBaseId)
      if (location.folderId) body.set('folderId', location.folderId)
      return request<Submission>(documents, { method: 'POST', body, idempotencyKey, onUploadProgress })
    },
    detail: (id: string, signal?: AbortSignal) => request<Document>(path(id), { signal }),
    preview(id: string, signal?: AbortSignal, citation?: CitationDocument) {
      const query = citation && new URLSearchParams({
        documentVersionId: citation.documentVersionId, chunkId: citation.chunkId,
      })
      return request<DocumentPreview>(`${path(id)}/preview${query ? `?${query}` : ''}`, { signal })
    },
    download: (id: string, signal?: AbortSignal) =>
      request<DocumentUrl>(`${path(id)}/download`, { signal }),
    remove: (id: string) => request<void>(path(id), { method: 'DELETE' }),
    reindex: (id: string, idempotencyKey: string) =>
      request<Submission>(`${path(id)}/reindex`, { method: 'POST', idempotencyKey }),
    jobs(cursor: string | null, signal?: AbortSignal) {
      const query = new URLSearchParams({ limit: '20' })
      if (cursor) query.set('cursor', cursor)
      return request<{ items: DocumentJob[]; nextCursor: string | null }>(`${jobs}?${query}`, { signal })
    },
    job: (id: string, signal?: AbortSignal) => request<DocumentJob>(jobPath(id), { signal }),
    retry: (id: string, idempotencyKey: string) =>
      request<DocumentJob>(`${jobPath(id)}/retry`, { method: 'POST', idempotencyKey }),
  }
}
