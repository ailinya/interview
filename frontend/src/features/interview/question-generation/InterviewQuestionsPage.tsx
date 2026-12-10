import { Alert, Segmented } from 'antd'
import { useRef, useState, type ComponentProps } from 'react'
import { ApiError, describeApiError } from '../../../services/apiClient'
import { readSession, saveSession, useRequestLifetime } from '../../collection/collectionHooks'
import type { InterviewCreate } from '../interviewApi'
import { QuestionSetsPanel } from '../records/QuestionSetsPanel'
import { SavedQuestionsPanel } from '../records/SavedQuestionsPanel'
import { PersonalQuestionsPage } from './PersonalQuestionsPage'
import '../records/personal-records.css'

type QuestionTab = 'generate' | 'sets' | 'questions'

export default function InterviewQuestionsPage(props: ComponentProps<typeof PersonalQuestionsPage>) {
  const { userId, api, onStartInterview } = props
  const tabKey = `zhiyu.interview.questions-tab.${userId}`
  const [tab, setTab] = useState<QuestionTab>(() => {
    const stored = readSession<unknown>(tabKey, null)
    if (stored === 'sets' || stored === 'questions' || stored === 'generate') return stored
    const previous = readSession<unknown>(`zhiyu.interview.records-tab.${userId}`, null)
    return previous === 'sets' || previous === 'questions' ? previous : 'generate'
  })
  const [starting, setStarting] = useState(false)
  const [startError, setStartError] = useState('')
  const keys = useRef(new Map<string, string>())
  const busy = useRef(false)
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
      await onStartInterview(input, key)
      keys.current.delete(scope)
    } catch (failure) {
      if (failure instanceof ApiError && failure.status < 500) keys.current.delete(scope)
      if (!signal?.aborted) setStartError(describeApiError(failure))
    } finally {
      busy.current = false
      if (!signal?.aborted) setStarting(false)
    }
  }

  return <main className="generic-page personal-questions">
    <header className="page-heading with-tabs">
      <h1>AI 出题</h1>
      <Segmented<QuestionTab> aria-label="题目分类" value={tab} disabled={starting}
        options={[{ value: 'generate', label: '定向出题' }, { value: 'sets', label: '题单' },
          { value: 'questions', label: '已保存题目' }]}
        onChange={(next) => {
          setTab(next)
          setStartError('')
          saveSession(tabKey, next)
        }} />
    </header>
    {startError && <Alert type="error" showIcon title={startError} />}
    {tab === 'generate' && <PersonalQuestionsPage {...props} />}
    {tab === 'sets' && <QuestionSetsPanel api={api} starting={starting} onStart={start} />}
    {tab === 'questions' && <SavedQuestionsPanel api={api} starting={starting} onStart={start} />}
  </main>
}
