import { Alert, Button, Form, Input, InputNumber, Segmented, Select, Tag } from 'antd'
import { useCallback, useRef, useState } from 'react'
import { ApiError, applyFieldErrors, describeApiError } from '../../../services/apiClient'
import { formatCollectionDate, ListFeedback } from '../../collection/CollectionFeedback'
import { usePagedList, useRequestLifetime } from '../../collection/collectionHooks'
import { positionStatusLabels, type PositionInput, type PositionStatus, type RecruitmentApi } from './recruitmentApi'
import '../question-generation/personal-questions.css'
import './recruitment.css'

const positionStatusOptions = (Object.entries(positionStatusLabels) as [PositionStatus, string][])
  .map(([value, label]) => ({ value, label }))

const positionFields = ['name', 'requirements', 'responsibilities', 'headcount', 'status'] as const

function CreatePosition({ api, onCreated }: { api: RecruitmentApi; onCreated: () => void }) {
  const [form] = Form.useForm<PositionInput>()
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const operation = useRef<{ body: string; key: string } | null>(null)
  const busy = useRef(false)
  const lifetime = useRequestLifetime()

  async function submit(values: PositionInput) {
    if (busy.current) return
    const body = {
      ...values, name: values.name.trim(),
      requirements: values.requirements.trim(), responsibilities: values.responsibilities.trim(),
    }
    const fingerprint = JSON.stringify(body)
    if (operation.current?.body !== fingerprint) operation.current = { body: fingerprint, key: crypto.randomUUID() }
    const signal = lifetime.current?.signal
    busy.current = true
    setPending(true)
    setError('')
    try {
      await api.createPosition(body, operation.current.key, signal)
      operation.current = null
      if (!signal?.aborted) onCreated()
    } catch (failure) {
      if (failure instanceof ApiError && failure.status < 500) operation.current = null
      if (!signal?.aborted) {
        form.setFields(applyFieldErrors(failure, positionFields))
        setError(describeApiError(failure))
      }
    } finally {
      busy.current = false
      if (!signal?.aborted) setPending(false)
    }
  }

  return <section className="form-card recruitment-form">
    <Form form={form} layout="vertical" disabled={pending} onFinish={submit} initialValues={{ status: 'not_started' }}>
      <Form.Item name="name" label="岗位名称" rules={[{ required: true, whitespace: true, message: '请输入岗位名称' }]}>
        <Input maxLength={120} />
      </Form.Item>
      <Form.Item name="requirements" label="岗位要求" rules={[{ required: true, whitespace: true, message: '请输入岗位要求' }]}>
        <Input.TextArea rows={4} maxLength={6000} />
      </Form.Item>
      <Form.Item name="responsibilities" label="岗位职责"
        rules={[{ required: true, whitespace: true, message: '请输入岗位职责' }]}>
        <Input.TextArea rows={4} maxLength={6000} />
      </Form.Item>
      <div className="recruitment-form-row">
        <Form.Item name="headcount" label="需求人数"
          rules={[{ type: 'integer', required: true, min: 1, max: 2147483647, message: '请输入有效的需求人数' }]}>
          <InputNumber min={1} max={2147483647} precision={0} />
        </Form.Item>
        <Form.Item name="status" label="状态" rules={[{ required: true, message: '请选择岗位状态' }]}>
          <Select options={positionStatusOptions} />
        </Form.Item>
      </div>
      {error && <Alert type="error" showIcon title={error} />}
      <Button type="primary" htmlType="submit" loading={pending}>创建岗位</Button>
    </Form>
  </section>
}

type PositionTab = 'list' | 'create'

export default function PositionsPage({ api }: { api: RecruitmentApi }) {
  const [tab, setTab] = useState<PositionTab>('list')
  const [status, setStatus] = useState<PositionStatus>()
  const [updating, setUpdating] = useState<string>()
  const [error, setError] = useState('')
  const lifetime = useRequestLifetime()
  const load = useCallback((cursor: string | null, signal: AbortSignal) =>
    api.positions(status, cursor, signal), [api, status])
  const positions = usePagedList(load)

  async function updateStatus(id: string, next: PositionStatus) {
    const signal = lifetime.current?.signal
    setUpdating(id)
    setError('')
    try {
      const position = await api.updatePositionStatus(id, next, signal)
      if (!signal?.aborted) {
        if (status) positions.update((items) => items.filter((item) => item.id !== id))
        else positions.update((items) => items.map((item) => item.id === id ? position : item))
      }
    } catch (failure) {
      if (!signal?.aborted) setError(describeApiError(failure))
    } finally {
      if (!signal?.aborted) setUpdating(undefined)
    }
  }

  return <main className="generic-page personal-questions recruitment-page">
    <header className="page-heading with-tabs">
      <h1>岗位管理</h1>
      <Segmented<PositionTab> aria-label="岗位管理视图" value={tab} onChange={setTab}
        options={[{ value: 'list', label: '岗位列表' }, { value: 'create', label: '新建岗位' }]} />
    </header>
    {tab === 'create' ? <CreatePosition api={api} onCreated={() => {
      setStatus(undefined)
      positions.reload()
      setTab('list')
    }} /> : <section className="form-card recruitment-list" aria-label="岗位列表">
      <div className="personal-question-actions">
        <Select aria-label="筛选岗位状态" placeholder="全部状态" options={positionStatusOptions} allowClear
          value={status} disabled={!!updating} onChange={setStatus} />
        <Button onClick={positions.reload}>刷新岗位</Button>
      </div>
      {error && <Alert type="error" showIcon title={error} />}
      <ListFeedback loading={positions.loading && !positions.items.length} error={positions.error}
        empty={!positions.items.length ? '暂无匹配的岗位' : undefined} retry={positions.cursor ? positions.more : positions.reload} />
      <ul className="personal-question-list">
        {positions.items.map((position) => <li key={position.id}>
          <div className="personal-question-actions">
            <h3>{position.name}</h3>
            <Tag>{positionStatusLabels[position.status]}</Tag>
          </div>
          <p>需求 {position.headcount} 人 · {formatCollectionDate(position.createdAt)}</p>
          <details><summary>查看岗位要求和职责</summary>
            <dl className="recruitment-details">
              <div><dt>岗位要求</dt><dd>{position.requirements}</dd></div>
              <div><dt>岗位职责</dt><dd>{position.responsibilities}</dd></div>
            </dl>
          </details>
          <Select aria-label={`修改 ${position.name} 的状态`} value={position.status} options={positionStatusOptions}
            disabled={!!updating} loading={updating === position.id}
            onChange={(next) => void updateStatus(position.id, next)} />
        </li>)}
      </ul>
      {positions.cursor && <Button loading={positions.loading} onClick={() => void positions.more()}>加载更多</Button>}
    </section>}
  </main>
}
