import { Alert, Button, Input, Modal, Tag } from 'antd'
import { useEffect, useRef, useState } from 'react'
import { ApiError, describeApiError } from '../../../services/apiClient'
import { useRequestLifetime } from '../../collection/collectionHooks'
import type { InterviewAnswer, InterviewApi } from '../interviewApi'
import { useAudioObjectUrl } from './AnswerRecorder'

const statusLabels: Record<InterviewAnswer['status'], string> = {
  transcription_pending: '等待转写',
  transcribing: '正在转写',
  transcription_failed: '转写失败',
  ready: '已转写',
}

function mergeAnswerSnapshot(current: InterviewAnswer, incoming: InterviewAnswer) {
  if (current.textSource === 'corrected' && incoming.textSource !== 'corrected') return current
  if (Date.parse(incoming.updatedAt) < Date.parse(current.updatedAt)) return current
  return incoming
}

export function SubmittedAudioAnswer({ savedAnswer, api, locked }: {
  savedAnswer: InterviewAnswer; api: InterviewApi; locked: boolean
}) {
  const [answer, setAnswer] = useState(savedAnswer)
  const [statusError, setStatusError] = useState('')
  const [statusRevision, setStatusRevision] = useState(0)
  const [playbackRequests, setPlaybackRequests] = useState(0)
  const [playbackError, setPlaybackError] = useState('')
  const [loadingPlayback, setLoadingPlayback] = useState(false)
  const [blob, setBlob] = useState<Blob>()
  const [correction, setCorrection] = useState<string>()
  const [action, setAction] = useState<'retry' | 'correction'>()
  const [actionError, setActionError] = useState('')
  const retryKey = useRef<string | undefined>(undefined)
  const busy = useRef(false)
  const lifetime = useRequestLifetime()
  const url = useAudioObjectUrl(blob)
  const isProcessing = answer.status === 'transcription_pending' || answer.status === 'transcribing'

  useEffect(() => {
    setAnswer((current) => mergeAnswerSnapshot(current, savedAnswer))
  }, [savedAnswer])

  useEffect(() => {
    if (!isProcessing) return
    const controller = new AbortController()
    const { signal } = controller
    let timer: number | undefined
    setStatusError('')
    async function poll() {
      try {
        const next = await api.answer(savedAnswer.id, signal)
        if (signal.aborted) return
        setAnswer((current) => mergeAnswerSnapshot(current, next))
        if (next.status === 'transcription_pending' || next.status === 'transcribing') {
          timer = window.setTimeout(() => void poll(), 1800)
        }
      } catch (failure) {
        if (!signal.aborted) setStatusError(describeApiError(failure))
      }
    }
    timer = window.setTimeout(() => void poll(), 1800)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [api, savedAnswer.id, isProcessing, statusRevision])

  useEffect(() => {
    const audioId = savedAnswer.audioId
    if (!audioId || !playbackRequests) return
    const controller = new AbortController()
    const { signal } = controller
    setPlaybackError('')
    setLoadingPlayback(true)
    void Promise.all([api.audio(audioId, signal), api.audioContent(audioId, signal)]).then(([metadata, recording]) => {
      if (signal.aborted) return
      if (metadata.id !== audioId) {
        setPlaybackError('录音资料与本题不一致，请重新打开面试')
        return
      }
      setBlob(recording)
    }, (failure: unknown) => {
      if (!signal.aborted) setPlaybackError(describeApiError(failure))
    }).finally(() => {
      if (!signal.aborted) setLoadingPlayback(false)
    })
    return () => controller.abort()
  }, [api, playbackRequests, savedAnswer.audioId])

  async function updateTranscript(kind: 'retry' | 'correction') {
    if (locked || busy.current || (kind === 'correction' && !correction?.trim())) return
    busy.current = true
    setAction(kind)
    setActionError('')
    const signal = lifetime.current?.signal
    try {
      if (kind === 'retry') {
        const key = retryKey.current ?? crypto.randomUUID()
        retryKey.current = key
        const job = await api.retryTranscription(savedAnswer.id, key, signal)
        retryKey.current = undefined
        if (!signal?.aborted) {
          setAnswer((current) => current.textSource === 'corrected' ? current : mergeAnswerSnapshot(current, {
            ...current, status: 'transcription_pending', failure: null, transcriptionJobId: job.id, updatedAt: job.updatedAt,
          }))
        }
      } else {
        const corrected = await api.correctTranscript(savedAnswer.id, correction ?? '', signal)
        if (!signal?.aborted) {
          setAnswer((current) => mergeAnswerSnapshot(current, corrected))
          setStatusError('')
          setCorrection(undefined)
        }
      }
    } catch (failure) {
      if (kind === 'retry' && failure instanceof ApiError && failure.status < 500) retryKey.current = undefined
      if (!signal?.aborted) setActionError(describeApiError(failure))
    } finally {
      busy.current = false
      if (!signal?.aborted) setAction(undefined)
    }
  }

  return <div className="personal-interview-playback">
    <div className="personal-question-actions" aria-live="polite">
      <Tag color={answer.status === 'transcription_failed' ? 'error' : undefined}>{statusLabels[answer.status]}</Tag>
      {savedAnswer.audioId && !url && <Button size="small" loading={loadingPlayback}
        onClick={() => setPlaybackRequests((current) => current + 1)}>
        {playbackError ? '重试加载录音' : '加载已提交录音'}
      </Button>}
      {!locked && answer.status === 'transcription_failed' && answer.failure?.retryable &&
        <Button size="small" disabled={!!action} loading={action === 'retry'}
          onClick={() => void updateTranscript('retry')}>重试转写</Button>}
      {!locked && <Button size="small" disabled={!!action} onClick={() => {
        setActionError('')
        setCorrection(answer.text ?? '')
      }}>修正转写</Button>}
    </div>
    {url && <audio src={url} controls preload="metadata" aria-label="回放已提交录音" />}
    {playbackError && <Alert showIcon type="error" title={playbackError} />}
    {isProcessing && statusError && <Alert showIcon type="error" title={statusError}
      action={<Button size="small" onClick={() => setStatusRevision((current) => current + 1)}>重试读取状态</Button>} />}
    {answer.failure && <Alert showIcon type="warning" title={answer.failure.message} />}
    {actionError && correction === undefined && <Alert showIcon type="error" title={actionError} />}
    {answer.text && <p>{answer.text}</p>}
    {correction !== undefined && <Modal open title="修正转写" okText="保存修正文本" cancelText="取消"
      onCancel={() => { if (!action) setCorrection(undefined) }} onOk={() => void updateTranscript('correction')}
      confirmLoading={action === 'correction'} okButtonProps={{ disabled: locked || !correction.trim() }}>
      {locked && <Alert type="info" showIcon title="评审输入已冻结" />}
      <label htmlFor="interview-transcript-correction">转写文本</label>
      <Input.TextArea id="interview-transcript-correction" rows={6} maxLength={30000} value={correction}
        disabled={locked || !!action} onChange={(event) => setCorrection(event.target.value)} />
      {actionError && <Alert showIcon type="error" title={actionError} />}
    </Modal>}
  </div>
}
