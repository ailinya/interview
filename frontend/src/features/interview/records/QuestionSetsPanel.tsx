import { Alert, Button, Input, Modal, Tag } from 'antd'
import { useCallback, useEffect, useRef, useState } from 'react'
import { describeApiError } from '../../../services/apiClient'
import { formatCollectionDate, ListFeedback } from '../../collection/CollectionFeedback'
import { usePagedList, useRequestLifetime } from '../../collection/collectionHooks'
import { scopeLabel } from '../../library/knowledge-chat/ChatScopePicker'
import type { InterviewCreate } from '../interviewApi'
import { difficultyLabels, type Question, type QuestionApi, type QuestionSetSummary } from '../questionApi'

function QuestionSetEditor({ api, id, onClose, onSave }: {
  api: QuestionApi
  id: string
  onClose: () => void
  onSave: () => void
}) {
  const [name, setName] = useState('')
  const [questions, setQuestions] = useState<Question[]>()
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const busy = useRef(false)
  const lifetime = useRequestLifetime()

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    setLoading(true)
    setError('')
    void api.questionSet(id, signal).then((set) => {
      if (signal.aborted) return
      setName(set.name)
      setQuestions(set.questions)
    }, (failure: unknown) => {
      if (!signal.aborted) setError(describeApiError(failure))
    }).finally(() => {
      if (!signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [api, id, revision])

  function move(index: number, target: number) {
    if (!questions || target < 0 || target >= questions.length) return
    const reordered = [...questions]
    const [question] = reordered.splice(index, 1)
    reordered.splice(target, 0, question)
    setQuestions(reordered)
  }

  async function save() {
    const title = name.trim()
    if (busy.current || !title || !questions?.length) return
    const signal = lifetime.current?.signal
    busy.current = true
    setSaving(true)
    setError('')
    try {
      await api.updateSet(id, { name: title, questionIds: questions.map((question) => question.id) }, signal)
      if (!signal?.aborted) onSave()
    } catch (failure) {
      if (!signal?.aborted) setError(describeApiError(failure))
    } finally {
      busy.current = false
      if (!signal?.aborted) setSaving(false)
    }
  }

  return <Modal open width={640} title="查看和编辑题单" okText="保存题单" cancelText="取消"
    confirmLoading={saving} okButtonProps={{ disabled: !questions?.length || !name.trim() || loading }}
    onCancel={() => { if (!saving) onClose() }} onOk={() => void save()}>
    {!questions && <ListFeedback loading={loading} error={error} retry={() => setRevision((current) => current + 1)} />}
    {questions && <div className="personal-record-fields">
      <label htmlFor="interview-questionset-name">题集名称</label>
      <Input id="interview-questionset-name" value={name} maxLength={120} disabled={saving}
        onChange={(event) => setName(event.target.value)} />
      <ol className="personal-question-list">
        {questions.map((question, index) => <li key={question.id}>
          <h3>{index + 1}. {question.prompt}</h3>
          <div className="personal-question-actions">
            <Tag>{difficultyLabels[question.difficulty]}</Tag>
            <Button size="small" aria-label={`上移第 ${index + 1} 题`} disabled={index === 0 || saving}
              onClick={() => move(index, index - 1)}>上移</Button>
            <Button size="small" aria-label={`下移第 ${index + 1} 题`} disabled={index + 1 === questions.length || saving}
              onClick={() => move(index, index + 1)}>下移</Button>
          </div>
        </li>)}
      </ol>
      {error && <Alert showIcon type="error" title={error} />}
    </div>}
  </Modal>
}

export function QuestionSetsPanel({ api, starting, onStart }: {
  api: QuestionApi
  starting: boolean
  onStart: (input: InterviewCreate) => Promise<void>
}) {
  const [query, setQuery] = useState('')
  const [editing, setEditing] = useState<string>()
  const [deleting, setDeleting] = useState<QuestionSetSummary>()
  const [saving, setSaving] = useState(false)
  const [deleteError, setDeleteError] = useState('')
  const deleteBusy = useRef(false)
  const lifetime = useRequestLifetime()
  const load = useCallback((cursor: string | null, signal: AbortSignal) => api.questionSets(query, cursor, signal), [api, query])
  const list = usePagedList(load)

  async function remove() {
    if (!deleting || deleteBusy.current) return
    const signal = lifetime.current?.signal
    deleteBusy.current = true
    setSaving(true)
    setDeleteError('')
    try {
      await api.deleteSet(deleting.id, signal)
      if (!signal?.aborted) {
        setDeleting(undefined)
        list.reload()
      }
    } catch (failure) {
      if (!signal?.aborted) setDeleteError(describeApiError(failure))
    } finally {
      deleteBusy.current = false
      if (!signal?.aborted) setSaving(false)
    }
  }

  return <section className="form-card personal-record-panel" aria-labelledby="question-sets-title">
    <h2 id="question-sets-title">题单</h2>
    <Input.Search allowClear aria-label="搜索题单" placeholder="按名称搜索题单" maxLength={200}
      onSearch={(value) => setQuery(value.trim())} />
    <ListFeedback loading={list.loading && !list.items.length} error={list.error} retry={list.cursor ? list.more : list.reload}
      empty={!list.items.length ? '暂无匹配的题单，可从 AI 出题保存题单' : undefined} />
    <ul className="personal-question-list">
      {list.items.map((item) => <li key={item.id}>
        <div className="personal-question-actions">
          <h3>{item.name}</h3>
          {item.difficulty && <Tag>{difficultyLabels[item.difficulty]}</Tag>}
        </div>
        <p>{item.questionCount} 题 · {formatCollectionDate(item.createdAt)}</p>
        {item.source && <p>{item.source.type === 'topic' ? item.source.topic : scopeLabel(item.source)}</p>}
        <div className="personal-question-actions">
          <Button type="primary" disabled={starting}
            onClick={() => void onStart({ sourceType: 'question_set', questionSetId: item.id })}>开始面试</Button>
          <Button disabled={starting} onClick={() => setEditing(item.id)}>查看和编辑题单</Button>
          <Button danger disabled={starting} onClick={() => {
            setDeleting(item)
            setDeleteError('')
          }}>删除题单</Button>
        </div>
      </li>)}
    </ul>
    {list.cursor && <Button loading={list.loading} onClick={() => void list.more()}>加载更多</Button>}
    {editing && <QuestionSetEditor api={api} id={editing} onClose={() => setEditing(undefined)}
      onSave={() => { setEditing(undefined); list.reload() }} />}
    {deleting && <Modal open title="删除题单" okText="确认删除" cancelText="取消" okButtonProps={{ danger: true }}
      confirmLoading={saving} onCancel={() => { if (!saving) setDeleting(undefined) }} onOk={() => void remove()}>
      <p>{deleting.name} · {deleting.questionCount} 题</p>
      {deleteError && <Alert showIcon type="error" title={deleteError} />}
    </Modal>}
  </section>
}
