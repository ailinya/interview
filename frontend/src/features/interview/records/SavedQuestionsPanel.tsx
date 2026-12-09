import { Alert, Button, Checkbox, Input, Modal, Select, Tag } from 'antd'
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { describeApiError } from '../../../services/apiClient'
import { ListFeedback } from '../../collection/CollectionFeedback'
import { usePagedList, useRequestLifetime } from '../../collection/collectionHooks'
import { scopeLabel } from '../../library/knowledge-chat/ChatScopePicker'
import type { InterviewCreate } from '../interviewApi'
import { difficultyLabels, type Difficulty, type Question, type QuestionApi, type SavedQuestionFilters } from '../questionApi'

const sourceOptions = [{ value: 'knowledge_base', label: '知识库' }, { value: 'folder', label: '文件夹' },
  { value: 'document', label: '文档' }, { value: 'topic', label: '自定义主题' }]
const difficultyOptions = Object.entries(difficultyLabels).map(([value, label]) => ({ value, label }))

function QuestionEditor({ id, api, onClose, onSave }: {
  id: string
  api: QuestionApi
  onClose: () => void
  onSave: (value: Question) => void
}) {
  const [question, setQuestion] = useState<Question>()
  const [knowledgePoints, setKnowledgePoints] = useState('')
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
    void api.savedQuestion(id, signal).then((item) => {
      if (signal.aborted) return
      setQuestion(item)
      setKnowledgePoints(item.knowledgePoints.join('\n'))
    }, (failure: unknown) => {
      if (!signal.aborted) setError(describeApiError(failure))
    }).finally(() => {
      if (!signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [api, id, revision])

  function change<K extends keyof Question>(key: K, value: Question[K]) {
    setQuestion((current) => current && ({ ...current, [key]: value }))
  }

  async function save() {
    if (!question || busy.current) return
    const prompt = question.prompt.trim()
    const questionType = question.questionType.trim()
    const referenceAnswer = question.referenceAnswer.trim()
    const gradingCriteria = question.gradingCriteria.map(({ name, description }) => ({
      name: name.trim(), description: description.trim(),
    }))
    const points = knowledgePoints.split(/\r?\n/).map((value) => value.trim()).filter(Boolean)
    if (!prompt || !questionType || !referenceAnswer || gradingCriteria.some(({ name, description }) => !name || !description)) {
      setError('请填写题目、题型、参考答案和每项评分标准')
      return
    }
    if (points.some((value) => [...value].length > 120)) {
      setError('每个考查点最多 120 个字符')
      return
    }
    const signal = lifetime.current?.signal
    busy.current = true
    setSaving(true)
    setError('')
    try {
      const updated = await api.updateQuestion(id, {
        prompt, questionType, referenceAnswer, gradingCriteria, knowledgePoints: points, difficulty: question.difficulty,
      }, signal)
      if (!signal?.aborted) onSave(updated)
    } catch (failure) {
      if (!signal?.aborted) setError(describeApiError(failure))
    } finally {
      busy.current = false
      if (!signal?.aborted) setSaving(false)
    }
  }

  return <Modal open title="查看和编辑题目" okText="保存题目" cancelText="取消"
    okButtonProps={{ disabled: !question || loading }} confirmLoading={saving}
    onCancel={() => { if (!saving) onClose() }} onOk={() => void save()}>
    {!question && <ListFeedback loading={loading} error={error} retry={() => setRevision((current) => current + 1)} />}
    {question && <div className="personal-record-fields">
      <label htmlFor="saved-question-prompt">题目</label>
      <Input.TextArea id="saved-question-prompt" value={question.prompt} rows={3} maxLength={6000}
        disabled={saving} onChange={(event) => change('prompt', event.target.value)} />
      <label htmlFor="saved-question-type">题型</label>
      <Input id="saved-question-type" value={question.questionType} maxLength={80}
        disabled={saving} onChange={(event) => change('questionType', event.target.value)} />
      <label htmlFor="saved-question-difficulty">难度</label>
      <Select<Difficulty> id="saved-question-difficulty" options={difficultyOptions} value={question.difficulty}
        disabled={saving} onChange={(value) => change('difficulty', value)} />
      <label htmlFor="saved-question-points">考查点（每行一个）</label>
      <Input.TextArea id="saved-question-points" value={knowledgePoints} rows={2}
        disabled={saving} onChange={(event) => setKnowledgePoints(event.target.value)} />
      <label htmlFor="saved-question-reference">参考答案</label>
      <Input.TextArea id="saved-question-reference" value={question.referenceAnswer} rows={4} maxLength={12000}
        disabled={saving} onChange={(event) => change('referenceAnswer', event.target.value)} />
      <h3>评分标准</h3>
      {question.gradingCriteria.map((criteria, index) => <div key={index} className="personal-record-fields">
        <Input aria-label={`评分项 ${index + 1} 名称`} value={criteria.name} maxLength={120} disabled={saving}
          onChange={(event) => change('gradingCriteria', question.gradingCriteria.map((item, position) =>
            position === index ? { ...item, name: event.target.value } : item))} />
        <Input.TextArea aria-label={`评分项 ${index + 1} 说明`} value={criteria.description} maxLength={2000}
          disabled={saving} onChange={(event) => change('gradingCriteria', question.gradingCriteria.map((item, position) =>
            position === index ? { ...item, description: event.target.value } : item))} />
        <Button size="small" disabled={saving} onClick={() => change('gradingCriteria',
          question.gradingCriteria.filter((_, position) => position !== index))}>删除评分项</Button>
      </div>)}
      <Button size="small" disabled={saving}
        onClick={() => change('gradingCriteria', [...question.gradingCriteria, { name: '', description: '' }])}>添加评分项</Button>
      {!!question.citations.length && <details>
        <summary>资料引用</summary>
        <ul>{question.citations.map((item) => <li key={item.id}><strong>{item.title}</strong><p>{item.excerpt}</p></li>)}</ul>
      </details>}
      {error && <Alert type="error" showIcon title={error} />}
    </div>}
  </Modal>
}

export function SavedQuestionsPanel({ api, starting, onStart }: {
  api: QuestionApi
  starting: boolean
  onStart: (input: InterviewCreate) => Promise<void>
}) {
  const [form, setForm] = useState<SavedQuestionFilters>({})
  const [filters, setFilters] = useState<SavedQuestionFilters>({})
  const [selected, setSelected] = useState<string[]>([])
  const [editing, setEditing] = useState<string>()
  const [deleting, setDeleting] = useState<Question>()
  const [saving, setSaving] = useState(false)
  const [deleteError, setDeleteError] = useState('')
  const deleteBusy = useRef(false)
  const lifetime = useRequestLifetime()
  const load = useCallback((cursor: string | null, signal: AbortSignal) => api.savedQuestions(filters, cursor, signal), [api, filters])
  const list = usePagedList(load)

  function filter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFilters({ ...form })
    setSelected([])
  }

  async function remove() {
    if (!deleting || deleteBusy.current) return
    const { id } = deleting
    const signal = lifetime.current?.signal
    deleteBusy.current = true
    setSaving(true)
    setDeleteError('')
    try {
      await api.deleteQuestion(id, signal)
      if (!signal?.aborted) {
        setDeleting(undefined)
        setSelected((current) => current.filter((value) => value !== id))
        list.reload()
      }
    } catch (failure) {
      if (!signal?.aborted) setDeleteError(describeApiError(failure))
    } finally {
      deleteBusy.current = false
      if (!signal?.aborted) setSaving(false)
    }
  }

  return <section className="form-card personal-record-panel" aria-labelledby="saved-questions-title">
    <h2 id="saved-questions-title">已保存题目</h2>
    <form className="personal-record-filters" onSubmit={filter}>
      <Input aria-label="搜索题目" placeholder="搜索题目" maxLength={200} value={form.q ?? ''}
        onChange={(event) => setForm({ ...form, q: event.target.value })} />
      <Select aria-label="来源类型" allowClear placeholder="全部来源" value={form.sourceType}
        options={sourceOptions} onChange={(sourceType) => setForm({ ...form, sourceType })} />
      <Input aria-label="筛选知识点" placeholder="知识点" maxLength={120} value={form.knowledgePoint ?? ''}
        onChange={(event) => setForm({ ...form, knowledgePoint: event.target.value })} />
      <Select aria-label="筛选难度" allowClear placeholder="全部难度" value={form.difficulty}
        options={difficultyOptions} onChange={(difficulty) => setForm({ ...form, difficulty })} />
      <Input aria-label="筛选题型" placeholder="题型" maxLength={80} value={form.questionType ?? ''}
        onChange={(event) => setForm({ ...form, questionType: event.target.value })} />
      <Button htmlType="submit">筛选题目</Button>
      <Button onClick={() => { setForm({}); setFilters({}); setSelected([]) }}>清除筛选</Button>
    </form>
    <div className="personal-question-actions">
      <span aria-live="polite">已选 {selected.length} 题</span>
      <Button type="primary" disabled={!selected.length || starting}
        onClick={() => void onStart({ sourceType: 'saved_questions', questionIds: selected })}>开始所选题目</Button>
    </div>
    <ListFeedback loading={list.loading && !list.items.length} error={list.error} retry={list.cursor ? list.more : list.reload}
      empty={!list.items.length ? '暂无匹配的题目' : undefined} />
    <ul className="personal-question-list">
      {list.items.map((question) => <li key={question.id}>
        <div className="personal-question-actions">
          <Checkbox aria-label={`选择题目 ${question.prompt}`} checked={selected.includes(question.id)}
            disabled={starting || (selected.length >= 100 && !selected.includes(question.id))}
            onChange={(event) => setSelected((current) => event.target.checked
              ? [...current, question.id] : current.filter((value) => value !== question.id))} />
          <Tag>{question.questionType}</Tag><Tag>{difficultyLabels[question.difficulty]}</Tag>
          <Tag>{question.source.type === 'topic' ? question.source.topic : scopeLabel(question.source)}</Tag>
        </div>
        <h3>{question.prompt}</h3>
        {!!question.knowledgePoints.length && <p>{question.knowledgePoints.join('、')}</p>}
        <div className="personal-question-actions">
          <Button onClick={() => setEditing(question.id)} disabled={starting}>查看和编辑</Button>
          <Button danger disabled={starting} onClick={() => {
            setDeleteError('')
            setDeleting(question)
          }}>删除题目</Button>
        </div>
      </li>)}
    </ul>
    {list.cursor && <Button loading={list.loading} onClick={() => void list.more()}>加载更多</Button>}
    {editing && <QuestionEditor id={editing} api={api} onClose={() => setEditing(undefined)}
      onSave={() => {
        setEditing(undefined)
        list.reload()
      }} />}
    {deleting && <Modal open title="删除题目" okText="确认删除" cancelText="取消" okButtonProps={{ danger: true }}
      confirmLoading={saving} onCancel={() => { if (!saving) setDeleting(undefined) }} onOk={() => void remove()}>
      <p>{deleting.prompt}</p>
      {deleteError && <Alert type="error" showIcon title={deleteError} />}
    </Modal>}
  </section>
}
