import { Alert, Button, Input, Modal, Select, Space } from 'antd'
import { useRef, useState, type KeyboardEvent } from 'react'
import { Icon } from '../../../components/Icon'
import { ListFeedback } from '../CollectionFeedback'
import { safeLink } from '../collectionHooks'
import type { ArticleSummary, CollectionApi } from '../collectionApi'
import { ArticleSources, MarkdownPreview } from './MarkdownPreview'
import { countMarkdownWords, editMarkdown, formatMarkdown, type MarkdownCommand } from './markdownEditing'
import { useArticleDraft } from './useArticleDraft'

const headingOptions: { value: MarkdownCommand; label: string }[] = [
  { value: 'paragraph', label: '正文' },
  { value: 'h1', label: '一级标题' }, { value: 'h2', label: '二级标题' },
  { value: 'h3', label: '三级标题' }, { value: 'h4', label: '四级标题' },
  { value: 'h5', label: '五级标题' }, { value: 'h6', label: '六级标题' },
]
const actions: { command: MarkdownCommand; label: string; shortcut?: string }[] = [
  { command: 'bold', label: '粗体', shortcut: 'Ctrl+B' },
  { command: 'italic', label: '斜体', shortcut: 'Ctrl+I' },
  { command: 'strike', label: '删除线' }, { command: 'quote', label: '引用' },
  { command: 'ordered', label: '有序列表' }, { command: 'unordered', label: '无序列表' },
]

export function ArticleEditor({ api, userId, id, onBack, onImport }: {
  api: CollectionApi; userId: string; id: string; onBack: () => void; onImport: (article: ArticleSummary) => void
}) {
  const editor = useArticleDraft(api, userId, id)
  const [preview, setPreview] = useState(false)
  const [comparison, setComparison] = useState(false)
  const [link, setLink] = useState<{ url: string; error: string; start: number; end: number } | null>(null)
  const [history, setHistory] = useState<{ undo: string[]; redo: string[] }>({ undo: [], redo: [] })
  const lastTyped = useRef(0)
  const control = useRef<HTMLTextAreaElement>(null)
  const article = editor.snapshot?.article
  const content = editor.draft.markdown

  function record(markdown: string, typing = false) {
    if (markdown === content) return
    const now = Date.now()
    if (!typing || now - lastTyped.current > 650) {
      setHistory((old) => ({ undo: [...old.undo.slice(-29), content], redo: [] }))
    }
    lastTyped.current = typing ? now : 0
    editor.change({ markdown })
  }

  function navigateHistory(direction: 'undo' | 'redo') {
    const value = history[direction].at(-1)
    if (value === undefined) return
    const reverse = direction === 'undo' ? 'redo' : 'undo'
    setHistory((old) => ({ ...old, [direction]: old[direction].slice(0, -1), [reverse]: [...old[reverse], content] }))
    lastTyped.current = 0
    editor.change({ markdown: value })
    control.current?.focus()
  }

  function apply(command: MarkdownCommand, url?: string, selection?: { start: number; end: number }) {
    const textarea = control.current
    if (!textarea) return
    const { start, end } = selection ?? { start: textarea.selectionStart, end: textarea.selectionEnd }
    const next = editMarkdown(content, start, end, command, url)
    record(next.value)
    window.requestAnimationFrame(() => {
      textarea.focus()
      textarea.setSelectionRange(next.start, next.end)
    })
  }

  function keyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if ((!event.ctrlKey && !event.metaKey) || event.altKey) return
    const key = event.key.toLowerCase()
    if (key === 'z' || key === 'y') {
      event.preventDefault()
      navigateHistory(key === 'y' || event.shiftKey ? 'redo' : 'undo')
    } else if (key === 'b' || key === 'i') {
      event.preventDefault()
      apply(key === 'b' ? 'bold' : 'italic')
    } else if (key === 's') {
      event.preventDefault()
      void editor.save()
    }
  }

  const status = editor.conflict ? '版本冲突 · 草稿已保留' : editor.saving ? '保存中' :
    editor.saveError ? '保存失败 · 草稿已保留' : editor.dirty ? '有未保存的修改' : '已保存'

  return <section className="p2-editor p2-stack" aria-label="Markdown 编辑器" data-testid="article-editor">
    <div className="p2-editor-header p2-panel">
      <Button type="text" onClick={onBack} data-testid="article-back"><Icon name="left" size={16} />返回文章管理</Button>
      {article && <>
        <Input className="p2-flex-fill" aria-label="文章标题" data-testid="article-title"
          value={editor.draft.title} maxLength={120} onChange={(event) => editor.change({ title: event.target.value })} />
        <Button disabled={preview} onClick={() => record(formatMarkdown(content))}>一键排版</Button>
        <Button type={preview ? 'primary' : 'default'} aria-pressed={preview} onClick={() => setPreview(!preview)}>{preview ? '返回编辑' : '预览'}</Button>
        <Button onClick={() => onImport(article)}>{editor.dirty ? '导入已保存版本' : '导入知识库'}</Button>
        <Button type="primary" data-testid="article-save" loading={editor.saving}
          disabled={!editor.dirty || !editor.valid || editor.conflict || editor.reading}
          onClick={() => void editor.save()}>保存</Button>
      </>}
    </div>
    <ListFeedback loading={!article} error={editor.loadError} retry={editor.reload} />
    {article && <>
      {editor.conflict && <Alert type="warning" showIcon title="文章已在其他页面保存" data-testid="article-conflict"
        description="当前草稿仍可编辑。查看服务端版本后，可恢复这份草稿继续保存。"
        action={<Button size="small" onClick={() => setComparison(true)} disabled={editor.reading || !!editor.loadError}>查看并处理冲突</Button>} />}
      {editor.saveError && <Alert type="error" showIcon title={editor.saveError}
        action={<Button size="small" disabled={!editor.valid || !editor.dirty} onClick={() => void editor.save()}>重试保存</Button>} />}
      {!editor.valid && <Alert type="warning" showIcon title={!editor.draft.title.trim() ?
        '填写标题后即可保存' : 'Markdown 正文最多 500000 字'} />}
      <div className="p2-panel p2-editor-body">
        {!preview && <div className="p2-toolbar" role="group" aria-label="Markdown 编辑工具">
          <Select<MarkdownCommand> aria-label="段落级别" placeholder="段落级别" value={undefined}
            options={headingOptions} onChange={(command) => apply(command)} />
          {actions.map(({ command, label, shortcut }) => <Button key={command} title={shortcut}
            onMouseDown={(event) => event.preventDefault()} onClick={() => apply(command)}>{label}</Button>)}
          <Button onMouseDown={(event) => event.preventDefault()} onClick={() => {
            const textarea = control.current
            if (textarea) setLink({ url: '', error: '', start: textarea.selectionStart, end: textarea.selectionEnd })
          }}>插入链接</Button>
          <Button disabled={!history.undo.length} onClick={() => navigateHistory('undo')}>撤销</Button>
          <Button disabled={!history.redo.length} onClick={() => navigateHistory('redo')}>重做</Button>
        </div>}
        {preview ? <MarkdownPreview markdown={content} /> :
          <textarea ref={control} className="p2-markdown-input" spellCheck={false} data-testid="article-markdown"
            aria-label="Markdown 正文" value={content} maxLength={500000}
            onChange={(event) => record(event.target.value, true)} onKeyDown={keyDown} />}
        <ArticleSources sources={article.sources} />
        <div className="p2-editor-footer">
          <span role="status" className={editor.saveError ? 'p2-error-text' : 'p2-muted'} data-testid="article-save-status">{status}</span>
          <span className="p2-muted">字数 {countMarkdownWords(content)}</span>
        </div>
      </div>
      {comparison && <Modal open width={760} title="查看服务端版本" onCancel={() => setComparison(false)}
        footer={<Space wrap>
          <Button onClick={() => setComparison(false)}>返回草稿</Button>
          <Button onClick={() => {
            editor.resolve(false); setHistory({ undo: [], redo: [] }); setComparison(false)
          }}>使用服务端版本</Button>
          <Button type="primary" onClick={() => { editor.resolve(true); setComparison(false) }}>恢复我的草稿</Button>
        </Space>}>
        <div className="p2-scroll"><h3>{article.title}</h3><MarkdownPreview markdown={article.markdown} /></div>
      </Modal>}
      {link && <Modal open title="插入链接" okText="插入" cancelText="取消"
        onCancel={() => setLink(null)} onOk={() => {
          const url = safeLink(link.url.trim())
          if (!url) { setLink({ ...link, error: '请输入有效的 HTTP 或 HTTPS 链接' }); return }
          apply('link', url.replaceAll('<', '%3C').replaceAll('>', '%3E'), link)
          setLink(null)
        }}>
        <label htmlFor="article-link">链接地址</label>
        <Input id="article-link" value={link.url} status={link.error ? 'error' : undefined} placeholder="https://"
          onChange={(event) => setLink({ ...link, url: event.target.value, error: '' })} />
        {link.error && <div className="p2-error-text" role="alert">{link.error}</div>}
      </Modal>}
    </>}
  </section>
}
