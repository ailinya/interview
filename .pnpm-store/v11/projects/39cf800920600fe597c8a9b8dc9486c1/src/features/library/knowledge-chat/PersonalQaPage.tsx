import { Alert, Button, Checkbox, Empty, Input, Modal, Spin } from 'antd'
import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import { Icon } from '../../../components/Icon'
import { describeApiError, isAborted, type ApiRequest } from '../../../services/apiClient'
import { DocumentDialog, safeHttpUrl } from '../knowledge-base/DocumentDialog'
import type { DocumentApi } from '../knowledge-base/documentApi'
import { createKnowledgeApi, type KnowledgeApi } from '../knowledge-base/knowledgeApi'
import { isActiveJob } from '../knowledge-base/useDocumentTasks'
import { ChatScopePicker, scopeLabel, type ScopeChoice } from './ChatScopePicker'
import { createChatApi, type ChatSession, type Citation } from './chatApi'
import { splitCitationContent } from './citationContent'
import { useChatThread } from './useChatThread'

type ChatApi = ReturnType<typeof createChatApi>
const displayDate = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'short' })

function timeLabel(ms: number) {
  const seconds = Math.floor(ms / 1000)
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}

function referenceLabel(citation: Citation) {
  if (citation.sourceType === 'web') return '网页'
  if (citation.sourceType === 'video') return `${timeLabel(citation.startMs)}–${timeLabel(citation.endMs)}`
  if (citation.pageNumber) return `第 ${citation.pageNumber} 页`
  return citation.headingPath.join(' / ')
}

function ChatThread({ api, knowledge, documents, sessionId, initialScope, onCreated }: {
  api: ChatApi
  knowledge: KnowledgeApi
  documents: DocumentApi
  sessionId: string | null
  initialScope?: ScopeChoice
  onCreated: (session: ChatSession) => void
}) {
  const thread = useChatThread({ api, sessionId, onCreated })
  const { turns } = thread
  const [editingScope, setEditingScope] = useState(false)
  const [choice, setChoice] = useState<ScopeChoice>()
  const [defaultScope, setDefaultScope] = useState<ScopeChoice>()
  const [text, setText] = useState('')
  const [allowWeb, setAllowWeb] = useState(false)
  const [reference, setReference] = useState<Citation>()
  const [referenceNumber, setReferenceNumber] = useState<number>()
  const [opening, setOpening] = useState(false)
  const conversation = useRef<HTMLDivElement>(null)
  const last = turns.at(-1)
  const recentScope = last && { scope: last.scope, name: scopeLabel(last.scope) }
  const selectedScope: ScopeChoice | undefined = choice ?? initialScope ?? recentScope ?? defaultScope
  const hasExplicitScope = !!(choice ?? initialScope ?? recentScope)

  function showReference(citation: Citation, number = citation.number ?? undefined) {
    setOpening(false)
    setReference(citation)
    setReferenceNumber(number)
  }

  useEffect(() => {
    if (hasExplicitScope) return
    const controller = new AbortController()
    void knowledge.libraries(controller.signal).then((libraries) => {
      const first = libraries[0]
      if (first && !controller.signal.aborted) setDefaultScope({
        scope: { type: 'knowledge_base', knowledgeBaseId: first.id }, name: first.name,
      })
    }, () => undefined)
    return () => controller.abort()
  }, [hasExplicitScope, knowledge])

  useEffect(() => {
    const node = conversation.current
    if (node && turns.length) node.scrollTop = node.scrollHeight
  }, [turns.length, last?.status])

  async function send() {
    if (!selectedScope || thread.loading || thread.loadError) return
    if (await thread.send(text, selectedScope.scope, allowWeb)) {
      setText('')
      setAllowWeb(false)
    }
  }

  return (
    <main className="chat-main">
      <div className="conversation" ref={conversation} aria-label="问答消息">
        {thread.loading && <div role="status"><Spin size="small" /> 加载问答历史</div>}
        {thread.loadError && <Alert title={thread.loadError} type="error" showIcon
          action={<Button size="small" onClick={thread.reload}>重新加载历史</Button>} />}
        {!turns.length && !thread.loading && !thread.loadError && <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE} description="选择资料范围并输入问题" />}
        {turns.map((turn, index) => (
          <div className="live-chat-turn" key={turn.id}>
            <div className="user-bubble"><span>{turn.question}</span></div>
            <div className="live-turn-scope">{scopeLabel(turn.scope)} · {turn.allowWeb ? '已允许联网' : '仅限当前资料范围'}</div>
            {isActiveJob(turn.status) && <div role="status" className="turn-status"><Spin size="small" />
              {turn.status === 'pending' ? '等待生成' : '正在生成回答'}
            </div>}
            {turn.status === 'failed' && <Alert type="error" showIcon title="回答生成失败"
              description={turn.failure?.message}
              action={index === turns.length - 1 && turn.failure?.retryable
                ? <Button size="small" loading={thread.submitting} onClick={() => void thread.retry(turn.id)}>重试本轮</Button>
                : undefined} />}
            {turn.status === 'cancelled' && <Alert type="info" title="该轮已取消" />}
            {turn.answer && <div className="ai-answer">
              <div className="ai-mark"><Icon name="spark" size={18} /></div>
              <div className="live-answer-content">
                {turn.answer.evidenceStatus === 'insufficient' &&
                  <Alert type="warning" showIcon title="当前范围内资料证据不足" />}
                <p>{splitCitationContent(turn.answer.content, turn.answer.citations).map((part, index) => (
                  typeof part === 'string' ? <Fragment key={index}>{part}</Fragment> : <button
                    key={index} type="button" className="inline-citation" onClick={() => showReference(part)}
                    aria-label={`引用 ${part.number} · ${part.title}`}>
                    [{part.number}]
                  </button>
                ))}</p>
                {turn.answer.citations.length > 0 && <section className="answer-sources" aria-label="引用来源">
                  <div className="answer-sources-title">引用来源</div>
                  <div className="citations">
                    {turn.answer.citations.map((citation, index) => (
                      <Button key={citation.id} onClick={() => showReference(citation, citation.number ?? index + 1)}>
                        <span>[{citation.number ?? index + 1}]</span>{citation.title}{referenceLabel(citation) && ` · ${referenceLabel(citation)}`}
                      </Button>
                    ))}
                  </div>
                </section>}
              </div>
            </div>}
          </div>
        ))}
        {thread.pollError && <Alert type="error" showIcon title="读取生成状态失败" description={thread.pollError}
          action={<Button size="small" onClick={thread.reload}>重新查询</Button>} />}
      </div>
      <form className="composer" onSubmit={(event) => {
        event.preventDefault()
        void send()
      }}>
        <div className="composer-scope">
          <span>本轮范围</span>
          <Button onClick={() => setEditingScope(true)}
            title={selectedScope?.name}>{selectedScope?.name ?? '选择范围'} <Icon name="down" size={12} /></Button>
          <Checkbox checked={allowWeb} disabled={thread.submitting} onChange={(event) => setAllowWeb(event.target.checked)}>
            允许本轮联网搜索
          </Checkbox>
        </div>
        {selectedScope?.unindexed && <Alert type="info" showIcon title="所选文档尚未发布索引" />}
        {thread.actionError && <Alert type="error" showIcon title={thread.actionError} />}
        <div className="composer-row">
          <Input.TextArea variant="borderless" aria-label="输入问题" value={text} disabled={thread.submitting}
            onChange={(event) => setText(event.target.value)} maxLength={12000}
            placeholder="输入问题" rows={2} />
          <Button type="primary" htmlType="submit" aria-label="发送问题" className="send"
            icon={<Icon name="arrow" size={18} />} loading={thread.submitting}
            disabled={!text.trim() || !selectedScope || thread.running || thread.loading || !!thread.loadError} />
        </div>
      </form>
      {editingScope && <ChatScopePicker api={knowledge} current={selectedScope} onChoose={(scope) => {
        setChoice(scope)
        setEditingScope(false)
      }} onClose={() => setEditingScope(false)} />}
      {reference && !opening && <Modal title={referenceNumber ? `[${referenceNumber}] ${reference.title}` : reference.title}
        open onCancel={() => setReference(undefined)} footer={[
        reference.sourceType === 'web'
          ? <Button key="source" type="primary" target="_blank" rel="noreferrer"
            href={safeHttpUrl(reference.url)?.href} disabled={!safeHttpUrl(reference.url)}>打开原网页</Button>
          : <Button key="source" type="primary" onClick={() => setOpening(true)}>
            {reference.sourceType === 'video' ? '定位原视频' : '查看原文'}
          </Button>,
        <Button key="close" onClick={() => setReference(undefined)}>关闭</Button>,
      ]}>
        {referenceLabel(reference) && <p>{referenceLabel(reference)}</p>}
        <blockquote className="citation-excerpt">{reference.excerpt}</blockquote>
      </Modal>}
      {reference && opening && reference.sourceType !== 'web' && <DocumentDialog
        api={documents} title={reference.title} initialMode="preview"
        target={{
          id: reference.documentId,
          citation: { documentVersionId: reference.documentVersionId, chunkId: reference.chunkId },
          ...(reference.sourceType === 'video' ? { startMs: reference.startMs }
            : { pageNumber: reference.pageNumber ?? undefined, headingPath: reference.headingPath }),
        }}
        onClose={() => setOpening(false)} />}
    </main>
  )
}

export default function PersonalQaPage({ request, documents, sessionId, initialScope, onSelect }: {
  request: ApiRequest
  documents: DocumentApi
  sessionId: string | null
  initialScope?: ScopeChoice
  onSelect: (id: string | null) => void
}) {
  const api = useMemo(() => createChatApi(request), [request])
  const knowledge = useMemo(() => createKnowledgeApi(request), [request])
  const [sessions, setSessions] = useState<ChatSession[]>([])
  const [cursor, setCursor] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [version, setVersion] = useState(0)
  const [deleting, setDeleting] = useState(false)
  const [deletionError, setDeletionError] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [draftNumber, setDraftNumber] = useState(0)
  const [currentSession, setCurrentSession] = useState<ChatSession>()
  const moreBusy = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    void api.sessions(null, controller.signal).then((page) => {
      if (controller.signal.aborted) return
      setSessions(page.items)
      setCursor(page.nextCursor)
      setError('')
    }, (failure: unknown) => {
      if (!controller.signal.aborted) setError(describeApiError(failure))
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [api, version])

  useEffect(() => {
    if (!sessionId) return
    const controller = new AbortController()
    void api.session(sessionId, controller.signal).then((session) => {
      if (!controller.signal.aborted) setCurrentSession(session)
    }, () => undefined)
    return () => controller.abort()
  }, [api, sessionId])

  async function loadMore() {
    if (!cursor || moreBusy.current) return
    moreBusy.current = true
    try {
      const page = await api.sessions(cursor)
      setSessions((current) => [...current, ...page.items.filter(({ id }) => !current.some((session) => session.id === id))])
      setCursor(page.nextCursor)
      setError('')
    } catch (failure) {
      if (!isAborted(failure)) setError(describeApiError(failure))
    } finally {
      moreBusy.current = false
    }
  }

  async function remove() {
    if (!sessionId || deleting) return
    setDeleting(true)
    setDeletionError('')
    try {
      await api.remove(sessionId)
      setSessions((current) => current.filter(({ id }) => id !== sessionId))
      onSelect(null)
      setConfirmDelete(false)
      setVersion((value) => value + 1)
    } catch (failure) {
      if (!isAborted(failure)) setDeletionError(describeApiError(failure))
    } finally {
      setDeleting(false)
    }
  }

  const active = sessions.find(({ id }) => id === sessionId) ?? (currentSession?.id === sessionId ? currentSession : undefined)
  const visibleSessions = active && !sessions.some(({ id }) => id === active.id) ? [active, ...sessions] : sessions

  return (
    <div className="generic-page qa-page personal-qa">
      <div className="page-heading">
        <h1>智能问答</h1>
        <div className="live-chat-actions">
          {sessionId && <Button danger onClick={() => {
            setDeletionError('')
            setConfirmDelete(true)
          }}>删除对话</Button>}
          <Button type="primary" icon={<Icon name="plus" size={16} />} onClick={() => {
            onSelect(null)
            setDraftNumber((value) => value + 1)
          }}>新对话</Button>
        </div>
      </div>
      <div className="qa-shell">
        <aside className="chat-list" aria-label="最近对话">
          <div className="chat-label">最近对话</div>
          {loading && <div role="status"><Spin size="small" /> 加载对话</div>}
          {error && <Alert type="error" showIcon title={error} action={
            <Button size="small" onClick={() => setVersion((value) => value + 1)}>重试</Button>
          } />}
          {!loading && !visibleSessions.length && !error && <p className="chat-option-hint">还没有历史对话</p>}
          {visibleSessions.map((session) => (
            <button type="button" key={session.id}
              className={`chat-item ${session.id === sessionId ? 'active' : ''}`}
              aria-current={session.id === sessionId || undefined} onClick={() => onSelect(session.id)}>
              <Icon name="message" size={15} />
              <span>
                <strong title={session.title}>{session.title}</strong>
                <small>{displayDate.format(new Date(session.updatedAt))}</small>
              </span>
            </button>
          ))}
          {cursor && <Button type="link" onClick={() => void loadMore()}>加载更多对话</Button>}
        </aside>
        <ChatThread key={sessionId ?? draftNumber} api={api} knowledge={knowledge} documents={documents}
          sessionId={sessionId} initialScope={initialScope} onCreated={(session) => {
            setSessions((current) => [session, ...current.filter(({ id }) => id !== session.id)])
            onSelect(session.id)
          }} />
      </div>
      {confirmDelete && <Modal open title="删除对话" okText="确认删除" cancelText="取消"
        mask={{ closable: !deleting }} keyboard={!deleting} closable={!deleting}
        onCancel={() => { if (!deleting) setConfirmDelete(false) }}
        onOk={() => void remove()} okButtonProps={{ danger: true, loading: deleting }}>
        {deletionError && <Alert type="error" showIcon title={deletionError} />}
        <p>确认删除「{active?.title ?? '当前对话'}」及其全部问答记录？此操作无法撤销。</p>
      </Modal>}
    </div>
  )
}
