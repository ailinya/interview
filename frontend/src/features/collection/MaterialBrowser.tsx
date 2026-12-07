import { Alert, Button, Card, Checkbox, Empty, Input, Modal, Space, Tag } from 'antd'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Icon } from '../../components/Icon'
import { describeApiError } from '../../services/apiClient'
import { formatCollectionDate, ListFeedback } from './CollectionFeedback'
import { safeLink, usePagedList, useRequestLifetime } from './collectionHooks'
import type { CollectionApi, Material, MaterialSummary } from './collectionApi'

export type MaterialSelection = string[]

export function MaterialBrowser({ api, selected, onSelect, compact = false }: {
  api: CollectionApi; selected: MaterialSelection; onSelect: (ids: MaterialSelection) => void; compact?: boolean
}) {
  const [query, setQuery] = useState('')
  const [favorite, setFavorite] = useState(false)
  const load = useCallback((cursor: string | null, signal: AbortSignal) =>
    api.materials(query, favorite, cursor, signal), [api, favorite, query])
  const list = usePagedList(load)

  return <div className="p2-stack">
    <div className="p2-actions">
      <Input.Search placeholder="搜索已采集素材" aria-label="搜索已采集素材" allowClear maxLength={200}
        onSearch={setQuery} className="p2-search" />
      <Checkbox checked={favorite} onChange={(event) => setFavorite(event.target.checked)}>仅看收藏</Checkbox>
    </div>
    <MaterialResults api={api} items={list.items} selected={selected} onSelect={onSelect}
      onUpdate={(item) => list.update((items) => items.flatMap((old) =>
        old.id === item.id ? favorite && !item.favorite ? [] : [item] : [old]))}
      compact={compact} />
    <ListFeedback error={list.error} loading={list.loading} retry={list.cursor ? list.more : list.reload}
      empty={list.items.length === 0 ? query || favorite ? '没有匹配的素材' : '暂无素材，请先采集文章' : undefined} />
    {list.cursor && <Button onClick={list.more} loading={list.loading}>加载更多素材</Button>}
  </div>
}

export function MaterialResults({ api, items, selected, onSelect, onUpdate, compact = false }: {
  api: CollectionApi; items: MaterialSummary[]; selected: MaterialSelection; onSelect: (ids: MaterialSelection) => void
  onUpdate: (item: MaterialSummary) => void; compact?: boolean
}) {
  const [preview, setPreview] = useState<MaterialSummary | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState<string[]>([])
  const inFlight = useRef(new Set<string>())
  const lifetime = useRequestLifetime()

  async function toggleFavorite(material: MaterialSummary) {
    if (inFlight.current.has(material.id)) return
    const signal = lifetime.current?.signal
    inFlight.current.add(material.id)
    setBusy((ids) => [...ids, material.id])
    setError('')
    try {
      const updated = await api.favorite(material.id, !material.favorite, signal)
      if (!signal?.aborted) onUpdate(updated)
    } catch (failure) {
      if (!signal?.aborted) setError(describeApiError(failure))
    } finally {
      inFlight.current.delete(material.id)
      if (!signal?.aborted) setBusy((ids) => ids.filter((id) => id !== material.id))
    }
  }

  return <>
    {error && <Alert type="error" showIcon title={error} />}
    <div className={compact ? 'p2-material-list' : 'p2-material-grid'}>
      {items.map((item) => {
        const chosen = selected.includes(item.id)
        const source = safeLink(item.sourceUrl)
        const label = item.sourceName || (source ? new URL(source).hostname : '原始来源')
        return <Card key={item.id} size="small" className="p2-material" data-material-id={item.id}>
          <div className="p2-material-head">
            <Checkbox checked={chosen} disabled={!chosen && selected.length >= 100} aria-label={'选择素材 ' + item.title}
              onChange={(event) => onSelect(event.target.checked ? [...selected, item.id] : selected.filter((id) => id !== item.id))} />
            <span title={label}>{label}</span>
            <Button type="text" size="small" aria-pressed={item.favorite} loading={busy.includes(item.id)}
              aria-label={(item.favorite ? '取消收藏 ' : '收藏 ') + item.title} onClick={() => void toggleFavorite(item)}>
              <Icon name="bookmark" size={16} />{item.favorite ? '已收藏' : '收藏'}
            </Button>
          </div>
          <h3 title={item.title}>{item.title}</h3>
          {!compact && <p className="p2-material-summary" title={item.summary}>{item.summary}</p>}
          <div className="p2-muted p2-material-date">{item.publishedAt ? '发布于 ' + formatCollectionDate(item.publishedAt) : '采集于 ' + formatCollectionDate(item.collectedAt)}</div>
          {!compact && !!item.tags.length && <div className="p2-tags">
            {[...new Set(item.tags)].map((tag) => <Tag key={tag} title={tag}>{tag}</Tag>)}
          </div>}
          <div className="p2-actions">
            <Button type="link" size="small" onClick={() => setPreview(item)} aria-label={'预览 ' + item.title}>预览</Button>
            {source && <a href={source} target="_blank" rel="noreferrer">原文 <Icon name="arrow" size={12} /></a>}
          </div>
        </Card>
      })}
    </div>
    {preview && <MaterialPreview key={preview.id} api={api} item={preview} onClose={() => setPreview(null)} />}
  </>
}

function MaterialPreview({ api, item, onClose }: { api: CollectionApi; item: MaterialSummary; onClose: () => void }) {
  const [material, setMaterial] = useState<Material>()
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const source = safeLink(item.sourceUrl)
  useEffect(() => {
    const controller = new AbortController()
    setError('')
    void api.material(item.id, controller.signal).then((value) => {
      if (!controller.signal.aborted) setMaterial(value)
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setError(describeApiError(failure))
    })
    return () => controller.abort()
  }, [api, item.id, revision])

  return <Modal open width={760} title={item.title} onCancel={onClose}
    footer={<Space>{source && <Button href={source} target="_blank" rel="noreferrer">打开原文</Button>}
      <Button onClick={onClose}>关闭</Button></Space>}>
    <ListFeedback loading={!material} error={error} retry={() => setRevision((value) => value + 1)} />
    {material && <div className="p2-scroll">
      <p className="p2-muted">{item.sourceName ?? source} · {formatCollectionDate(item.publishedAt ?? item.collectedAt)}</p>
      {material.bodyText ? <div className="p2-plain-text">{material.bodyText}</div> :
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无可预览正文" />}
    </div>}
  </Modal>
}
