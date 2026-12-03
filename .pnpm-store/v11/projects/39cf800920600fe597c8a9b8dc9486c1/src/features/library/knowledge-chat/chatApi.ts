import type { ApiRequest } from '../../../services/apiClient'
import type { JobFailure, JobStatus } from '../knowledge-base/documentApi'

type Page<T> = { items: T[]; nextCursor: string | null }

export type KnowledgeScope =
  | { type: 'knowledge_base'; knowledgeBaseId: string }
  | { type: 'folder'; folderId: string }
  | { type: 'document'; documentId: string }

type CitationBase = { id: string; title: string; excerpt: string; number?: number | null }
type DocumentReference = { documentId: string; documentVersionId: string; chunkId: string }

export type Citation =
  | (CitationBase & DocumentReference & { sourceType: 'document'; pageNumber: number | null; headingPath: string[] })
  | (CitationBase & DocumentReference & { sourceType: 'video'; startMs: number; endMs: number })
  | (CitationBase & { sourceType: 'web'; url: string })

export type ChatSession = { id: string; title: string; createdAt: string; updatedAt: string }
type ChatInput = { question: string; scope: KnowledgeScope; allowWeb: boolean }
export type ChatTurn = ChatInput & {
  id: string
  sessionId: string
  questionMessageId: string
  status: JobStatus
  answer: {
    messageId: string
    content: string
    evidenceStatus: 'supported' | 'insufficient' | 'not_needed'
    citations: Citation[]
  } | null
  failure: JobFailure | null
  createdAt: string
  finishedAt: string | null
}

export function createChatApi(request: ApiRequest) {
  const sessions = '/knowledge-chat/sessions'
  const sessionPath = (id: string) => `${sessions}/${encodeURIComponent(id)}`
  const turnsPath = (id: string) => `${sessionPath(id)}/turns`
  const turnPath = (sessionId: string, turnId: string) => `${turnsPath(sessionId)}/${encodeURIComponent(turnId)}`

  function list<T>(path: string, cursor: string | null, signal?: AbortSignal) {
    const query = new URLSearchParams({ limit: '50' })
    if (cursor) query.set('cursor', cursor)
    return request<Page<T>>(`${path}?${query}`, { signal })
  }

  return {
    sessions: (cursor: string | null, signal?: AbortSignal) => list<ChatSession>(sessions, cursor, signal),
    session: (id: string, signal?: AbortSignal) => request<ChatSession>(sessionPath(id), { signal }),
    create: (title: string) => request<ChatSession>(sessions, { method: 'POST', body: { title } }),
    remove: (id: string) => request<void>(sessionPath(id), { method: 'DELETE' }),
    turns: (id: string, cursor: string | null, signal?: AbortSignal) => list<ChatTurn>(turnsPath(id), cursor, signal),
    turn: (sessionId: string, turnId: string, signal: AbortSignal) => request<ChatTurn>(turnPath(sessionId, turnId), { signal }),
    submit: (id: string, body: ChatInput, idempotencyKey: string) =>
      request<ChatTurn>(turnsPath(id), { method: 'POST', body, idempotencyKey }),
    retry: (sessionId: string, turnId: string, idempotencyKey: string) =>
      request<ChatTurn>(`${turnPath(sessionId, turnId)}/retry`, { method: 'POST', idempotencyKey }),
  }
}
