import { Alert, Button, Input, InputNumber, Segmented, Select } from 'antd'
import { useEffect, useState, type FormEvent } from 'react'
import { Icon } from '../../../components/Icon'
import { JobBadge, ListFeedback } from '../../collection/CollectionFeedback'
import { readSession, saveSession } from '../../collection/collectionHooks'
import type { DocumentApi } from '../../library/knowledge-base/documentApi'
import type { KnowledgeApi } from '../../library/knowledge-base/knowledgeApi'
import { ChatScopePicker, scopeLabel, type ScopeChoice } from '../../library/knowledge-chat/ChatScopePicker'
import type { InterviewCreate } from '../interviewApi'
import { difficultyLabels, type Difficulty, type QuestionApi, type QuestionGenerationInput } from '../questionApi'
import type { RecruitmentApi } from '../recruitment/recruitmentApi'
import { useEligibleCandidateOptions, usePositionOptions } from '../recruitment/useRecruitmentOptions'
import { QuestionGenerationResults } from './QuestionGenerationResults'
import { useQuestionGeneration } from './useQuestionGeneration'
import './personal-questions.css'

type GenerationForm = {
  scope?: ScopeChoice
  positionId?: string
  candidateId?: string
  count: number | null
  difficulty: Difficulty
  focus: string
  instructions: string
}

const initialForm: GenerationForm = {
  count: 5, difficulty: 'medium', focus: '', instructions: '',
}
const difficultyOptions = [
  { value: 'easy' as const, label: difficultyLabels.easy },
  { value: 'medium' as const, label: difficultyLabels.medium },
  { value: 'hard' as const, label: difficultyLabels.hard },
]

export function PersonalQuestionsPage({ api, recruitment, knowledge, documents, userId, onStartInterview }: {
  api: QuestionApi
  recruitment: RecruitmentApi
  knowledge: KnowledgeApi
  documents: DocumentApi
  userId: string
  onStartInterview: (input: InterviewCreate, idempotencyKey: string) => Promise<void>
}) {
  const formKey = `zhiyu.questions.form.${userId}`
  const [form, setForm] = useState(() => readSession(formKey, initialForm))
  const [choosing, setChoosing] = useState(false)
  const [formError, setFormError] = useState('')
  const positions = usePositionOptions(recruitment)
  const candidates = useEligibleCandidateOptions(recruitment, form.positionId)
  const generation = useQuestionGeneration(api, userId)
  const job = generation.value
  const busy = generation.running || generation.submitting || generation.pending

  useEffect(() => saveSession(formKey, form), [formKey, form])

  function update<K extends keyof GenerationForm>(name: K, value: GenerationForm[K]) {
    setForm((current) => ({ ...current, [name]: value }))
    setFormError('')
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const { positionId, candidateId } = form
    if (!positionId || !positions.items.some(({ id }) => id === positionId)) {
      setFormError('请选择岗位方向')
      return
    }
    if (!candidateId || !candidates.items.some(({ id }) => id === candidateId)) {
      setFormError('请选择该岗位下简历已解析成功的候选人')
      return
    }
    const source = form.scope?.scope
    if (!source) {
      setFormError('请选择出题资料')
      return
    }
    if (form.scope?.unindexed) {
      setFormError('请选择已有可用索引的文档')
      return
    }
    if (form.count === null || !Number.isInteger(form.count) || form.count < 1 || form.count > 30) {
      setFormError('题目数量应为 1 至 30 的整数')
      return
    }
    const input: QuestionGenerationInput = { positionId, candidateId, source, count: form.count, difficulty: form.difficulty }
    for (const field of ['focus', 'instructions'] as const) {
      const value = form[field].trim()
      if (value) input[field] = value
    }
    setFormError('')
    void generation.generate(input)
  }

  return <div data-testid="personal-questions">
    <form className="question-layout" onSubmit={submit}>
      <div className="personal-question-form">
        <section className="form-card">
          <h2>知识库资料</h2>
          <div className="select-card">
            <div className="select-logo"><Icon name="logo" size={20} /></div>
            <div>
              <span>{form.scope ? scopeLabel(form.scope.scope) : '知识库、文件夹或文件'}</span>
              <strong>{form.scope?.name ?? '请选择出题资料'}</strong>
            </div>
            <Button type="link" disabled={busy} onClick={() => setChoosing(true)}>选择资料</Button>
          </div>
          {form.scope?.unindexed &&
            <Alert type="warning" showIcon title="所选文档尚未发布索引" />}
        </section>
        <section className="form-card">
          <h2>出题设置</h2>
          <div className="personal-question-fields">
            <label htmlFor="p3-position">岗位方向</label>
            <Select id="p3-position" value={form.positionId} disabled={busy || positions.loading}
              options={positions.options} loading={positions.loading} placeholder="请选择岗位"
              notFoundContent="暂无岗位，请先到岗位管理创建"
              onChange={(positionId) => {
                setForm((current) => ({ ...current, positionId, candidateId: undefined }))
                setFormError('')
              }} />
            <ListFeedback error={positions.error} retry={positions.reload} />
            <label htmlFor="p3-candidate">候选人</label>
            <Select id="p3-candidate" value={form.candidateId}
              disabled={busy || !form.positionId || candidates.loading} loading={candidates.loading}
              options={candidates.options} placeholder={form.positionId ? '请选择候选人' : '请先选择岗位'}
              notFoundContent="该岗位暂无简历已解析成功的候选人" onChange={(value) => update('candidateId', value)} />
            <ListFeedback error={candidates.error} retry={candidates.reload} />
          </div>
          <div className="setting-row">
            <div><label htmlFor="p3-question-count">题目数量</label>
              <InputNumber id="p3-question-count" className="question-count" value={form.count} disabled={busy}
                min={1} max={30} precision={0} onChange={(value) => update('count', value)} /></div>
            <div><span className="setting-label">难度</span>
              <Segmented aria-label="难度" options={difficultyOptions} value={form.difficulty} disabled={busy}
                onChange={(value) => update('difficulty', value)} block /></div>
          </div>
          <div className="personal-question-fields">
            <label htmlFor="p3-focus">面试重点 <span>选填</span></label>
            <Input id="p3-focus" value={form.focus} maxLength={1000} disabled={busy} placeholder="例如并发控制与问题定位"
              onChange={(event) => update('focus', event.target.value)} />
            <label htmlFor="p3-instructions">出题要求 <span>选填</span></label>
            <Input.TextArea id="p3-instructions" value={form.instructions} maxLength={4000} disabled={busy} rows={3}
              onChange={(event) => update('instructions', event.target.value)} />
          </div>
          {(formError || generation.actionError) && <Alert type="error" showIcon
            title={formError || generation.actionError} />}
        </section>
      </div>
      <aside className="generate-summary personal-generation-summary" aria-label="出题进度">
        <h2>出题进度</h2>
        <dl>
          <div><dt>资料</dt><dd>{form.scope?.name ?? '待选择'}</dd></div>
          <div><dt>题目数量</dt><dd>{form.count ?? '待填写'}</dd></div>
          <div><dt>难度</dt><dd>{difficultyLabels[form.difficulty]}</dd></div>
        </dl>
        <Button type="primary" htmlType="submit" block disabled={busy} loading={generation.submitting}
          data-testid="question-generate">生成题目</Button>
        {job && <div role="status"><JobBadge status={job.status}
          label={job.status === 'running' ? '正在生成题目' : undefined} /></div>}
        <ListFeedback loading={generation.pending} error={generation.error} retry={() => generation.refresh()} />
        {job?.failure && <Alert type="error" showIcon title={job.failure.message}
          action={job.failure.retryable && <Button size="small" loading={generation.submitting}
            onClick={() => void generation.retry(job.id)}>重试出题</Button>} />}
      </aside>
    </form>
    {job?.status === 'succeeded' && <QuestionGenerationResults key={job.id} generation={job} api={api}
      documents={documents} onStartInterview={onStartInterview} />}
    {choosing && <ChatScopePicker api={knowledge} current={form.scope} purpose="questions"
      onChoose={(scope) => { update('scope', scope); setChoosing(false) }} onClose={() => setChoosing(false)} />}
  </div>
}
