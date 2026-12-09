import { Alert, Button, Card, Input, Modal, Select } from 'antd'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { describeApiError, isAborted } from '../../../services/apiClient'
import { isActiveJob } from '../../library/knowledge-base/useDocumentTasks'
import { formatCollectionDate, JobBadge, ListFeedback } from '../CollectionFeedback'
import { loadAll, readSession, safeLink, saveSession, useJob, usePagedList, useRequestLifetime } from '../collectionHooks'
import type { CollectionApi, CollectionInput, CollectionTask, MaterialSummary, ToolCall } from '../collectionApi'
import { MaterialBrowser, MaterialResults, type MaterialSelection } from '../MaterialBrowser'
import '../personal-collection.css'

type InputType = CollectionInput['inputType']
const inputs = {
  keywords: { label: '关键词', max: 500, placeholder: '输入关键词，例如 PostgreSQL 事务隔离' },
  url: { label: '网页地址', max: 2048, placeholder: '输入公开网页地址（https://…）' },
  goal: { label: '自然语言目标', max: 4000, placeholder: '描述想采集的资料，例如收集适合初学者的数据库索引实践' },
}
const inputText = (input: CollectionInput) => input.inputType === 'url' ? input.url :
  input.inputType === 'keywords' ? input.keywords : input.goal

function taskLabel(task: CollectionTask) {
  if (task.status !== 'succeeded') return undefined
  return task.resultStatus === 'partial' ? '部分成功' : task.resultStatus === 'empty' ? '无匹配资料' : '采集完成'
}

export default function PersonalCollectorPage({ api, userId, selected, materialTaskId, onSelect, onOrganize }: {
  api: CollectionApi; userId: string; selected: MaterialSelection; materialTaskId: string | null
  onSelect: (ids: MaterialSelection, taskId: string | null) => void; onOrganize: () => void
}) {
  const taskKey = 'zhiyu.collection.task.' + userId
  const requestKey = 'zhiyu.collection.submission.' + userId
  const [taskId, setTaskId] = useState<string | null>(() => readSession(taskKey, null))
  const [inputType, setInputType] = useState<InputType>('keywords')
  const [value, setValue] = useState('')
  const [tab, setTab] = useState<'results' | 'library'>('results')
  const [history, setHistory] = useState(false)
  const [busy, setBusy] = useState(false)
  const [submitError, setSubmitError] = useState('')
  const pending = useRef<{ scope: string; key: string } | null>(readSession(requestKey, null))
  const inFlight = useRef(false)
  const lifetime = useRequestLifetime()
  const job = useJob(taskId, api.collection)
  const task = job.value
  const active = task ? isActiveJob(task.status) : false
  const selectionTaskId = tab === 'library' ? null : taskId
  const currentSelection = materialTaskId === selectionTaskId ? selected : []

  function selectMaterials(ids: MaterialSelection) {
    onSelect(ids, selectionTaskId)
  }

  function selectTask(id: string) {
    setTaskId(id)
    saveSession(taskKey, id)
    setTab('results')
  }

  async function run(scope: string, action: (key: string) => Promise<CollectionTask>,
    afterAccepted?: (task: CollectionTask) => void) {
    if (inFlight.current) return
    inFlight.current = true
    setBusy(true)
    setSubmitError('')
    const signal = lifetime.current?.signal
    if (pending.current?.scope !== scope) {
      pending.current = { scope, key: crypto.randomUUID() }
      saveSession(requestKey, pending.current)
    }
    const submission = pending.current
    try {
      const next = await action(submission.key)
      const ownsSubmission = readSession<typeof submission | null>(requestKey, null)?.key === submission.key
      if (ownsSubmission) {
        saveSession(taskKey, next.id)
        saveSession(requestKey, null)
      }
      if (ownsSubmission || !signal?.aborted) afterAccepted?.(next)
      if (!signal?.aborted) {
        pending.current = null
        selectTask(next.id)
        job.refresh(next)
      }
    } catch (failure) {
      if (!signal?.aborted && !isAborted(failure)) setSubmitError(describeApiError(failure))
    } finally {
      inFlight.current = false
      if (!signal?.aborted) setBusy(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    const input = value.trim()
    if (!input) { setSubmitError('请输入采集目标'); return }
    const type = /^https?:\/\//i.test(input) ? 'url' : inputType
    if ([...input].length > inputs[type].max) { setSubmitError('采集目标超出长度限制'); return }
    let body: CollectionInput
    if (type === 'url') {
      if (!/^https?:\/\//.test(input) || !safeLink(input) || /\s/.test(input)) {
        setSubmitError('请输入有效的 HTTP 或 HTTPS 网页地址')
        return
      }
      body = { inputType: 'url', url: input }
    } else {
      body = type === 'goal' ? { inputType: 'goal', goal: input } : { inputType: 'keywords', keywords: input }
    }
    void run(JSON.stringify(body), (key) => api.collect(body, key), (next) => onSelect([], next.id))
  }

  return <main className="p2-page" data-testid="personal-collector">
    <header className="p2-page-head"><div><h1>采集</h1><p>从网页采集资料，选择素材后整理为 Markdown。</p></div>
      <Button onClick={() => setHistory(true)} data-testid="collection-history">采集记录</Button>
    </header>
    <form className="p2-panel p2-submit-row" onSubmit={submit}>
      <Select aria-label="采集输入类型" value={inputType} onChange={setInputType}
        options={Object.entries(inputs).map(([key, item]) => ({ value: key, label: item.label }))} />
      <Input value={value} onChange={(event) => setValue(event.target.value)} aria-label="采集目标"
        data-testid="collection-input" maxLength={inputType === 'keywords' ? 2048 : inputs[inputType].max}
        placeholder={inputs[inputType].placeholder} allowClear />
      <Button type="primary" htmlType="submit" loading={busy} data-testid="collection-start">开始采集</Button>
    </form>
    {submitError && <Alert type="error" showIcon title={submitError} />}
    <div className="p2-actions p2-section-navigation">
      <Button type={tab === 'results' ? 'primary' : 'default'} aria-pressed={tab === 'results'}
        onClick={() => setTab('results')}>本次采集</Button>
      <Button type={tab === 'library' ? 'primary' : 'default'} aria-pressed={tab === 'library'}
        onClick={() => setTab('library')}>已采集素材</Button>
      <span className="p2-spacer" />
      <span className="p2-muted" aria-live="polite">已选 {currentSelection.length} / 100 篇</span>
      {!!currentSelection.length && <Button type="link" onClick={() => selectMaterials([])}>清空选择</Button>}
      <Button type="primary" disabled={!currentSelection.length} onClick={onOrganize} data-testid="collection-organize">去整理</Button>
    </div>
    {tab === 'library' ? <section className="p2-panel" aria-label="已采集素材">
      <MaterialBrowser api={api} selected={currentSelection} onSelect={selectMaterials} />
    </section> : taskId ? <>
      <ListFeedback loading={!task} error={job.error} retry={() => job.refresh()} />
      {task && <CollectionDetails key={task.id} api={api} task={task} active={active} busy={busy}
        selected={currentSelection} onSelect={selectMaterials}
        onRetry={() => void run('retry:' + task.id, (key) => api.retryCollection(task.id, key))} />}
    </> : <section className="p2-panel">
      <ListFeedback empty="输入采集目标开始，或打开采集记录查看历史任务" />
    </section>}
    {history && <CollectionHistory api={api} activeId={taskId} onClose={() => setHistory(false)}
      onChoose={(id) => {
        if (materialTaskId !== id) onSelect([], id)
        selectTask(id)
        job.refresh()
        setHistory(false)
      }} />}
  </main>
}

function CollectionDetails({ api, task, active, busy, selected, onSelect, onRetry }: {
  api: CollectionApi; task: CollectionTask; active: boolean; busy: boolean; selected: MaterialSelection
  onSelect: (ids: MaterialSelection) => void; onRetry: () => void
}) {
  const [tools, setTools] = useState<ToolCall[]>([])
  const [materials, setMaterials] = useState<MaterialSummary[]>([])
  const [toolsError, setToolsError] = useState('')
  const [materialsError, setMaterialsError] = useState('')
  const [loading, setLoading] = useState(true)
  const [revision, setRevision] = useState(0)
  const refresh = () => setRevision((value) => value + 1)
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    const readTools = loadAll((cursor) => api.tools(task.id, cursor, signal)).then((items) => {
      if (!signal.aborted) {
        setTools(items.sort((left, right) => left.sequence - right.sequence))
        setToolsError('')
      }
    }).catch((failure: unknown) => {
      if (!signal.aborted) setToolsError(describeApiError(failure))
    })
    const readMaterials = loadAll((cursor) => api.candidates(task.id, cursor, signal)).then((items) => {
      if (!signal.aborted) {
        setMaterials(items)
        setMaterialsError('')
      }
    }).catch((failure: unknown) => {
      if (!signal.aborted) setMaterialsError(describeApiError(failure))
    })
    void Promise.all([readTools, readMaterials]).finally(() => {
      if (!signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [api, task, revision])
  const retryable = !active && task.failure?.retryable
  return <>
    <section className="p2-panel p2-stack" aria-label="采集过程">
      <div className="p2-actions">
        <h2>采集过程</h2>
        <JobBadge status={task.status} label={taskLabel(task)} />
        <span className="p2-spacer" />
        {retryable && <Button loading={busy} onClick={onRetry} data-testid="collection-retry">重试采集</Button>}
      </div>
      <div className="p2-task-input">{inputs[task.input.inputType].label} · {inputText(task.input)}</div>
      {task.failure && task.resultStatus !== 'partial' && <Alert type="error" showIcon title={task.failure.message} />}
      {task.resultStatus === 'partial' && <Alert type="warning" showIcon
        title={'已保留 ' + task.materialCount + ' 篇素材，' + task.failedSourceCount + ' 个来源失败'} />}
      <ListFeedback loading={loading && !tools.length} error={toolsError} retry={refresh}
        empty={!tools.length ? active ? '等待工具调用' : '本任务暂无工具记录' : undefined} />
      {!!tools.length && <ol className="p2-tool-list" data-testid="collection-tool-calls">
        {tools.map((tool) => {
          const source = tool.sourceUrl && safeLink(tool.sourceUrl)
          return <li key={tool.id} data-sequence={tool.sequence}>
            <span className="p2-sequence">{tool.sequence}</span>
            <div><b>{tool.toolName}</b>
              {source && <a href={source} target="_blank" rel="noreferrer">{tool.sourceUrl}</a>}
              {tool.summary && <span>{tool.summary}</span>}
              {tool.failure && <span className="p2-error-text">{tool.failure.message}</span>}
            </div>
            <JobBadge status={tool.status} />
            <time>{tool.elapsedMs === null ? '—' : tool.elapsedMs + ' ms'}</time>
          </li>
        })}
      </ol>}
    </section>
    <section className="p2-panel p2-stack" aria-label="候选素材">
      <div className="p2-actions"><h2>候选素材</h2><span className="p2-muted">{task.materialCount} 篇</span></div>
      <ListFeedback loading={loading && !materials.length} error={materialsError} retry={refresh}
        empty={!materials.length ? active ? '采集完成后可选择素材' :
          task.resultStatus === 'empty' ? '没有匹配的资料，可调整关键词或直接输入网页地址' : '本任务暂无可用素材' : undefined} />
      <MaterialResults api={api} items={materials} selected={selected} onSelect={onSelect}
        onUpdate={(updated) => setMaterials((items) => items.map((item) => item.id === updated.id ? updated : item))} />
    </section>
  </>
}

function CollectionHistory({ api, activeId, onClose, onChoose }: {
  api: CollectionApi; activeId: string | null; onClose: () => void; onChoose: (id: string) => void
}) {
  const list = usePagedList(api.collections)
  return <Modal open width={680} title="采集记录" onCancel={onClose} footer={<Button onClick={onClose}>关闭</Button>}>
    <div className="p2-stack p2-scroll">
      {list.items.map((task) => <Card key={task.id} size="small"><div className="p2-actions">
        <div className="p2-flex-fill"><strong className="p2-task-input">{inputText(task.input)}</strong>
          <div className="p2-muted">{formatCollectionDate(task.createdAt)} · {task.materialCount} 篇</div></div>
        <JobBadge status={task.status} label={taskLabel(task)} />
        <Button type="link" onClick={() => onChoose(task.id)} aria-current={activeId === task.id ? 'true' : undefined}>查看记录</Button>
      </div></Card>)}
      <ListFeedback loading={list.loading} error={list.error} retry={list.cursor ? list.more : list.reload}
        empty={!list.items.length ? '暂无采集记录' : undefined} />
      {list.cursor && <Button loading={list.loading} onClick={list.more}>加载更多记录</Button>}
    </div>
  </Modal>
}
