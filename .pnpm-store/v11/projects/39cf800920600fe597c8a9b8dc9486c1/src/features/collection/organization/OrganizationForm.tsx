import { Alert, Button, Input } from 'antd'
import { useRef, useState, type FormEvent } from 'react'
import { describeApiError, isAborted } from '../../../services/apiClient'
import { isActiveJob } from '../../library/knowledge-base/useDocumentTasks'
import { JobBadge, ListFeedback } from '../CollectionFeedback'
import { readSession, saveSession, useJob, useRequestLifetime } from '../collectionHooks'
import type { CollectionApi, OrganizationInput, OrganizationTask } from '../collectionApi'
import { MaterialBrowser, type MaterialSelection } from '../MaterialBrowser'

const emptyForm = { title: '', instructions: '', focus: '', outline: '' }
type OrganizationFormFields = typeof emptyForm

export function OrganizationForm({ api, userId, selected, materialTaskId, onSelect, onCollect, onOpen }: {
  api: CollectionApi; userId: string; selected: MaterialSelection; materialTaskId: string | null
  onSelect: (ids: MaterialSelection, taskId: string | null) => void; onCollect: () => void; onOpen: (id: string) => void
}) {
  const formKey = 'zhiyu.organization.form.' + userId
  const taskKey = 'zhiyu.organization.task.' + userId
  const requestKey = 'zhiyu.organization.submission.' + userId
  const [fields, setFields] = useState(() => readSession(formKey, emptyForm))
  const [taskId, setTaskId] = useState<string | null>(() => readSession(taskKey, null))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pending = useRef<{ scope: string; key: string } | null>(readSession(requestKey, null))
  const inFlight = useRef(false)
  const lifetime = useRequestLifetime()
  const job = useJob(taskId, api.organization)
  const task = job.value

  function change(name: keyof OrganizationFormFields, value: string) {
    const next = { ...fields, [name]: value }
    setFields(next)
    saveSession(formKey, next)
  }

  async function execute(scope: string, action: (key: string) => Promise<OrganizationTask>) {
    if (inFlight.current) return
    inFlight.current = true
    const signal = lifetime.current?.signal
    setBusy(true)
    setError('')
    if (pending.current?.scope !== scope) {
      pending.current = { scope, key: crypto.randomUUID() }
      saveSession(requestKey, pending.current)
    }
    const submission = pending.current
    try {
      const next = await action(submission.key)
      if (readSession<typeof submission | null>(requestKey, null)?.key === submission.key) {
        saveSession(taskKey, next.id)
        saveSession(requestKey, null)
      }
      if (!signal?.aborted) {
        setTaskId(next.id)
        job.refresh(next)
        pending.current = null
      }
    } catch (failure) {
      if (!signal?.aborted && !isAborted(failure)) setError(describeApiError(failure))
    } finally {
      inFlight.current = false
      if (!signal?.aborted) setBusy(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    const title = fields.title.trim()
    const outline = fields.outline.split(/\r?\n/).map((item) => item.trim()).filter(Boolean)
    if (!selected.length) { setError('请选择至少一篇素材'); return }
    if (outline.length > 50 || outline.some((item) => [...item].length > 500)) {
      setError('输出结构最多 50 项，每项最多 500 字')
      return
    }
    const body: OrganizationInput = {
      materialIds: selected,
      ...(title ? { title } : {}),
      ...(fields.instructions.trim() ? { instructions: fields.instructions.trim() } : {}),
      ...(fields.focus.trim() ? { focus: fields.focus.trim() } : {}),
      ...(outline.length ? { outline } : {}),
    }
    void execute(JSON.stringify(body), (key) => api.organize(body, key))
  }

  return <div className="p2-organize-grid" data-testid="organization-form">
    <section className="p2-panel p2-stack" aria-label="选择整理素材">
      <div className="p2-actions">
        <h2>{materialTaskId ? '本次采集素材' : '选择素材'}</h2><span className="p2-spacer" />
        <span className="p2-muted" aria-live="polite">已选 {selected.length} / 100 篇</span>
        {!!selected.length && <Button type="link" size="small" onClick={() => onSelect([], materialTaskId)}>清空选择</Button>}
      </div>
      <div className="p2-actions">
        <Button size="small" onClick={onCollect}>返回采集</Button>
        {materialTaskId && <Button size="small" onClick={() => onSelect([], null)}>从已采集素材中选择</Button>}
      </div>
      <MaterialBrowser key={materialTaskId ?? 'library'} api={api} selected={selected} collectionTaskId={materialTaskId}
        onSelect={(ids) => onSelect(ids, materialTaskId)} compact />
    </section>
    <div className="p2-stack">
      <form className="p2-panel p2-stack" onSubmit={submit}>
        <h2>整理配置</h2>
        <label htmlFor="organization-title">文档标题（选填）</label>
        <Input id="organization-title" value={fields.title} onChange={(event) => change('title', event.target.value)}
          placeholder="留空由 AI 生成标题" maxLength={120} />
        <label htmlFor="organization-instructions">整理要求</label>
        <Input.TextArea id="organization-instructions" value={fields.instructions}
          onChange={(event) => change('instructions', event.target.value)} maxLength={4000} rows={3}
          placeholder="例如面向初学者，解释关键术语" />
        <label htmlFor="organization-focus">写作重点</label>
        <Input.TextArea id="organization-focus" value={fields.focus}
          onChange={(event) => change('focus', event.target.value)} maxLength={4000} rows={3} />
        <label htmlFor="organization-outline">输出结构</label>
        <Input.TextArea id="organization-outline" value={fields.outline}
          onChange={(event) => change('outline', event.target.value)} rows={3} placeholder="每行一个章节" />
        {error && <Alert type="error" showIcon title={error} />}
        <div className="p2-actions">
          <Button type="primary" htmlType="submit" loading={busy} disabled={task ? isActiveJob(task.status) : Boolean(taskId && !job.error)}
            data-testid="organization-start">开始整理</Button>
        </div>
      </form>
      {taskId && <section className="p2-panel p2-stack" aria-label="整理进度" data-testid="organization-progress">
        <h2>整理进度</h2>
        <ListFeedback loading={!task} error={job.error} retry={() => job.refresh()} />
        {task && <>
          <div className="p2-actions">
            <JobBadge status={task.status} label={task.status === 'running' ? '正在生成 Markdown' : undefined} />
            {task.status === 'succeeded' && task.articleId && <Button type="primary" onClick={() => {
              if (task.articleId) onOpen(task.articleId)
            }}
              data-testid="organization-open-article">打开文章</Button>}
            {task.status === 'failed' && task.failure?.retryable && <Button loading={busy}
              onClick={() => void execute('retry:' + task.id, (key) => api.retryOrganization(task.id, key))} data-testid="organization-retry">
              重试生成
            </Button>}
          </div>
          {task.failure && <Alert type="error" showIcon title={task.failure.message} />}
        </>}
      </section>}
    </div>
  </div>
}
