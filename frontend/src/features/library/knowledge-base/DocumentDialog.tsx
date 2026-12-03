import { Alert, App as AntApp, Button, Descriptions, Modal, Space, Spin } from 'antd'
import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { ApiError, describeApiError } from '../../../services/apiClient'
import { findCitationText } from './citationText'
import type { CitationDocument, CitationLocation, DocumentApi, DocumentPreview } from './documentApi'
import type { Document as DocumentRecord } from './knowledgeApi'

export type DocumentTarget = {
  id: string
  pageNumber?: number
  headingPath?: string[]
  startMs?: number
  citation?: CitationDocument
}
type OpenMode = 'detail' | 'preview'
const PdfCitationPreview = lazy(() => import('./PdfCitationPreview'))

const processing = {
  pending: '等待处理', running: '处理中', ready: '可用', failed: '处理失败',
}
const formats = { pdf: 'PDF', word: 'Word', powerpoint: 'PPT', markdown: 'Markdown', video: '视频', text: 'TXT' }

export function safeHttpUrl(value: string) {
  try {
    const url = new URL(value)
    if ((url.protocol === 'http:' || url.protocol === 'https:') && !url.username && !url.password) return url
  } catch { /* Invalid URLs cannot become media or link targets. */ }
  return null
}

export async function downloadOriginal(api: DocumentApi, id: string, filename: string, signal: AbortSignal) {
  const { url } = await api.download(id, signal)
  if (signal.aborted) return
  const address = safeHttpUrl(url)
  if (!address) throw new Error('原文件链接无效')
  const link = document.createElement('a')
  link.href = address.href
  link.rel = 'noreferrer'
  link.download = filename
  link.click()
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
      if (match >= 0) {
        match = -1
        break
      }
      match = i
    }
  }
  useEffect(() => {
    target.current?.scrollIntoView({ block: 'nearest' })
  }, [match])
  return (
    <>
      {path.length > 0 && match < 0 && <Alert type="info" title="无法定位到唯一的引用章节" />}
      <pre className="document-markdown" aria-label="Markdown 原文">
        {lines.map((line, i) => i === match
          ? <span key={i} ref={target}><mark>{line}</mark>{'\n'}</span>
          : <span key={i}>{line}{'\n'}</span>)}
      </pre>
    </>
  )
}

function TextPreview({ content, label, citation, markdownPath }: {
  content: string
  label: string
  citation?: CitationLocation
  markdownPath?: string[]
}) {
  const highlighted = useRef<HTMLElement>(null)
  const range = citation && findCitationText(content, citation.excerpt, citation)
  const start = range?.start
  const end = range?.end
  useEffect(() => {
    highlighted.current?.scrollIntoView({ block: 'center', inline: 'nearest' })
  }, [start, end])

  if (start === undefined || end === undefined) {
    return <>
      {citation && <Alert type="info" title="无法精确高亮引用片段" description={citation.excerpt} />}
      {markdownPath ? <MarkdownPreview content={content} path={markdownPath} />
        : <pre className="document-markdown" aria-label={label}>{content}</pre>}
    </>
  }

  return <pre className="document-markdown" aria-label={label}>
    {content.slice(0, start)}<mark ref={highlighted} className="document-citation-highlight">{content.slice(start, end)}</mark>{content.slice(end)}
  </pre>
}

export function DocumentDialog({ api, target, title, initialMode = 'detail', onClose }: {
  api: DocumentApi
  target: DocumentTarget
  title: string
  initialMode?: OpenMode
  onClose: () => void
}) {
  const { message } = AntApp.useApp()
  const [doc, setDoc] = useState<DocumentRecord>()
  const [detailError, setDetailError] = useState('')
  const [contentError, setContentError] = useState('')
  const [preview, setPreview] = useState<DocumentPreview & { originalText?: string }>()
  const [showPreview, setShowPreview] = useState(initialMode === 'preview')
  const [previewAttempt, setPreviewAttempt] = useState(0)
  const [detailAttempt, setDetailAttempt] = useState(0)
  const [downloading, setDownloading] = useState(false)
  const downloadRequest = useRef<AbortController | null>(null)
  const mediaPreview = preview && 'url' in preview ? preview : undefined
  const textPreview = preview && 'text' in preview ? preview : undefined
  const citationVersion = target.citation?.documentVersionId
  const citationChunk = target.citation?.chunkId

  useEffect(() => {
    const controller = new AbortController()
    void api.detail(target.id, controller.signal).then((detail) => {
      if (!controller.signal.aborted) setDoc(detail)
    }, (failure: unknown) => {
      if (!controller.signal.aborted) setDetailError(describeApiError(failure))
    })
    return () => controller.abort()
  }, [api, target.id, detailAttempt])

  useEffect(() => () => downloadRequest.current?.abort(), [])

  useEffect(() => {
    if (!showPreview || !doc) return
    const controller = new AbortController()
    const { signal } = controller

    async function load(kind: DocumentRecord['kind']) {
      try {
        const citation = citationVersion && citationChunk
          ? { documentVersionId: citationVersion, chunkId: citationChunk }
          : undefined
        const result = await api.preview(target.id, signal, citation)
        if (signal.aborted) return
        if ('text' in result) {
          setPreview(result)
          return
        }
        const address = safeHttpUrl(result.url)
        if (!address) throw new Error('原文件链接无效')
        if (kind === 'pdf' && !citation && target.pageNumber) address.hash = `page=${target.pageNumber}`
        if (kind === 'markdown' || kind === 'text') {
          const response = await fetch(address.href, { signal, credentials: 'omit', cache: 'no-store' })
          if (!response.ok) throw new Error('无法读取原文')
          const originalText = await response.text()
          if (!signal.aborted) setPreview({ ...result, url: address.href, originalText })
        } else if (!signal.aborted) {
          setPreview({ ...result, url: address.href })
        }
      } catch (failure) {
        if (signal.aborted) return
        setContentError(citationVersion && failure instanceof ApiError && [403, 404, 409].includes(failure.status)
          ? '引用文件或版本已不可访问'
          : describeApiError(failure))
      }
    }
    void load(doc.kind)
    return () => controller.abort()
  }, [api, doc, showPreview, previewAttempt, target.id, target.pageNumber, citationVersion, citationChunk])

  function reloadPreview() {
    setPreview(undefined)
    setContentError('')
    setShowPreview(true)
    setPreviewAttempt((value) => value + 1)
  }

  async function download() {
    if (!doc || downloadRequest.current) return
    const controller = new AbortController()
    downloadRequest.current = controller
    setDownloading(true)
    try {
      await downloadOriginal(api, target.id, doc.originalFilename, controller.signal)
    } catch (failure) {
      if (!controller.signal.aborted) void message.error(describeApiError(failure))
    } finally {
      setDownloading(false)
      downloadRequest.current = null
    }
  }

  return (
    <Modal title={doc?.name ?? title} width={showPreview ? 'min(1200px, 95vw)' : 580}
      centered={showPreview}
      classNames={showPreview ? { container: 'document-preview-container', body: 'document-preview-body' } : undefined}
      open onCancel={onClose} footer={<Space>
        {doc && <Button onClick={reloadPreview}>{showPreview ? '重新加载预览' : '预览文件'}</Button>}
        {doc && (!target.citation || preview) && <Button type="primary" loading={downloading}
          onClick={() => void download()}>下载原文件</Button>}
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
      {showPreview && doc && !preview && !contentError && <div role="status"><Spin size="small" /> 正在加载预览</div>}
      {mediaPreview && doc?.kind === 'pdf' && (target.citation
        ? <Suspense fallback={<div role="status"><Spin size="small" /> 正在加载 PDF 预览</div>}>
          <PdfCitationPreview url={mediaPreview.url} citation={mediaPreview.citation} pageNumber={target.pageNumber} />
        </Suspense>
        : <iframe className="document-pdf" title={target.pageNumber ? `PDF 第 ${target.pageNumber} 页` : 'PDF 原文'}
          src={mediaPreview.url} />)}
      {mediaPreview && doc?.kind === 'video' && <video
        className="document-video"
        src={mediaPreview.url}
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
      {mediaPreview?.originalText !== undefined && <TextPreview content={mediaPreview.originalText}
        label={doc?.kind === 'markdown' ? 'Markdown 原文' : 'TXT 原文'} citation={mediaPreview.citation}
        markdownPath={doc?.kind === 'markdown' ? mediaPreview.citation?.headingPath ?? target.headingPath : undefined} />}
      {textPreview && <>
        <Alert type="info" title={textPreview.truncated ? '仅展示部分正文，可下载原文件查看全文和排版' : '正文预览，下载原文件可查看原始排版'} />
        <TextPreview content={textPreview.text} label="文档正文" citation={textPreview.citation} />
      </>}
    </Modal>
  )
}
