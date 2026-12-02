import { Alert, Button, Descriptions, Modal, Space, Spin } from 'antd'
import { useEffect, useRef, useState } from 'react'
import { describeApiError } from '../../../services/apiClient'
import type { DocumentApi } from './documentApi'
import type { Document as DocumentRecord } from './knowledgeApi'

export type DocumentTarget = { id: string; pageNumber?: number; headingPath?: string[]; startMs?: number }
type OpenMode = 'detail' | 'preview'

const processing = {
  pending: '等待处理', running: '处理中', ready: '可用', failed: '处理失败',
}
const formats = { pdf: 'PDF', word: 'Word', powerpoint: 'PPT', markdown: 'Markdown', video: '视频' }

export function safeHttpUrl(value: string) {
  try {
    const url = new URL(value)
    if ((url.protocol === 'http:' || url.protocol === 'https:') && !url.username && !url.password) return url
  } catch { /* Invalid URLs cannot become media or link targets. */ }
  return null
}

function MarkdownPreview({ content, path }: { content: string; path: string[] }) {
  const target = useRef<HTMLSpanElement>(null)
  const lines = content.split(/\r?\n/)
  const parents: string[] = []
  let match = -1
  let fence = ''
  for (const [i, line] of lines.entries()) {
    const delimiter = line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/)
    if (delimiter) {
      const [, marker, suffix] = delimiter
      if (!fence) fence = marker
      else if (marker.startsWith(fence) && !suffix.trim()) fence = ''
      continue
    }
    if (fence) continue
    const atx = line.match(/^ {0,3}(#{1,6})[ \t]+(.+?)\s*#*\s*$/)
    if (!atx) continue
    const level = atx[1].length
    parents.splice(level - 1)
    parents[level - 1] = atx[2]
    const headings = parents.filter(Boolean)
    if (path.length === headings.length && headings.every((heading, index) => heading === path[index])) {
      match = i
      break
    }
  }
  useEffect(() => {
    target.current?.scrollIntoView({ block: 'nearest' })
  }, [match])
  return (
    <>
      {path.length > 0 && match < 0 && <Alert type="info" title="原文中未找到引用章节" />}
      <pre className="document-markdown" aria-label="Markdown 原文">
        {lines.map((line, i) => i === match
          ? <span key={i} ref={target}><mark>{line}</mark>{'\n'}</span>
          : <span key={i}>{line}{'\n'}</span>)}
      </pre>
    </>
  )
}

export function DocumentDialog({ api, target, title, initialMode = 'detail', onClose }: {
  api: DocumentApi
  target: DocumentTarget
  title: string
  initialMode?: OpenMode
  onClose: () => void
}) {
  const [doc, setDoc] = useState<DocumentRecord>()
  const [detailError, setDetailError] = useState('')
  const [contentError, setContentError] = useState('')
  const [preview, setPreview] = useState<{ url: string; markdown?: string }>()
  const [showPreview, setShowPreview] = useState(initialMode === 'preview')
  const [previewAttempt, setPreviewAttempt] = useState(0)
  const [detailAttempt, setDetailAttempt] = useState(0)
  const [downloading, setDownloading] = useState(false)
  const downloadRequest = useRef<AbortController | null>(null)
  const canPreview = doc && (doc.kind === 'pdf' || doc.kind === 'markdown' || doc.kind === 'video')

  useEffect(() => {
    const controller = new AbortController()
    void api.detail(target.id, controller.signal).then(setDoc, (failure: unknown) => {
      if (!controller.signal.aborted) setDetailError(describeApiError(failure))
    })
    return () => controller.abort()
  }, [api, target.id, detailAttempt])

  useEffect(() => () => downloadRequest.current?.abort(), [])

  useEffect(() => {
    if (!canPreview || !showPreview || !doc) return
    const controller = new AbortController()
    const { signal } = controller

    async function load(kind: DocumentRecord['kind']) {
      try {
        const { url } = await api.content(target.id, 'inline', signal)
        const address = safeHttpUrl(url)
        if (!address) throw new Error('原文件链接无效')
        if (kind === 'pdf' && target.pageNumber) address.hash = `page=${target.pageNumber}`
        if (kind === 'markdown') {
          const response = await fetch(address.href, { signal, credentials: 'omit', cache: 'no-store' })
          if (!response.ok) throw new Error('无法读取 Markdown 原文')
          const markdown = await response.text()
          if (!signal.aborted) setPreview({ url: address.href, markdown })
        } else if (!signal.aborted) {
          setPreview({ url: address.href })
        }
      } catch (failure) {
        if (!signal.aborted) setContentError(describeApiError(failure))
      }
    }
    void load(doc.kind)
    return () => controller.abort()
  }, [api, doc, canPreview, showPreview, previewAttempt, target.id, target.pageNumber])

  function reloadPreview() {
    setPreview(undefined)
    setContentError('')
    setShowPreview(true)
    setPreviewAttempt((value) => value + 1)
  }

  async function download() {
    if (downloadRequest.current) return
    const controller = new AbortController()
    downloadRequest.current = controller
    setDownloading(true)
    setContentError('')
    try {
      const { url } = await api.content(target.id, 'attachment', controller.signal)
      const address = safeHttpUrl(url)
      if (!address) throw new Error('原文件链接无效')
      const link = document.createElement('a')
      link.href = address.href
      link.rel = 'noreferrer'
      link.download = doc?.originalFilename ?? ''
      link.click()
    } catch (failure) {
      if (!controller.signal.aborted) setContentError(describeApiError(failure))
    } finally {
      setDownloading(false)
      downloadRequest.current = null
    }
  }

  return (
    <Modal title={doc?.name ?? title} width={showPreview && canPreview ? 880 : 580}
      open onCancel={onClose} footer={<Space>
        {canPreview && <Button onClick={reloadPreview}>{showPreview ? '重新加载预览' : '预览文件'}</Button>}
        {doc && <Button type="primary" loading={downloading} onClick={() => void download()}>下载原文件</Button>}
        <Button onClick={onClose}>关闭</Button>
      </Space>}>
      {detailError && <Alert type="error" showIcon title={detailError} action={<Button onClick={() => {
        setDetailError('')
        setDetailAttempt((attempt) => attempt + 1)
      }}>重试</Button>} />}
      {!doc && !detailError && <div role="status"><Spin size="small" /> 加载文档详情</div>}
      {doc && <Descriptions size="small" column={2} items={[
        { key: 'name', label: '原文件名', children: doc.originalFilename, span: 2 },
        { key: 'kind', label: '类型', children: formats[doc.kind] },
        { key: 'status', label: '索引状态', children: processing[doc.processingStatus] },
        { key: 'loc', label: '来源', children: doc.source === 'upload' ? '上传' : '整理导入' },
        { key: 'size', label: '文件大小', children: new Intl.NumberFormat('zh-CN').format(doc.sizeBytes) + ' 字节' },
      ]} />}
      {contentError && <Alert className="directory-alert" type="error" showIcon title={contentError} />}
      {showPreview && canPreview && !preview && !contentError && <div role="status"><Spin size="small" /> 正在打开原文件</div>}
      {preview && doc?.kind === 'pdf' && <iframe className="document-pdf"
        title={target.pageNumber ? `PDF 第 ${target.pageNumber} 页` : 'PDF 原文'} src={preview.url} />}
      {preview && doc?.kind === 'video' && <video
        className="document-video"
        src={preview.url}
        aria-label="原视频"
        controls
        preload="metadata"
        onError={() => setContentError('视频当前无法播放，请重新加载预览')}
        onLoadedMetadata={(event) => {
          if (target.startMs === undefined) return
          const player = event.currentTarget
          player.currentTime = target.startMs / 1000
        }}
      />}
      {preview?.markdown !== undefined && <MarkdownPreview content={preview.markdown} path={target.headingPath ?? []} />}
    </Modal>
  )
}
