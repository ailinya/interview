import { Alert, Button, Tag } from 'antd'
import { useRef, useState } from 'react'
import { ApiError, describeApiError } from '../../../services/apiClient'
import { JobBadge, ListFeedback } from '../../collection/CollectionFeedback'
import { useJob, useRequestLifetime } from '../../collection/collectionHooks'
import type { InterviewApi, InterviewDetail, ScoreDetail } from '../interviewApi'

function ScoreBreakdown({ score, label }: { score: ScoreDetail; label: string }) {
  return <dl className="interview-score-breakdown" aria-label={label}>
    <div><dt>准确性</dt><dd>{score.accuracy}</dd></div>
    <div><dt>完整性</dt><dd>{score.completeness}</dd></div>
    <div><dt>表达清晰度</dt><dd>{score.clarity}</dd></div>
  </dl>
}

function FeedbackList({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null
  return <div><h4>{title}</h4><ul>{items.map((item, index) => <li key={index}>{item}</li>)}</ul></div>
}

export function InterviewReportPanel({ api, session, evaluationId, onBack }: {
  api: InterviewApi
  session: InterviewDetail
  evaluationId: string
  onBack: () => void
}) {
  const evaluation = useJob(evaluationId, api.evaluation)
  const [retrying, setRetrying] = useState(false)
  const [retryError, setRetryError] = useState('')
  const requestKey = useRef<string | undefined>(undefined)
  const busy = useRef(false)
  const lifetime = useRequestLifetime()
  const task = evaluation.value
  const report = task?.report

  async function retry() {
    if (busy.current) return
    busy.current = true
    setRetrying(true)
    setRetryError('')
    const signal = lifetime.current?.signal
    const key = requestKey.current ?? crypto.randomUUID()
    requestKey.current = key
    try {
      const next = await api.retryEvaluation(evaluationId, key, signal)
      requestKey.current = undefined
      if (!signal?.aborted) evaluation.refresh(next)
    } catch (failure) {
      if (failure instanceof ApiError && failure.status < 500) requestKey.current = undefined
      if (!signal?.aborted) setRetryError(describeApiError(failure))
    } finally {
      busy.current = false
      if (!signal?.aborted) setRetrying(false)
    }
  }

  return <section className="form-card personal-interview-question" aria-labelledby="interview-report-title">
    <div className="personal-question-actions">
      <h2 id="interview-report-title">面试报告</h2>
      {task && <JobBadge status={task.status} label={task.status === 'running' ? '正在评审' : undefined} />}
      <Button onClick={onBack}>查看作答</Button>
    </div>
    <ListFeedback loading={!task} error={evaluation.error} retry={() => evaluation.refresh()} />
    {task?.failure && <Alert type="error" showIcon title={task.failure.message}
      action={task.failure.retryable && <Button loading={retrying} onClick={() => void retry()}>重试评审</Button>} />}
    {retryError && <Alert type="error" showIcon title={retryError} />}
    {report && <>
      <div className="personal-question-actions"><h3>综合评分</h3><Tag color="green">{report.overallScore} / 100</Tag></div>
      <p>{report.summary}</p>
      <ScoreBreakdown score={report.scoreDetail} label="综合分项得分" />
      <FeedbackList title="整体改进建议" items={report.suggestions} />
      <h3>逐题评审</h3>
      <ol className="personal-question-list">
        {session.questions.map((question) => {
          const review = report.answers.find(({ interviewQuestionId }) => interviewQuestionId === question.id)
          if (!review) return null
          return <li key={question.id}>
            <div className="personal-question-actions">
              <strong>第 {question.position} 题</strong><Tag>{review.score} / 100</Tag>
            </div>
            <h3>{question.prompt}</h3>
            <p>{review.rationale}</p>
            <ScoreBreakdown score={review.scoreDetail} label={`第 ${question.position} 题分项得分`} />
            <FeedbackList title="已掌握" items={review.masteredPoints} />
            <FeedbackList title="待巩固" items={review.missingPoints} />
            <FeedbackList title="改进建议" items={review.suggestions} />
            {review.citations.map((citation) => <details key={citation.id}>
              <summary>{citation.title}{citation.sourceType === 'document' && citation.pageNumber ? ` · 第 ${citation.pageNumber} 页` : ''}</summary>
              <p>{citation.excerpt}</p>
            </details>)}
          </li>
        })}
      </ol>
    </>}
  </section>
}
