import { Alert, Button, Input, Progress, Segmented, Tag } from 'antd'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ApiError, describeApiError, isAborted } from '../../../services/apiClient'
import { ListFeedback } from '../../collection/CollectionFeedback'
import { readSession, saveSession, useRequestLifetime } from '../../collection/collectionHooks'
import { interviewStatusLabels, type InterviewAnswerInput, type InterviewApi, type InterviewDetail } from '../interviewApi'
import { difficultyLabels } from '../questionApi'
import { AnswerRecorder, type AudioDraft } from './AnswerRecorder'
import { SubmittedAudioAnswer } from './SubmittedAudioAnswer'
import { InterviewReportPanel } from './InterviewReportPanel'
import '../question-generation/personal-questions.css'
import './personal-interview.css'

export default function PersonalInterviewSession({ api, interviewId, userId, onExit, initialReport = false,
  exitLabel = '返回出题' }: {
  api: InterviewApi
  interviewId: string
  userId: string
  onExit: () => void
  initialReport?: boolean
  exitLabel?: string
}) {
  const draftKey = `zhiyu.interview.drafts.${userId}.${interviewId}`
  const [drafts, setDrafts] = useState(() => readSession<Record<string, string>>(draftKey, {}))
  const [session, setSession] = useState<InterviewDetail>()
  const [selectedId, setSelectedId] = useState<string>()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const [savingStage, setSavingStage] = useState<'upload' | 'submit'>()
  const [answerMode, setAnswerMode] = useState<'text' | 'audio'>('text')
  const [audioDrafts, setAudioDrafts] = useState<Record<string, AudioDraft>>({})
  const [capturing, setCapturing] = useState(false)
  const [submissionError, setSubmissionError] = useState('')
  const [submissionConflict, setSubmissionConflict] = useState(false)
  const [reportOpen, setReportOpen] = useState(initialReport)
  const [finishing, setFinishing] = useState(false)
  const [finishError, setFinishError] = useState('')
  const [progressError, setProgressError] = useState('')
  const inFlight = useRef(false)
  const lifetime = useRequestLifetime()

  const selectedIndex = session?.questions.findIndex(({ id }) => id === selectedId) ?? -1
  const question = selectedIndex >= 0 ? session?.questions[selectedIndex] : undefined
  const answer = session?.answers.find(({ interviewQuestionId }) => interviewQuestionId === question?.id)
  const draft = question ? drafts[question.id] ?? '' : ''
  const audioDraft = question ? audioDrafts[question.id] : undefined
  const saving = !!savingStage
  const canSubmit = answerMode === 'audio' ? !!audioDraft && !capturing : !!draft.trim()
  const canAnswer = session?.status === 'in_progress' && !answer
  const allAnswered = !!session && session.answeredCount === session.questionCount
  const processing = session?.status === 'awaiting_transcripts' || session?.status === 'evaluating'

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    setLoading(true)
    setError('')
    void api.detail(interviewId, signal).then((interview) => {
      if (signal.aborted) return
      setSession(interview)
      setSelectedId(interview.currentQuestionId ?? interview.questions.at(-1)?.id)
    }, (failure: unknown) => {
      if (!signal.aborted) setError(describeApiError(failure))
    }).finally(() => {
      if (!signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [api, interviewId, revision])

  useEffect(() => {
    if (!processing || loading) return
    const controller = new AbortController()
    const { signal } = controller
    let timer: number | undefined
    setProgressError('')
    async function check() {
      try {
        const next = await api.detail(interviewId, signal)
        if (signal.aborted) return
        setSession(next)
        if (next.status === 'awaiting_transcripts' || next.status === 'evaluating') {
          timer = window.setTimeout(() => void check(), 1800)
        }
      } catch (failure) {
        if (!signal.aborted) setProgressError(describeApiError(failure))
      }
    }
    timer = window.setTimeout(() => void check(), 1800)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [api, interviewId, loading, processing])

  async function finish() {
    if (!allAnswered || inFlight.current) return
    const signal = lifetime.current?.signal
    inFlight.current = true
    setFinishing(true)
    setFinishError('')
    try {
      const next = await api.finish(interviewId, signal)
      if (signal?.aborted) return
      setSession(next)
      setReportOpen(true)
    } catch (failure) {
      if (!signal?.aborted && !isAborted(failure)) setFinishError(describeApiError(failure))
    } finally {
      inFlight.current = false
      if (!signal?.aborted) setFinishing(false)
    }
  }

  function setDraft(questionId: string, text: string) {
    const next = { ...drafts }
    if (text) next[questionId] = text
    else delete next[questionId]
    setDrafts(next)
    saveSession(draftKey, Object.keys(next).length ? next : null)
  }

  function move(index: number) {
    const target = session?.questions[index]
    if (!target || saving || capturing) return
    setSelectedId(target.id)
    setSubmissionError('')
    setSubmissionConflict(false)
  }

  function reload() {
    setSubmissionError('')
    setSubmissionConflict(false)
    setRevision((current) => current + 1)
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!question || !canAnswer || !canSubmit || loading || inFlight.current) return
    const signal = lifetime.current?.signal
    inFlight.current = true
    setSavingStage('submit')
    setSubmissionError('')
    setSubmissionConflict(false)
    try {
      let input: InterviewAnswerInput = { mode: 'text', text: draft }
      if (answerMode === 'audio' && audioDraft) {
        const uploaded = audioDraft.uploaded
        const expired = uploaded?.expiresAt && Date.parse(uploaded.expiresAt) <= Date.now()
        let audio = expired ? undefined : uploaded
        if (!audio) {
          setSavingStage('upload')
          const nextDraft = expired ? { ...audioDraft, uploadKey: crypto.randomUUID(), uploaded: undefined } : audioDraft
          if (expired) setAudioDrafts((current) => ({ ...current, [question.id]: nextDraft }))
          audio = await api.uploadAudio(interviewId, question.id, nextDraft.blob, nextDraft.filename, nextDraft.uploadKey, signal)
          if (signal?.aborted) return
          const uploadedDraft = { ...nextDraft, uploaded: audio }
          setAudioDrafts((current) => ({ ...current, [question.id]: uploadedDraft }))
        }
        input = { mode: 'audio', audioId: audio.id }
        setSavingStage('submit')
      }
      const saved = await api.submitAnswer(interviewId, question.id, input, signal)
      if (signal?.aborted) return
      setSession((current) => {
        if (!current) return current
        const answers = [...current.answers.filter(({ interviewQuestionId }) =>
          interviewQuestionId !== saved.interviewQuestionId), saved]
        const answeredQuestions = new Set(answers.map(({ interviewQuestionId }) => interviewQuestionId))
        return {
          ...current, answers, answeredCount: answeredQuestions.size,
          currentQuestionId: current.questions.find(({ id }) => !answeredQuestions.has(id))?.id ?? null,
        }
      })
      setDraft(question.id, '')
      setAudioDrafts((current) => {
        const next = { ...current }
        delete next[question.id]
        return next
      })
    } catch (failure) {
      if (signal?.aborted || isAborted(failure)) return
      if (audioDraft && failure instanceof ApiError && failure.status === 409 && failure.code === 'AUDIO_UPLOAD_EXPIRED') {
        const nextDraft = { ...audioDraft, uploadKey: crypto.randomUUID(), uploaded: undefined }
        setAudioDrafts((current) => ({ ...current, [question.id]: nextDraft }))
        setSubmissionError('录音上传已过期，已保留原录音。请再次提交录音。')
        return
      }
      setSubmissionError(describeApiError(failure))
      setSubmissionConflict(failure instanceof ApiError && failure.status === 409)
    } finally {
      inFlight.current = false
      if (!signal?.aborted) setSavingStage(undefined)
    }
  }

  return <main className="generic-page personal-questions" data-testid="personal-interview">
    <header className="page-heading">
      <div>
        <h1>{session?.title ?? '模拟面试'}</h1>
        {session && <p>已作答 {session.answeredCount} / {session.questionCount} 题</p>}
      </div>
      <div className="personal-question-actions">
        {session && <Tag>{interviewStatusLabels[session.status]}</Tag>}
        <Button disabled={saving || capturing || finishing} onClick={onExit}>{exitLabel}</Button>
      </div>
    </header>
    <ListFeedback loading={loading} error={error} retry={reload} />
    {progressError && <Alert type="error" showIcon title={progressError}
      action={<Button size="small" onClick={reload}>重试读取进度</Button>} />}
    {!loading && !error && session && (session.evaluationId && reportOpen
      ? <InterviewReportPanel api={api} session={session} evaluationId={session.evaluationId} onBack={() => setReportOpen(false)} />
      : question && <section className="form-card personal-interview-question" aria-label="本场面试题目">
      <Progress percent={Math.round(session.answeredCount / session.questionCount * 100)} showInfo={false}
        aria-label="作答进度" />
      {allAnswered && <Alert type="success" showIcon title="全部题目已作答"
        action={session.status === 'in_progress' && !session.finishRequestedAt
          ? <Button type="primary" loading={finishing} onClick={() => void finish()}>完成面试</Button>
          : session.evaluationId && <Button type="primary" onClick={() => setReportOpen(true)}>
            {session.status === 'completed' ? '查看报告' : '查看评审'}
          </Button>} />}
      {session.status === 'awaiting_transcripts' && <Alert type="info" showIcon title="等待转写完成后开始评审"
        description="可返回查看录音的转写状态，转写失败时可重试或保存修正文本。" />}
      {finishError && <Alert type="error" showIcon title={finishError} />}
      <div className="personal-question-actions">
        <strong>第 {question.position} / {session.questionCount} 题</strong>
        <Tag>{question.questionType}</Tag><Tag>{difficultyLabels[question.difficulty]}</Tag>
      </div>
      <h2>{question.prompt}</h2>
      {answer && <div className="personal-interview-saved" role="status">
        <strong>回答已保存</strong>
        {answer.mode === 'audio' ? <SubmittedAudioAnswer key={answer.id} savedAnswer={answer} api={api}
          locked={!!session.evaluationId || finishing} />
          : answer.text && <p>{answer.text}</p>}
      </div>}
      {canAnswer && <form className="personal-interview-answer" onSubmit={(event) => void submit(event)}>
        <Segmented<'text' | 'audio'> className="answer-mode" aria-label="作答方式" value={answerMode}
          disabled={saving || capturing} options={[{ value: 'text', label: '文字作答' }, { value: 'audio', label: '录音作答' }]}
          onChange={(mode) => {
            setAnswerMode(mode)
            setSubmissionError('')
            setSubmissionConflict(false)
          }} />
        {answerMode === 'text' ? <>
          <label htmlFor="interview-text-answer">文字回答</label>
          <Input.TextArea id="interview-text-answer" value={draft} rows={7} maxLength={30000}
            disabled={saving} onChange={(event) => setDraft(question.id, event.target.value)} />
        </> : <AnswerRecorder key={question.id} disabled={saving} draft={audioDraft} onCapturing={setCapturing}
          onRecorded={(recording) => setAudioDrafts((current) => ({ ...current, [question.id]: recording }))} />}
        {savingStage === 'upload' && <p role="status">正在上传录音</p>}
        {submissionError && <Alert type="error" showIcon title={submissionError}
          action={submissionConflict && <Button size="small" onClick={reload}>重新读取进度</Button>} />}
        <Button type="primary" htmlType="submit" loading={saving} disabled={!canSubmit}>
          {answerMode === 'text' ? '提交回答' : '提交录音'}
        </Button>
      </form>}
      <nav className="personal-interview-navigation" aria-label="面试题导航">
        <Button disabled={saving || capturing || selectedIndex <= 0} onClick={() => move(selectedIndex - 1)}>上一题</Button>
        <Button disabled={saving || capturing || !answer || selectedIndex + 1 >= session.questions.length}
          onClick={() => move(selectedIndex + 1)}>下一题</Button>
      </nav>
    </section>)}
  </main>
}
