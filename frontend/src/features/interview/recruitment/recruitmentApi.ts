import type { ApiRequest } from '../../../services/apiClient'
import type { Page } from '../../collection/collectionApi'
import type { JobFailure } from '../../library/knowledge-base/documentApi'

export const positionStatusLabels = {
  not_started: '未启动',
  started: '开始',
  ended: '结束',
}
export const resumeStatusLabels = {
  queued: '待解析',
  running: '解析中',
  succeeded: '解析成功',
  failed: '解析失败',
}

export type PositionStatus = keyof typeof positionStatusLabels
export type ResumeStatus = keyof typeof resumeStatusLabels
export type PositionInput = {
  name: string
  requirements: string
  responsibilities: string
  headcount: number
  status: PositionStatus
}
type Timestamps = { createdAt: string; updatedAt: string }
export type Position = PositionInput & Timestamps & { id: string }
export type CandidateInput = { name: string; email: string; positionId: string; file: File }
export type Candidate = Timestamps & {
  id: string
  name: string
  email: string
  positionId: string
  positionName: string
  fileName: string
  parseStatus: ResumeStatus
  failure: JobFailure | null
}
export type ResumeBlock = { kind: 'heading' | 'paragraph' | 'list_item'; text: string }
export type CandidateDetail = Candidate & { resumeText: string | null; resumeBlocks: ResumeBlock[] | null }
type CandidateFilters = { positionId?: string; parseStatus?: ResumeStatus }
export type RecruitmentApi = ReturnType<typeof createRecruitmentApi>

export function createRecruitmentApi(request: ApiRequest) {
  function list<T>(path: string, filters: Record<string, string | undefined>, cursor: string | null, signal?: AbortSignal) {
    const params = new URLSearchParams({ limit: '20' })
    if (cursor) params.set('cursor', cursor)
    for (const [name, value] of Object.entries(filters)) {
      if (value) params.set(name, value)
    }
    return request<Page<T>>(`${path}?${params}`, { signal })
  }

  return {
    positions: (status: PositionStatus | undefined, cursor: string | null, signal?: AbortSignal) =>
      list<Position>('/positions', { status }, cursor, signal),
    createPosition: (body: PositionInput, idempotencyKey: string, signal?: AbortSignal) =>
      request<Position>('/positions', { method: 'POST', body, idempotencyKey, signal }),
    updatePositionStatus: (id: string, status: PositionStatus, signal?: AbortSignal) =>
      request<Position>(`/positions/${encodeURIComponent(id)}`, { method: 'PATCH', body: { status }, signal }),
    candidates: (filters: CandidateFilters, cursor: string | null, signal?: AbortSignal) =>
      list<Candidate>('/candidates', filters, cursor, signal),
    uploadCandidate(input: CandidateInput, idempotencyKey: string, signal?: AbortSignal) {
      const body = new FormData()
      body.set('name', input.name)
      body.set('email', input.email)
      body.set('positionId', input.positionId)
      body.set('file', input.file)
      return request<Candidate>('/candidates', { method: 'POST', body, idempotencyKey, signal })
    },
    candidate: (id: string, signal?: AbortSignal) =>
      request<CandidateDetail>(`/candidates/${encodeURIComponent(id)}`, { signal }),
    retryCandidate: (id: string, idempotencyKey: string, signal?: AbortSignal) =>
      request<Candidate>(`/candidates/${encodeURIComponent(id)}/retry`, { method: 'POST', idempotencyKey, signal }),
  }
}
