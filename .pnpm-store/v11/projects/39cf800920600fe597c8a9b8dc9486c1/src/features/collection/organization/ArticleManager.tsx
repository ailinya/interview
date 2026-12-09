import { Alert, App as AntApp, Button, Checkbox, Input, Modal } from 'antd'
import { useCallback, useRef, useState } from 'react'
import { Icon } from '../../../components/Icon'
import { describeApiError, isAborted } from '../../../services/apiClient'
import { formatCollectionDate, ListFeedback } from '../CollectionFeedback'
import { loadAll, usePagedList, useRequestLifetime } from '../collectionHooks'
import type { ArticleSummary, CollectionApi } from '../collectionApi'

type Deletion =
  | { mode: 'single'; article: ArticleSummary }
  | { mode: 'selected'; articles: ArticleSummary[]; key: string }
  | { mode: 'all'; count: number; key: string }

export function ArticleManager({ api, onCreate, onOpen, onImport }: {
  api: CollectionApi; onCreate: () => void; onOpen: (id: string) => void
  onImport: (article: ArticleSummary) => void
}) {
  const { message } = AntApp.useApp()
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<ArticleSummary[]>([])
  const [deletion, setDeletion] = useState<Deletion | null>(null)
  const [actionError, setActionError] = useState('')
  const [deleteError, setDeleteError] = useState('')
  const [busy, setBusy] = useState(false)
  const inFlight = useRef(false)
  const lifetime = useRequestLifetime()
  const fetchArticles = useCallback((cursor: string | null, signal: AbortSignal) =>
    api.articles(query, cursor, signal), [api, query])
  const list = usePagedList(fetchArticles)
  const selectedIds = new Set(selected.map(({ id }) => id))
  const allVisible = list.items.length > 0 && list.items.every(({ id }) => selectedIds.has(id))
  const someVisible = list.items.some(({ id }) => selectedIds.has(id))

  async function confirmScope(mode: 'selected' | 'all' | 'matching') {
    if (inFlight.current) return
    setActionError('')
    setDeleteError('')
    if (mode === 'selected') {
      setDeletion({ mode, articles: selected, key: crypto.randomUUID() })
      return
    }
    const signal = lifetime.current?.signal
    inFlight.current = true
    setBusy(true)
    try {
      const entries = await loadAll((cursor) => api.articles(mode === 'all' ? '' : query, cursor, signal))
      if (signal?.aborted) return
      if (mode === 'all') {
        if (!entries.length) { message.info('当前账号没有可删除的文章'); return }
        setDeletion({ mode, count: entries.length, key: crypto.randomUUID() })
      } else if (entries.length > 500) {
        setActionError('批量选择最多 500 篇，请缩小搜索范围')
      } else {
        setSelected(entries)
      }
    } catch (failure) {
      if (!signal?.aborted && !isAborted(failure)) setActionError(describeApiError(failure))
    } finally {
      inFlight.current = false
      if (!signal?.aborted) setBusy(false)
    }
  }

  async function remove() {
    if (!deletion || inFlight.current) return
    const signal = lifetime.current?.signal
    inFlight.current = true
    setBusy(true)
    setDeleteError('')
    try {
      let count: number
      if (deletion.mode === 'single') {
        await api.deleteArticle(deletion.article.id)
        count = 1
      } else {
        const body = deletion.mode === 'all' ? { scope: 'all' as const } :
          { scope: 'selected' as const, articleIds: deletion.articles.map(({ id }) => id) }
        count = (await api.deleteArticles(body, deletion.key)).deletedCount
      }
      if (signal?.aborted) return
      setDeletion(null)
      setSelected((current) => deletion.mode === 'single'
        ? current.filter(({ id }) => id !== deletion.article.id) : [])
      list.reload()
      message.success('已删除 ' + count + ' 篇文章')
    } catch (failure) {
      if (!signal?.aborted && !isAborted(failure)) setDeleteError(describeApiError(failure))
    } finally {
      inFlight.current = false
      if (!signal?.aborted) setBusy(false)
    }
  }

  return <section className="p2-panel p2-stack" aria-label="文章管理" data-testid="article-manager">
    <div className="p2-actions">
      <Input.Search placeholder="搜索文章标题" aria-label="搜索文章标题" allowClear maxLength={200}
        className="p2-search" onSearch={setQuery} />
      <span className="p2-spacer" />
      <Button onClick={onCreate}>开始整理</Button>
      <Button danger disabled={!selected.length || busy} onClick={() => void confirmScope('selected')}
        data-testid="article-delete-selected">删除所选{selected.length ? '（' + selected.length + '）' : ''}</Button>
      <Button danger disabled={busy || (!query && !list.items.length)} onClick={() => void confirmScope('all')}
        data-testid="article-delete-all">删除全部</Button>
    </div>
    {actionError && <Alert type="error" showIcon title={actionError} />}
    {!!list.items.length && <div className="p2-actions">
      <Checkbox checked={allVisible} indeterminate={!allVisible && someVisible} disabled={busy} onChange={(event) => {
        if (event.target.checked) {
          const next = [...selected, ...list.items.filter(({ id }) => !selectedIds.has(id))]
          if (next.length > 500) { setActionError('批量选择最多 500 篇'); return }
          setSelected(next)
        } else {
          const visible = new Set(list.items.map(({ id }) => id))
          setSelected(selected.filter(({ id }) => !visible.has(id)))
        }
        setActionError('')
      }}>全选已加载</Checkbox>
      {list.cursor && <Button size="small" type="link" disabled={busy} onClick={() => void confirmScope('matching')}>
        全选{query ? '搜索结果' : '全部文章'}</Button>}
      <span className="p2-muted" aria-live="polite">已选 {selected.length} 篇</span>
      {!!selected.length && <Button size="small" type="link" disabled={busy} onClick={() => setSelected([])}>清空选择</Button>}
    </div>}
    {list.items.length > 0 && <ul className="p2-article-list">
      {list.items.map((article) => <li key={article.id} data-article-id={article.id}>
        <Checkbox checked={selectedIds.has(article.id)} disabled={busy} aria-label={'选择文章 ' + article.title}
          onChange={(event) => {
            if (event.target.checked && selected.length >= 500) { setActionError('批量选择最多 500 篇'); return }
            setSelected(event.target.checked ? [...selected, article] : selected.filter(({ id }) => id !== article.id))
          }} />
        <Icon name="doc" size={20} />
        <div className="p2-flex-fill p2-article-summary">
          <h3>{article.title}</h3>
          {article.summary && <p title={article.summary}>{article.summary}</p>}
          <span className="p2-muted">更新于 {formatCollectionDate(article.updatedAt)}</span>
        </div>
        <div className="p2-actions">
          <Button onClick={() => onOpen(article.id)} aria-label={'打开 ' + article.title}>打开</Button>
          <Button onClick={() => onImport(article)} aria-label={'导入知识库 ' + article.title}>导入知识库</Button>
          <Button danger disabled={busy} aria-label={'删除 ' + article.title} onClick={() => {
            setDeleteError('')
            setDeletion({ mode: 'single', article })
          }}>删除</Button>
        </div>
      </li>)}
    </ul>}
    <ListFeedback loading={list.loading} error={list.error} retry={list.cursor ? list.more : list.reload}
      empty={!list.items.length ? query ? '没有匹配的文章，请调整搜索条件' : '暂无整理文章，选择素材开始整理' : undefined} />
    {list.cursor && <Button loading={list.loading} onClick={list.more}>加载更多文章</Button>}
    {deletion && <Modal open title={deletion.mode === 'all' ? '删除账号下全部文章' :
      deletion.mode === 'single' ? '删除文章' : '删除所选文章'} okText="确认删除" cancelText="取消"
      okButtonProps={{ danger: true }} confirmLoading={busy} closable={!busy}
      mask={{ closable: !busy }} keyboard={!busy}
      onCancel={() => { if (!busy) setDeletion(null) }} onOk={() => void remove()}>
      <div className="p2-stack">
        {deletion.mode === 'all' ? <p>将删除当前账号下全部文章（当前共 {deletion.count} 篇），包括搜索结果之外的文章。此操作不可撤销。</p> :
          deletion.mode === 'single' ? <p>将删除 1 篇文章《{deletion.article.title}》。此操作不可撤销。</p> :
            <><p>将删除以下 {deletion.articles.length} 篇文章。此操作不可撤销。</p>
              <ul className="p2-scroll p2-delete-list">{deletion.articles.map(({ id, title }) => <li key={id}>{title}</li>)}</ul></>}
        {deleteError && <Alert type="error" showIcon title={deleteError} />}
      </div>
    </Modal>}
  </section>
}
