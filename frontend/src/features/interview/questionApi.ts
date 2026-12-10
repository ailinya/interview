import type { ApiRequest } from '../../services/apiClient'
import type { JobFailure, JobStatus } from '../library/knowledge-base/documentApi'
import type { Citation, KnowledgeScope } from '../library/knowledge-chat/chatApi'

type Page<T> = { items: T[]; nextCursor: string | null }
type Timestamps = { createdAt: string; updatedAt: string }

export type Difficulty = 'easy' | 'medium' | 'hard'
export const difficultyLabels: Record<Difficulty, string> = { easy: '基础', medium: '进阶', hard: '挑战' }
export type QuestionSource = KnowledgeScope | { type: 'topic'; topic: string }
export type QuestionGenerationInput = {
  positionId: string
  candidateId: string
  source: KnowledgeScope
  count: number
  difficulty: Difficulty
  focus?: string
  instructions?: string
}
export type Question = Timestamps & {
  id: string
  prompt: string
  questionType: string
  difficulty: Difficulty
  knowledgePoints: string[]
  referenceAnswer: string
  gradingCriteria: { name: string; description: string }[]
  source: QuestionSource
  citations: Exclude<Citation, { sourceType: 'web' }>[]
}
export type QuestionGeneration = Timestamps & {
  id: string
  status: JobStatus
  questions: Question[]
  failure: JobFailure | null
}
export type QuestionSetSummary = Timestamps & {
  id: string
  name: string
  questionCount: number
  source: QuestionSource | null
  difficulty: Difficulty | null
}
export type QuestionSet = QuestionSetSummary & { questions: Question[] }
type QuestionSetInput = { name: string; questionIds: string[] }
type QuestionEdits = Partial<Pick<Question,
  'prompt' | 'questionType' | 'difficulty' | 'knowledgePoints' | 'referenceAnswer' | 'gradingCriteria'>>
export type SavedQuestionFilters = {
  q?: string
  sourceType?: QuestionSource['type']
  knowledgePoint?: string
  difficulty?: Difficulty
  questionType?: string
}
export type QuestionApi = ReturnType<typeof createQuestionApi>

export function createQuestionApi(request: ApiRequest) {
  const generations = '/questions/generations'
  const savedQuestions = '/saved-questions'
  const questionSets = '/question-sets'
  const at = (path: string, id: string) => `${path}/${encodeURIComponent(id)}`

  function list<T>(path: string, filters: SavedQuestionFilters, cursor: string | null, signal?: AbortSignal) {
    const params = new URLSearchParams({ limit: '20' })
    if (cursor) params.set('cursor', cursor)
    for (const [name, value] of Object.entries(filters)) {
      if (value?.trim()) params.set(name, value.trim())
    }
    return request<Page<T>>(`${path}?${params}`, { signal })
  }

  return {
    generate: (body: QuestionGenerationInput, idempotencyKey: string) =>
      request<QuestionGeneration>(generations, { method: 'POST', body, idempotencyKey }),
    generation: (id: string, signal?: AbortSignal) =>
      request<QuestionGeneration>(at(generations, id), { signal }),
    retryGeneration: (id: string, idempotencyKey: string) =>
      request<QuestionGeneration>(`${at(generations, id)}/retry`, { method: 'POST', idempotencyKey }),
    saveQuestion: (questionId: string, idempotencyKey: string) =>
      request<Question>(savedQuestions, { method: 'POST', body: { questionId }, idempotencyKey }),
    savedQuestions: (filters: SavedQuestionFilters, cursor: string | null, signal?: AbortSignal) =>
      list<Question>(savedQuestions, filters, cursor, signal),
    savedQuestion: (id: string, signal?: AbortSignal) =>
      request<Question>(at(savedQuestions, id), { signal }),
    updateQuestion: (id: string, body: QuestionEdits, signal?: AbortSignal) =>
      request<Question>(at(savedQuestions, id), { method: 'PATCH', body, signal }),
    deleteQuestion: (id: string, signal?: AbortSignal) =>
      request<void>(at(savedQuestions, id), { method: 'DELETE', signal }),
    createSet: (body: QuestionSetInput, idempotencyKey: string) =>
      request<QuestionSet>(questionSets, { method: 'POST', body, idempotencyKey }),
    questionSets: (q: string, cursor: string | null, signal?: AbortSignal) =>
      list<QuestionSetSummary>(questionSets, { q }, cursor, signal),
    questionSet: (id: string, signal?: AbortSignal) =>
      request<QuestionSet>(at(questionSets, id), { signal }),
    updateSet: (id: string, body: Partial<QuestionSetInput>, signal?: AbortSignal) =>
      request<QuestionSet>(at(questionSets, id), { method: 'PATCH', body, signal }),
    deleteSet: (id: string, signal?: AbortSignal) =>
      request<void>(at(questionSets, id), { method: 'DELETE', signal }),
  }
}
