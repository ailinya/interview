import { useEffect, useRef, useState } from 'react'
import { describeApiError, isAborted } from '../../../services/apiClient'
import { isActiveJob } from '../knowledge-base/useDocumentTasks'
import type { ChatSession, ChatTurn, createChatApi, KnowledgeScope } from './chatApi'

type ChatApi = ReturnType<typeof createChatApi>

export function useChatThread({ api, sessionId, onCreated }: {
  api: ChatApi
  sessionId: string | null
  onCreated: (session: ChatSession, firstTurn: ChatTurn) => void
}) {
  const [turns, setTurns] = useState<ChatTurn[]>([])
  const [loading, setLoading] = useState(!!sessionId)
  const [loadError, setLoadError] = useState('')
  const [pollError, setPollError] = useState('')
  const [actionError, setActionError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [version, setVersion] = useState(0)
  const draftSession = useRef<ChatSession | null>(null)
  const sendKey = useRef<{ fingerprint: string; key: string } | null>(null)
  const retryKey = useRef<{ id: string; key: string } | null>(null)
  const sending = useRef(false)
  const lifetime = useRef<AbortController | null>(null)
  const runningId = turns.find(({ status }) => isActiveJob(status))?.id

  useEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    return () => controller.abort()
  }, [])

  useEffect(() => {
    if (!sessionId) return
    const controller = new AbortController()
    const { signal } = controller
    async function load(id: string) {
      try {
        let cursor: string | null = null
        const history: ChatTurn[] = []
        const seen = new Set<string>()
        do {
          const page = await api.turns(id, cursor, signal)
          history.push(...page.items)
          cursor = page.nextCursor
          if (cursor && seen.has(cursor)) throw new Error('问答历史分页游标重复')
          if (cursor) seen.add(cursor)
        } while (cursor)
        if (!signal.aborted) {
          setTurns(history)
          setLoadError('')
        }
      } catch (failure) {
        if (!signal.aborted) setLoadError(describeApiError(failure))
      } finally {
        if (!signal.aborted) setLoading(false)
      }
    }
    void load(sessionId)
    return () => controller.abort()
  }, [api, sessionId, version])

  useEffect(() => {
    if (!sessionId || !runningId) return
    const controller = new AbortController()
    const { signal } = controller
    let timer: number | undefined
    async function poll(id: string, turnId: string) {
      try {
        const updated = await api.turn(id, turnId, signal)
        if (signal.aborted) return
        setPollError('')
        setTurns((current) => current.map((turn) => turn.id === updated.id ? updated : turn))
        if (isActiveJob(updated.status)) timer = window.setTimeout(() => void poll(id, turnId), 1800)
      } catch (failure) {
        if (!signal.aborted) {
          setPollError(describeApiError(failure))
          timer = window.setTimeout(() => void poll(id, turnId), 4500)
        }
      }
    }
    timer = window.setTimeout(() => void poll(sessionId, runningId), 700)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [api, runningId, sessionId])

  function reload() {
    setLoading(true)
    setVersion((value) => value + 1)
  }

  async function send(question: string, scope: KnowledgeScope, allowWeb: boolean) {
    if (runningId || sending.current || !question.trim()) return false
    sending.current = true
    const signal = lifetime.current?.signal
    setSubmitting(true)
    setActionError('')
    try {
      const input = { question, scope, allowWeb }
      const fingerprint = JSON.stringify(input)
      if (sendKey.current?.fingerprint !== fingerprint) sendKey.current = { fingerprint, key: crypto.randomUUID() }
      const id = sessionId ?? (draftSession.current ??= await api.create([...question.trim()].slice(0, 80).join(''))).id
      const turn = await api.submit(id, input, sendKey.current.key)
      if (signal?.aborted) return false
      sendKey.current = null
      if (draftSession.current) onCreated(draftSession.current, turn)
      else setTurns((current) => current.some(({ id: existing }) => existing === turn.id) ? current : [...current, turn])
      return true
    } catch (failure) {
      if (!signal?.aborted && !isAborted(failure)) {
        setActionError(describeApiError(failure))
        if (sessionId) reload()
      }
      return false
    } finally {
      sending.current = false
      if (!signal?.aborted) setSubmitting(false)
    }
  }

  async function retry(turnId: string) {
    if (!sessionId || sending.current) return
    sending.current = true
    const signal = lifetime.current?.signal
    setSubmitting(true)
    setActionError('')
    try {
      if (retryKey.current?.id !== turnId) retryKey.current = { id: turnId, key: crypto.randomUUID() }
      const updated = await api.retry(sessionId, turnId, retryKey.current.key)
      if (signal?.aborted) return
      retryKey.current = null
      setTurns((current) => current.map((turn) => turn.id === updated.id ? updated : turn))
    } catch (failure) {
      if (!signal?.aborted && !isAborted(failure)) {
        setActionError(describeApiError(failure))
        reload()
      }
    } finally {
      sending.current = false
      if (!signal?.aborted) setSubmitting(false)
    }
  }

  return { turns, loading, loadError, pollError, actionError, submitting, running: !!runningId, reload, send, retry }
}
