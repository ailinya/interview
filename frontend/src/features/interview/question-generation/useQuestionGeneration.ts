import { useRef, useState } from 'react'
import { readSession, saveSession, useJob, useRequestLifetime } from '../../collection/collectionHooks'
import { isActiveJob } from '../../library/knowledge-base/useDocumentTasks'
import { ApiError, describeApiError, isAborted } from '../../../services/apiClient'
import type { QuestionApi, QuestionGeneration, QuestionGenerationInput } from '../questionApi'

export function useQuestionGeneration(api: QuestionApi, userId: string) {
  const taskKey = `zhiyu.questions.task.${userId}`
  const requestKey = `zhiyu.questions.submission.${userId}`
  const [id, setId] = useState(() => readSession<string | null>(taskKey, null))
  const [submitting, setSubmitting] = useState(false)
  const [actionError, setActionError] = useState('')
  const busy = useRef(false)
  const lifetime = useRequestLifetime()
  const job = useJob(id, api.generation)

  async function submit(scope: string, action: (key: string) => Promise<QuestionGeneration>) {
    if (busy.current) return
    busy.current = true
    setSubmitting(true)
    setActionError('')
    const signal = lifetime.current?.signal
    const pending = readSession<{ scope: string; key: string } | null>(requestKey, null)
    const operation = pending?.scope === scope ? pending : { scope, key: crypto.randomUUID() }
    saveSession(requestKey, operation)

    function stillAdmitting() {
      return readSession<typeof operation | null>(requestKey, null)?.key === operation.key
    }

    try {
      const next = await action(operation.key)
      if (stillAdmitting()) {
        saveSession(taskKey, next.id)
        saveSession(requestKey, null)
      }
      if (!signal?.aborted) {
        setId(next.id)
        job.refresh(next)
      }
    } catch (error) {
      if (error instanceof ApiError && error.status < 500 && stillAdmitting()) {
        saveSession(requestKey, null)
      }
      if (!signal?.aborted && !isAborted(error)) setActionError(describeApiError(error))
    } finally {
      busy.current = false
      if (!signal?.aborted) setSubmitting(false)
    }
  }

  return {
    ...job, id, submitting, actionError,
    pending: !!id && !job.value && !job.error,
    running: !!job.value && isActiveJob(job.value.status),
    generate: (input: QuestionGenerationInput) => submit(JSON.stringify(input), (key) => api.generate(input, key)),
    retry: (taskId: string) => submit(`retry:${taskId}`, (key) => api.retryGeneration(taskId, key)),
  }
}
