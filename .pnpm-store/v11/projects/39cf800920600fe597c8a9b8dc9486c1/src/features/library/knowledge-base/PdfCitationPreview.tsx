import { Alert, Button, Space, Spin } from 'antd'
import { GlobalWorkerOptions, TextLayer, getDocument, type PDFDocumentProxy, type RenderTask } from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import 'pdfjs-dist/web/pdf_viewer.css'
import { useEffect, useRef, useState } from 'react'
import { findCitationText } from './citationText'
import type { CitationBox, CitationLocation } from './documentApi'

GlobalWorkerOptions.workerSrc = workerUrl

function textBoxes(layer: TextLayer, excerpt: string, bounds: DOMRect): CitationBox[] {
  const items = layer.textContentItemsStr
  const match = findCitationText(items.join('\n'), excerpt)
  if (!match || !bounds.width || !bounds.height) return []

  const boxes: CitationBox[] = []
  let offset = 0
  for (const [index, text] of items.entries()) {
    const start = Math.max(0, match.start - offset)
    const end = Math.min(text.length, match.end - offset)
    const node = layer.textDivs[index]?.firstChild
    offset += text.length + 1
    if (!node || end <= start) continue
    const range = document.createRange()
    range.setStart(node, start)
    range.setEnd(node, end)
    for (const rect of range.getClientRects()) {
      if (rect.width > 0 && rect.height > 0) boxes.push({
        x: (rect.left - bounds.left) / bounds.width,
        y: (rect.top - bounds.top) / bounds.height,
        width: rect.width / bounds.width,
        height: rect.height / bounds.height,
      })
    }
  }
  return boxes
}

type PageResult = {
  pageNumber: number
  boxes: CitationBox[]
}

export default function PdfCitationPreview({ url, citation, pageNumber }: {
  url: string
  citation?: CitationLocation
  pageNumber?: number
}) {
  const requestedPage = citation?.pageNumber ?? pageNumber
  const [pdf, setPdf] = useState<PDFDocumentProxy>()
  const [selectedPage, setSelectedPage] = useState<number>()
  const [width, setWidth] = useState(0)
  const [loadError, setLoadError] = useState(false)
  const [pageError, setPageError] = useState(false)
  const [result, setResult] = useState<PageResult>()
  const view = useRef<HTMLDivElement>(null)
  const surface = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const textContainer = useRef<HTMLDivElement>(null)
  const firstHighlight = useRef<HTMLSpanElement>(null)

  const citedPage = Math.min(Math.max(1, requestedPage ?? 1), pdf?.numPages ?? Infinity)
  const currentPage = selectedPage ?? citedPage
  const highlightCurrentPage = currentPage === requestedPage
  const pageResult = result?.pageNumber === currentPage ? result : undefined

  useEffect(() => {
    const task = getDocument({ url })
    let active = true
    void task.promise.then((loadedPdf) => {
      if (active) setPdf(loadedPdf)
    }).catch(() => {
      if (active) setLoadError(true)
    })
    return () => {
      active = false
      void task.destroy().catch(() => undefined)
    }
  }, [url])

  useEffect(() => {
    const host = view.current
    if (!host) return
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width))
    observer.observe(host)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    const pageSurface = surface.current
    const textLayerElement = textContainer.current
    const drawing = canvas.current
    if (!pdf || !pageSurface || !textLayerElement || !drawing || width <= 16) return

    let disposed = false
    let renderTask: RenderTask | undefined
    let textLayer: TextLayer | undefined
    textLayerElement.replaceChildren()
    async function renderPage(pdfDocument: PDFDocumentProxy, host: HTMLElement, textHost: HTMLDivElement, target: HTMLCanvasElement) {
      const page = await pdfDocument.getPage(currentPage)
      if (disposed) return

      const originalWidth = page.getViewport({ scale: 1 }).width
      const viewport = page.getViewport({ scale: Math.min(width - 16, 960) / originalWidth })
      const pixelRatio = Math.min(window.devicePixelRatio || 1, 2)
      host.style.width = `${viewport.width}px`
      host.style.height = `${viewport.height}px`
      host.style.setProperty('--total-scale-factor', String(viewport.scale * page.userUnit))
      target.width = Math.ceil(viewport.width * pixelRatio)
      target.height = Math.ceil(viewport.height * pixelRatio)
      renderTask = page.render({ canvas: target, viewport, transform: [pixelRatio, 0, 0, pixelRatio, 0, 0] })
      await renderTask.promise
      if (disposed) return

      let boxes = highlightCurrentPage ? citation?.boxes ?? [] : []
      if (highlightCurrentPage && citation?.excerpt) {
        try {
          const content = await page.getTextContent()
          if (disposed) return
          textLayer = new TextLayer({ textContentSource: content, container: textHost, viewport })
          await textLayer.render()
          if (disposed) return
          const matched = textBoxes(textLayer, citation.excerpt, host.getBoundingClientRect())
          if (matched.length) boxes = matched
        } catch {
          // A scanned or malformed text layer can still use available OCR boxes.
          if (disposed) return
        }
      }
      setResult({ pageNumber: currentPage, boxes })
    }

    void renderPage(pdf, pageSurface, textLayerElement, drawing).catch(() => {
      if (!disposed) setPageError(true)
    })
    return () => {
      disposed = true
      textLayer?.cancel()
      renderTask?.cancel()
    }
  }, [pdf, width, currentPage, citation, highlightCurrentPage])

  useEffect(() => {
    firstHighlight.current?.scrollIntoView({ block: 'center', inline: 'nearest' })
  }, [pageResult])

  function changePage(page: number) {
    setSelectedPage(page)
    setPageError(false)
    setResult(undefined)
    view.current?.scrollTo({ top: 0 })
  }

  if (loadError || pageError) {
    const fallback = new URL(url)
    fallback.hash = `page=${currentPage}`
    return <>
      <Alert type="info" title="无法精确高亮引用片段" description={citation?.excerpt} />
      <iframe className="document-pdf" title={`PDF 第 ${currentPage} 页`} src={fallback.href} />
    </>
  }

  const cannotLocate = requestedPage === undefined || (currentPage === citedPage && !pageResult?.boxes.length)
  return <div className="pdf-citation-preview">
    {pdf && <Space className="pdf-citation-toolbar">
      <Button size="small" onClick={() => changePage(currentPage - 1)} disabled={currentPage <= 1}>上一页</Button>
      <span>第 {currentPage} / {pdf.numPages} 页</span>
      <Button size="small" onClick={() => changePage(currentPage + 1)} disabled={currentPage >= pdf.numPages}>下一页</Button>
    </Space>}
    {pageResult && cannotLocate && <Alert type="info" title="无法精确高亮引用片段" description={citation?.excerpt} />}
    {!pageResult && <div role="status"><Spin size="small" /> 正在加载 PDF 第 {currentPage} 页</div>}
    <div className="pdf-citation-scroll" ref={view}>
      <div className="pdf-citation-page" ref={surface} aria-label={`PDF 第 ${currentPage} 页`}>
        <canvas ref={canvas} />
        <div className="textLayer" ref={textContainer} />
        {pageResult?.boxes.map((box, index) => <span key={index} aria-hidden="true"
          ref={index === 0 ? firstHighlight : undefined} className="pdf-citation-highlight"
          style={{ left: `${box.x * 100}%`, top: `${box.y * 100}%`, width: `${box.width * 100}%`, height: `${box.height * 100}%` }} />)}
      </div>
    </div>
  </div>
}
