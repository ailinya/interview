import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { ArticleSource } from '../collectionApi'
import { safeLink } from '../collectionHooks'

export function MarkdownPreview({ markdown }: { markdown: string }) {
  return <div className="p2-markdown-preview">
    <Markdown remarkPlugins={[remarkGfm]} skipHtml
      urlTransform={(url) => safeLink(url)}
      components={{
        a: ({ href, children }) => href ? <a href={href} target="_blank" rel="noreferrer">{children}</a> : <span>{children}</span>,
        img: ({ alt }) => alt ? <span>{alt}</span> : null,
      }}>{markdown}</Markdown>
  </div>
}

export function ArticleSources({ sources }: { sources: ArticleSource[] }) {
  if (!sources.length) return null
  return <section className="p2-article-sources" aria-label="素材来源">
    <h2>素材来源</h2>
    <ol>{sources.map((item) => {
      const href = safeLink(item.url)
      return <li key={item.materialId}>{href ? <a href={href} target="_blank" rel="noreferrer">{item.title}</a> : item.title}</li>
    })}</ol>
  </section>
}
