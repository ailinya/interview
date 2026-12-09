import { Alert, Button, Segmented, Select, Tag } from 'antd'
import { useCallback, useRef, useState } from 'react'
import { ApiError, describeApiError } from '../../../services/apiClient'
import { formatCollectionDate, ListFeedback } from '../../collection/CollectionFeedback'
import { readSession, saveSession, usePagedList, useRequestLifetime } from '../../collection/collectionHooks'
import { interviewStatusLabels, type InterviewApi, type InterviewCreate, type InterviewStatus } from '../interviewApi'
import type { QuestionApi } from '../questionApi'
import { SavedQuestionsPanel } from './SavedQuestionsPanel'
import { QuestionSetsPanel } from './QuestionSetsPanel'
import '../question-generation/personal-questions.css'
import './personal-records.css'

type Category = 'sets' | 'questions' | 'interviews'

function InterviewRecords({ api, onOpen }: {
  api: InterviewApi
  onOpen: (id: string, report?: boolean) => void
}) {
  const [status, setStatus] = useState<InterviewStatus>()
  const load = useCallback((cursor: string | null, signal: AbortSignal) => api.list(status, cursor, signal), [api, status])
  const list = usePagedList(load)

  return <section className="form-card personal-record-panel" aria-labelledby="personal-interview-records-title">
    <h2 id="personal-interview-records-title">面试记录</h2>
    <div className="personal-question-actions">
      <Select aria-label="筛选面试状态" value={status} onChange={setStatus} allowClear placeholder="全部状态"
        options={Object.entries(interviewStatusLabels).map(([value, label]) => ({ value, label }))} />
      <Button onClick={list.reload}>刷新记录</Button>
    </div>
    <ListFeedback loading={list.loading && !list.items.length} error={list.error}
      retry={list.cursor ? list.more : list.reload} empty={!list.items.length ? '暂无匹配的面试记录' : undefined} />
    <ul className="personal-question-list">
      {list.items.map((item) => <li key={item.id}>
        <div className="personal-question-actions">
          <h3>{item.title}</h3><Tag>{interviewStatusLabels[item.status]}</Tag>
        </div>
        <p>已作答 {item.answeredCount} / {item.questionCount} 题 · {formatCollectionDate(item.updatedAt)}</p>
        <div className="personal-question-actions">
          <Button type="primary" onClick={() => onOpen(item.id, item.status === 'completed' ||
            item.status === 'evaluating' || item.status === 'evaluation_failed')}>
            {item.status === 'completed' ? '查看报告' : item.status === 'in_progress' ? '继续面试'
              : item.status === 'awaiting_transcripts' ? '查看转写' : '查看评审'}
          </Button>
        </div>
      </li>)}
    </ul>
    {list.cursor && <Button loading={list.loading} onClick={() => void list.more()}>加载更多</Button>}
  </section>
}

export default function PersonalRecordsPage({ questions, interviews, onOpen, onStart, userId }: {
  questions: QuestionApi
  interviews: InterviewApi
  onOpen: (id: string, report?: boolean) => void
  onStart: (input: InterviewCreate, key: string) => Promise<void>
  userId: string
}) {
  const storageKey = `zhiyu.interview.records-tab.${userId}`
  const [category, setCategory] = useState<Category>(() => readSession(storageKey, 'sets'))
  const [starting, setStarting] = useState(false)
  const [startError, setStartError] = useState('')
  const busy = useRef(false)
  const keys = useRef(new Map<string, string>())
  const lifetime = useRequestLifetime()

  async function start(input: InterviewCreate) {
    if (busy.current) return
    const signal = lifetime.current?.signal
    const scope = JSON.stringify(input)
    const key = keys.current.get(scope) ?? crypto.randomUUID()
    keys.current.set(scope, key)
    busy.current = true
    setStarting(true)
    setStartError('')
    try {
      await onStart(input, key)
      keys.current.delete(scope)
    } catch (failure) {
      if (failure instanceof ApiError && failure.status < 500) keys.current.delete(scope)
      if (!signal?.aborted) setStartError(describeApiError(failure))
    } finally {
      busy.current = false
      if (!signal?.aborted) setStarting(false)
    }
  }

  return <main className="generic-page personal-questions" data-testid="personal-interview-records">
    <header className="page-heading with-tabs">
      <h1>面试整理</h1>
      <Segmented<Category> aria-label="记录分类" value={category} disabled={starting}
        options={[{ value: 'sets', label: '题单' }, { value: 'questions', label: '已保存题目' },
          { value: 'interviews', label: '面试记录' }]}
        onChange={(next) => {
          setCategory(next)
          setStartError('')
          saveSession(storageKey, next)
        }} />
    </header>
    {startError && <Alert type="error" showIcon title={startError} />}
    {category === 'sets' && <QuestionSetsPanel api={questions} starting={starting} onStart={start} />}
    {category === 'questions' && <SavedQuestionsPanel api={questions} starting={starting} onStart={start} />}
    {category === 'interviews' && <InterviewRecords api={interviews} onOpen={onOpen} />}
  </main>
}
