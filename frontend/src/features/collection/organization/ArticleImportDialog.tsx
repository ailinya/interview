import { Alert, Button, Empty, Modal, Progress, Select, Space } from 'antd'
import { useCallback, useEffect, useRef, useState } from 'react'
import { KnowledgeTree } from '../../../components/KnowledgeTree'
import { describeApiError, isAborted } from '../../../services/apiClient'
import type { DocumentApi, DocumentJob } from '../../library/knowledge-base/documentApi'
import type { KnowledgeApi } from '../../library/knowledge-base/knowledgeApi'
import type { DocumentTasks } from '../../library/knowledge-base/useDocumentTasks'
import { getLocation, usePersonalKnowledge } from '../../library/knowledge-base/usePersonalKnowledge'
import { formatCollectionDate, JobBadge, ListFeedback } from '../CollectionFeedback'
import { useJob, usePagedList, useRequestLifetime } from '../collectionHooks'
import type { ArticleSummary, ArticleVersion, CollectionApi } from '../collectionApi'
import { ArticleSources, MarkdownPreview } from './MarkdownPreview'

const stageLabel: Record<DocumentJob['stage'], string> = {
  queued: '等待处理', parse: '解析 Markdown', chunk: '切分内容', embed: '生成向量',
  vector_index: '写入向量索引', text_index: '写入全文索引', publish: '发布索引',
}

export function ArticleImportDialog({ api, knowledge, documents, tasks, article, onClose, onLibrary }: {
  api: CollectionApi; knowledge: KnowledgeApi; documents: DocumentApi; tasks: DocumentTasks
  article: ArticleSummary; onClose: () => void; onLibrary: () => void
}) {
  const [versionId, setVersionId] = useState(article.currentVersionId)
  const [folder, setFolder] = useState('')
  const [submission, setSubmission] = useState<{ documentId: string; jobId: string }>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [versionPreview, setVersionPreview] = useState(false)
  const pending = useRef<{ scope: string; key: string } | null>(null)
  const retryKey = useRef<string | null>(null)
  const inFlight = useRef(false)
  const lifetime = useRequestLifetime()
  const tree = usePersonalKnowledge(knowledge)
  const listVersions = useCallback((cursor: string | null, signal: AbortSignal) =>
    api.versions(article.id, cursor, signal), [api, article.id])
  const versions = usePagedList(listVersions)
  const job = useJob(submission?.jobId ?? null, documents.job)
  const branchFailure = Object.entries(tree.branches).find(([, branch]) => branch.error)
  const branchLoading = Object.values(tree.branches).some((branch) => branch.loading)
  const target = tree.byId.get(folder)
  const scopes = tree.items.filter(({ kind }) => kind !== 'file')
  const version = versions.items.find(({ id }) => id === versionId)

  async function execute() {
    if (!version || !target || target.kind === 'file' || inFlight.current) return
    inFlight.current = true
    const signal = lifetime.current?.signal
    const body = {
      articleVersionId: version.id, ...getLocation(target),
    }
    const scope = JSON.stringify(body)
    if (pending.current?.scope !== scope) pending.current = { scope, key: crypto.randomUUID() }
    setBusy(true)
    setError('')
    try {
      const result = await api.importArticle(article.id, body, pending.current.key)
      if (!signal?.aborted) {
        setSubmission(result)
        if (submission?.jobId === result.jobId) job.refresh()
        pending.current = null
        tasks.documentsChanged()
      }
    } catch (failure) {
      if (!signal?.aborted && !isAborted(failure)) setError(describeApiError(failure))
    } finally {
      inFlight.current = false
      if (!signal?.aborted) setBusy(false)
    }
  }

  async function retry() {
    if (!submission || inFlight.current) return
    inFlight.current = true
    const signal = lifetime.current?.signal
    retryKey.current ??= crypto.randomUUID()
    setBusy(true)
    setError('')
    try {
      const next = await documents.retry(submission.jobId, retryKey.current)
      if (!signal?.aborted) {
        retryKey.current = null
        job.refresh(next)
        tasks.documentsChanged()
      }
    } catch (failure) {
      if (!signal?.aborted && !isAborted(failure)) setError(describeApiError(failure))
    } finally {
      inFlight.current = false
      if (!signal?.aborted) setBusy(false)
    }
  }

  function changeTarget(nextFolder: string) {
    setFolder(nextFolder)
    tree.select(nextFolder)
    setSubmission(undefined)
    setError('')
    retryKey.current = null
  }

  return <>
    <Modal open width={660} title="导入知识库" onCancel={onClose} closable={!busy} keyboard={!busy} mask={{ closable: !busy }}
      footer={<Space wrap>
        {submission && <Button onClick={onLibrary}>前往知识库</Button>}
        <Button disabled={busy} onClick={onClose}>{submission ? '完成' : '取消'}</Button>
        <Button type="primary" loading={busy} disabled={!target || target.kind === 'file' || !version}
          onClick={() => void execute()} data-testid="article-import-submit">{submission ? '再次导入' : '确认导入'}</Button>
      </Space>}>
      <div className="p2-stack" data-testid="article-import-dialog">
        <p>《{article.title}》</p>
        <label id="article-import-versions">已保存版本</label>
        <div className="p2-actions">
          <Select value={version?.id} placeholder="选择已保存版本" aria-labelledby="article-import-versions"
            data-testid="article-import-version" loading={versions.loading} disabled={busy} className="p2-flex-fill"
            options={versions.items.map((item) => ({
              value: item.id, label: '版本 ' + item.version + ' · ' + item.title + ' · ' + formatCollectionDate(item.createdAt),
            }))}
            onChange={(id) => { setVersionId(id); setSubmission(undefined); setError(''); retryKey.current = null }} />
          <Button disabled={!version || busy} onClick={() => setVersionPreview(true)}>预览版本</Button>
        </div>
        <ListFeedback error={versions.error} retry={versions.cursor ? versions.more : versions.reload}
          empty={!versions.items.length && !versions.loading ? '暂无可选版本' : undefined} />
        {versions.cursor && <Button size="small" onClick={versions.more} loading={versions.loading}>加载更多版本</Button>}
        <h3>目标目录</h3>
        <ListFeedback loading={tree.libraries.loading || branchLoading} error={tree.libraries.error} retry={tree.loadLibraries} />
        {branchFailure && <ListFeedback error={branchFailure[1].error} retry={() => {
          const parent = tree.byId.get(branchFailure[0])
          if (parent && parent.kind !== 'file') tree.loadBranch(parent)
        }} />}
        {!tree.libraries.loading && !tree.libraries.error && !scopes.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="请先新建知识库"><Button onClick={onLibrary}>前往知识库</Button></Empty>}
        {!!scopes.length && <div className="p2-directory-tree" data-testid="article-import-directory">
          <KnowledgeTree items={scopes} selectedId={folder} expandedIds={tree.expandedIds}
            onSelect={(id) => { if (!busy) changeTarget(id) }} onExpand={tree.expand} />
        </div>}
        {target && <p className="p2-muted">将导入到 {target.name}{target.kind === 'library' ? '（根目录）' : ''}</p>}
        {error && <Alert type="error" showIcon title={error} />}
        {submission && <section className="p2-stack p2-import-status" aria-label="索引状态" data-testid="article-import-status">
          <h3>索引状态</h3>
          <ListFeedback error={job.error} loading={!job.value} retry={() => job.refresh()} />
          {job.value && <>
            <JobBadge status={job.value.status} label={job.value.status === 'succeeded' ? '已发布索引' :
              job.value.status === 'running' || job.value.status === 'pending' ? stageLabel[job.value.stage] : undefined} />
            {job.value.progressPercent !== null && <Progress percent={job.value.progressPercent} size="small" />}
            {job.value.failure && <Alert type="error" showIcon title={job.value.failure.message} />}
            {job.value.status === 'failed' && job.value.failure?.retryable &&
              <Button loading={busy} onClick={() => void retry()}>重试索引</Button>}
          </>}
        </section>}
      </div>
    </Modal>
    {versionPreview && <VersionPreview api={api} articleId={article.id} versionId={versionId} onClose={() => setVersionPreview(false)} />}
  </>
}

function VersionPreview({ api, articleId, versionId, onClose }: {
  api: CollectionApi; articleId: string; versionId: string; onClose: () => void
}) {
  const [version, setVersion] = useState<ArticleVersion>()
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    setError('')
    void api.version(articleId, versionId, signal).then((next) => {
      if (!signal.aborted) setVersion(next)
    }).catch((failure: unknown) => {
      if (!signal.aborted) setError(describeApiError(failure))
    })
    return () => controller.abort()
  }, [api, articleId, versionId, revision])
  return <Modal open width={760} title={version ? '版本 ' + version.version + ' · ' + version.title : '版本预览'}
    onCancel={onClose} footer={<Button onClick={onClose}>关闭</Button>}>
    <ListFeedback loading={!version} error={error} retry={() => setRevision((value) => value + 1)} />
    {version && <div className="p2-scroll">
      <MarkdownPreview markdown={version.markdown} /><ArticleSources sources={version.sources} />
    </div>}
  </Modal>
}
