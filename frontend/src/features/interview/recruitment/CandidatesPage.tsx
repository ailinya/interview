import { Alert, Button, Form, Input, Modal, Segmented, Select, Tag } from 'antd'
import { useCallback, useRef, useState, type ReactNode } from 'react'
import { ApiError, applyFieldErrors, describeApiError } from '../../../services/apiClient'
import { formatCollectionDate, JobBadge, ListFeedback } from '../../collection/CollectionFeedback'
import { useJob, usePagedList, useRequestLifetime } from '../../collection/collectionHooks'
import type { JobStatus } from '../../library/knowledge-base/documentApi'
import { resumeStatusLabels, type CandidateInput, type RecruitmentApi, type ResumeBlock, type ResumeStatus } from './recruitmentApi'
import { usePositionOptions } from './useRecruitmentOptions'
import '../question-generation/personal-questions.css'
import './recruitment.css'

const resumeJobStatus: Record<ResumeStatus, JobStatus> = {
  queued: 'pending', running: 'running', succeeded: 'succeeded', failed: 'failed',
}
type CandidateFields = Omit<CandidateInput, 'file'>
const candidateFields = ['name', 'email', 'positionId'] as const

function ResumeBadge({ status }: { status: ResumeStatus }) {
  return <JobBadge status={resumeJobStatus[status]} label={resumeStatusLabels[status]} />
}

function ReadOnlyResume({ blocks, text }: { blocks: ResumeBlock[] | null; text: string | null }) {
  const nodes: ReactNode[] = []
  if (blocks?.length) {
    for (let index = 0; index < blocks.length; index += 1) {
      const block = blocks[index]
      if (block.kind === 'list_item') {
        const start = index
        const items = [<li key={index}>{block.text}</li>]
        while (blocks[index + 1]?.kind === 'list_item') {
          index += 1
          items.push(<li key={index}>{blocks[index].text}</li>)
        }
        nodes.push(<ul key={start}>{items}</ul>)
      } else {
        nodes.push(block.kind === 'heading' ? <h4 key={index}>{block.text}</h4> : <p key={index}>{block.text}</p>)
      }
    }
  } else if (text) {
    nodes.push(...text.split(/\r?\n(?:\s*\r?\n)+/).map((paragraph, index) => <p key={index}>{paragraph}</p>))
  }
  if (!nodes.length) return null
  return <section aria-labelledby="candidate-resume-label">
    <h3 id="candidate-resume-label">简历正文</h3>
    <div className="recruitment-resume-editor" role="textbox" aria-readonly="true" aria-multiline="true"
      aria-labelledby="candidate-resume-label" tabIndex={0} contentEditable={false}>
      {nodes}
    </div>
  </section>
}

function UploadCandidate({ api, positions, onUploaded }: {
  api: RecruitmentApi
  positions: ReturnType<typeof usePositionOptions>
  onUploaded: (id: string) => void
}) {
  const [form] = Form.useForm<CandidateFields>()
  const [file, setFile] = useState<File>()
  const [fileError, setFileError] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const operation = useRef<{ values: string; file: File; key: string } | null>(null)
  const busy = useRef(false)
  const lifetime = useRequestLifetime()

  async function submit(values: CandidateFields) {
    if (busy.current) return
    if (!file || !/\.(pdf|docx)$/i.test(file.name) || !file.size) {
      setFileError('请选择非空的 PDF 或 DOCX 简历')
      return
    }
    const body = { ...values, name: values.name.trim(), email: values.email.trim() }
    const fingerprint = JSON.stringify(body)
    if (operation.current?.values !== fingerprint || operation.current.file !== file) {
      operation.current = { values: fingerprint, file, key: crypto.randomUUID() }
    }
    const signal = lifetime.current?.signal
    busy.current = true
    setPending(true)
    setError('')
    setFileError('')
    try {
      const candidate = await api.uploadCandidate({ ...body, file }, operation.current.key, signal)
      operation.current = null
      if (!signal?.aborted) onUploaded(candidate.id)
    } catch (failure) {
      if (failure instanceof ApiError && failure.status < 500) operation.current = null
      if (!signal?.aborted) {
        form.setFields(applyFieldErrors(failure, candidateFields))
        setFileError(applyFieldErrors(failure, ['file'])[0]?.errors[0] ?? '')
        setError(describeApiError(failure))
      }
    } finally {
      busy.current = false
      if (!signal?.aborted) setPending(false)
    }
  }

  return <section className="form-card recruitment-form">
    <Form form={form} layout="vertical" disabled={pending} onFinish={submit}>
      <Form.Item name="name" label="姓名" rules={[{ required: true, whitespace: true, message: '请输入候选人姓名' }]}>
        <Input maxLength={120} />
      </Form.Item>
      <Form.Item name="email" label="邮箱"
        rules={[{ required: true, type: 'email', message: '请输入有效邮箱', transform: (value?: string) => value?.trim() }]}>
        <Input type="email" maxLength={254} />
      </Form.Item>
      <Form.Item name="positionId" label="应聘岗位" rules={[{ required: true, message: '请选择应聘岗位' }]}>
        <Select options={positions.options} loading={positions.loading} placeholder="请选择应聘岗位"
          notFoundContent="暂无可选岗位" />
      </Form.Item>
      <ListFeedback error={positions.error} retry={positions.reload}
        empty={!positions.loading && !positions.options.length ? '请先在岗位管理中创建岗位' : undefined} />
      <div className="recruitment-file-field">
        <label htmlFor="candidate-resume-file">简历文件（PDF 或 DOCX）</label>
        <input id="candidate-resume-file" type="file" accept=".pdf,.docx" disabled={pending} required
          aria-invalid={!!fileError} aria-describedby={fileError ? 'candidate-resume-error' : undefined}
          onChange={(event) => { setFile(event.target.files?.[0]); setFileError('') }} />
        {fileError && <p id="candidate-resume-error" role="alert">{fileError}</p>}
      </div>
      {error && <Alert type="error" showIcon title={error} />}
      <Button type="primary" htmlType="submit" loading={pending} disabled={!positions.options.length}>上传简历</Button>
    </Form>
  </section>
}

function CandidateDetails({ api, id, onClose }: { api: RecruitmentApi; id: string; onClose: () => void }) {
  const load = useCallback(async (candidateId: string, signal: AbortSignal) => {
    const detail = await api.candidate(candidateId, signal)
    return { ...detail, status: resumeJobStatus[detail.parseStatus] }
  }, [api])
  const task = useJob(id, load)
  const candidate = task.value
  const lifetime = useRequestLifetime()
  const key = useRef<string | undefined>(undefined)
  const busy = useRef(false)
  const [retrying, setRetrying] = useState(false)
  const [error, setError] = useState('')

  async function retry() {
    if (busy.current) return
    busy.current = true
    const signal = lifetime.current?.signal
    key.current ??= crypto.randomUUID()
    setError('')
    setRetrying(true)
    try {
      const next = await api.retryCandidate(id, key.current, signal)
      key.current = undefined
      if (!signal?.aborted) task.refresh({ ...next, resumeText: null, resumeBlocks: null, status: resumeJobStatus[next.parseStatus] })
    } catch (failure) {
      if (failure instanceof ApiError && failure.status < 500) key.current = undefined
      if (!signal?.aborted) setError(describeApiError(failure))
    } finally {
      busy.current = false
      if (!signal?.aborted) setRetrying(false)
    }
  }

  return <Modal open centered title="候选人详情" onCancel={onClose} footer={<Button onClick={onClose}>关闭</Button>}
    width={720}>
    <ListFeedback loading={!candidate} error={task.error} retry={() => task.refresh()} />
    {candidate && <div className="recruitment-candidate-detail">
      <dl className="recruitment-details">
        <div><dt>姓名</dt><dd>{candidate.name}</dd></div>
        <div><dt>邮箱</dt><dd>{candidate.email}</dd></div>
        <div><dt>应聘岗位</dt><dd>{candidate.positionName}</dd></div>
        <div><dt>简历文件</dt><dd>{candidate.fileName}</dd></div>
        <div><dt>解析状态</dt><dd role="status"><ResumeBadge status={candidate.parseStatus} /></dd></div>
      </dl>
      {candidate.failure && <Alert type="error" showIcon title={candidate.failure.message}
        action={candidate.failure.retryable && <Button loading={retrying} onClick={() => void retry()}>重试解析</Button>} />}
      {error && <Alert type="error" showIcon title={error} />}
      <ReadOnlyResume blocks={candidate.resumeBlocks} text={candidate.resumeText} />
    </div>}
  </Modal>
}

type CandidateTab = 'list' | 'upload'
const parseStatusOptions = (Object.entries(resumeStatusLabels) as [ResumeStatus, string][])
  .map(([value, label]) => ({ value, label }))

export default function CandidatesPage({ api }: { api: RecruitmentApi }) {
  const [tab, setTab] = useState<CandidateTab>('list')
  const [positionId, setPositionId] = useState<string>()
  const [parseStatus, setParseStatus] = useState<ResumeStatus>()
  const [candidateId, setCandidateId] = useState<string>()
  const positions = usePositionOptions(api)
  const load = useCallback((cursor: string | null, signal: AbortSignal) =>
    api.candidates({ positionId, parseStatus }, cursor, signal), [api, positionId, parseStatus])
  const candidates = usePagedList(load)

  return <main className="generic-page personal-questions recruitment-page">
    <header className="page-heading with-tabs">
      <h1>候选人</h1>
      <Segmented<CandidateTab> aria-label="候选人视图" value={tab} onChange={setTab}
        options={[{ value: 'list', label: '候选人列表' }, { value: 'upload', label: '上传候选人' }]} />
    </header>
    {tab === 'upload' ? <UploadCandidate api={api} positions={positions} onUploaded={(id) => {
      setPositionId(undefined)
      setParseStatus(undefined)
      candidates.reload()
      setTab('list')
      setCandidateId(id)
    }} /> : <section className="form-card recruitment-list" aria-label="候选人列表">
      <div className="personal-question-actions">
        <Select aria-label="筛选应聘岗位" placeholder="全部岗位" value={positionId} loading={positions.loading}
          options={positions.options} allowClear onChange={setPositionId} />
        <Select aria-label="筛选解析状态" placeholder="全部解析状态" value={parseStatus}
          options={parseStatusOptions} allowClear onChange={setParseStatus} />
        <Button onClick={candidates.reload}>刷新候选人</Button>
      </div>
      <ListFeedback error={positions.error} retry={positions.reload} />
      <ListFeedback loading={candidates.loading && !candidates.items.length} error={candidates.error}
        empty={!candidates.items.length ? '暂无匹配的候选人' : undefined} retry={candidates.cursor ? candidates.more : candidates.reload} />
      <ul className="personal-question-list">
        {candidates.items.map((candidate) => <li key={candidate.id}>
          <div className="personal-question-actions">
            <h3>{candidate.name}</h3>
            <Tag>{candidate.positionName}</Tag>
            <ResumeBadge status={candidate.parseStatus} />
          </div>
          <p>{candidate.email} · {candidate.fileName} · {formatCollectionDate(candidate.createdAt)}</p>
          <Button onClick={() => setCandidateId(candidate.id)}>查看详情</Button>
        </li>)}
      </ul>
      {candidates.cursor && <Button loading={candidates.loading} onClick={() => void candidates.more()}>加载更多</Button>}
    </section>}
    {candidateId && <CandidateDetails api={api} key={candidateId} id={candidateId}
      onClose={() => { setCandidateId(undefined); candidates.reload() }} />}
  </main>
}
