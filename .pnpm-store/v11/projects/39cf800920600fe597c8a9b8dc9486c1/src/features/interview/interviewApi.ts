import type { ApiRequest } from '../../services/apiClient'
import type { JobFailure, JobStatus } from '../library/knowledge-base/documentApi'
import type { Difficulty, Question } from './questionApi'

export type InterviewCreate =
  | { sourceType: 'generation'; generationId: string; questionIds?: string[] }
  | { sourceType: 'question_set'; questionSetId: string }
  | { sourceType: 'saved_questions'; questionIds: string[] }

type InterviewQuestion = {
  id: string
  sourceQuestionId: string
  position: number
  prompt: string
  questionType: string
  difficulty: Difficulty
}

export type InterviewAnswer = {
  id: string
  interviewQuestionId: string
  mode: 'text' | 'audio'
  audioId: string | null
  status: 'ready' | 'transcription_pending' | 'transcribing' | 'transcription_failed'
  text: string | null
  textSource: 'typed' | 'asr' | 'corrected' | null
  transcriptionJobId: string | null
  failure: JobFailure | null
  submittedAt: string
  updatedAt: string
}

export type InterviewAnswerInput = { mode: 'text'; text: string } | { mode: 'audio'; audioId: string }

export type AudioRecording = {
  id: string
  interviewId: string
  interviewQuestionId: string
  mediaType: string
  sizeBytes: number
  expiresAt: string | null
}

export type InterviewStatus = 'in_progress' | 'awaiting_transcripts' | 'evaluating' | 'completed' | 'evaluation_failed'
export const interviewStatusLabels: Record<InterviewStatus, string> = {
  in_progress: '作答中', awaiting_transcripts: '等待转写', evaluating: '评审中',
  completed: '已完成', evaluation_failed: '评审失败',
}

export type InterviewSummary = {
  id: string
  title: string
  questionSetId: string | null
  status: InterviewStatus
  questionCount: number
  answeredCount: number
  createdAt: string
  updatedAt: string
}

export type InterviewDetail = InterviewSummary & {
  currentQuestionId: string | null
  questions: InterviewQuestion[]
  answers: InterviewAnswer[]
  finishRequestedAt: string | null
  evaluationId: string | null
}

export type ScoreDetail = { accuracy: number; completeness: number; clarity: number }
export type InterviewReport = {
  overallScore: number
  summary: string
  scoreDetail: ScoreDetail
  suggestions: string[]
  answers: {
    interviewQuestionId: string
    answerId: string
    score: number
    scoreDetail: ScoreDetail
    rationale: string
    masteredPoints: string[]
    missingPoints: string[]
    suggestions: string[]
    citations: Question['citations']
  }[]
}
export type Evaluation = {
  id: string
  interviewId: string
  status: JobStatus
  report: InterviewReport | null
  failure: JobFailure | null
  updatedAt: string
}
type TranscriptionJob = {
  id: string
  answerId: string
  status: JobStatus
  attempt: number
  updatedAt: string
  failure: JobFailure | null
}

export function createInterviewApi(request: ApiRequest) {
  const interviewPath = (id: string) => `/interviews/${encodeURIComponent(id)}`
  const audioPath = (id: string) => `/audio/${encodeURIComponent(id)}`
  const answerPath = (id: string) => `/answers/${encodeURIComponent(id)}`
  const evaluationPath = (id: string) => `/evaluations/${encodeURIComponent(id)}`
  return {
    start: (body: InterviewCreate, idempotencyKey: string) =>
      request<InterviewDetail>('/interviews', { method: 'POST', idempotencyKey, body }),
    detail: (id: string, signal?: AbortSignal) =>
      request<InterviewDetail>(interviewPath(id), { signal }),
    list: (status: InterviewStatus | undefined, cursor: string | null, signal?: AbortSignal) => {
      const query = new URLSearchParams({ limit: '20' })
      if (status) query.set('status', status)
      if (cursor) query.set('cursor', cursor)
      return request<{ items: InterviewSummary[]; nextCursor: string | null }>(`/interviews?${query}`, { signal })
    },
    finish: (id: string, signal?: AbortSignal) =>
      request<InterviewDetail>(`${interviewPath(id)}/finish`, { method: 'POST', signal }),
    evaluation: (id: string, signal?: AbortSignal) => request<Evaluation>(evaluationPath(id), { signal }),
    retryEvaluation: (id: string, idempotencyKey: string, signal?: AbortSignal) =>
      request<Evaluation>(`${evaluationPath(id)}/retry`, { method: 'POST', idempotencyKey, signal }),
    submitAnswer: (id: string, questionId: string, body: InterviewAnswerInput, signal?: AbortSignal) =>
      request<InterviewAnswer>(`${interviewPath(id)}/questions/${encodeURIComponent(questionId)}/answer`, {
        method: 'PUT', body, signal,
      }),
    answer: (id: string, signal?: AbortSignal) =>
      request<InterviewAnswer>(answerPath(id), { signal }),
    retryTranscription: (id: string, idempotencyKey: string, signal?: AbortSignal) =>
      request<TranscriptionJob>(`${answerPath(id)}/transcription/retry`, { method: 'POST', idempotencyKey, signal }),
    correctTranscript: (id: string, text: string, signal?: AbortSignal) =>
      request<InterviewAnswer>(`${answerPath(id)}/transcript`, { method: 'PUT', body: { text }, signal }),
    uploadAudio: (id: string, questionId: string, recording: Blob, filename: string, idempotencyKey: string,
      signal?: AbortSignal) => {
      const body = new FormData()
      body.append('interviewId', id)
      body.append('interviewQuestionId', questionId)
      body.append('file', recording, filename)
      return request<AudioRecording>('/audio', { method: 'POST', body, idempotencyKey, signal })
    },
    audio: (id: string, signal?: AbortSignal) => request<AudioRecording>(audioPath(id), { signal }),
    audioContent: (id: string, signal?: AbortSignal) =>
      request<Blob>(`${audioPath(id)}/content`, { responseType: 'blob', signal }),
  }
}

export type InterviewApi = ReturnType<typeof createInterviewApi>
