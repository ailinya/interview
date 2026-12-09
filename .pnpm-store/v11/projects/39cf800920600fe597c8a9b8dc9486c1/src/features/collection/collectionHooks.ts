import { useEffect, useRef, useState } from 'react'
import { describeApiError } from '../../services/apiClient'
import { isActiveJob } from '../library/knowledge-base/useDocumentTasks'
import type { JobStatus } from '../library/knowledge-base/documentApi'
import type { Page } from './collectionApi'

export function readSession<T>(key: string, fallback: T): T {
  try {
    return JSON.parse(sessionStorage.getItem(key) ?? 'null') ?? fallback
  } catch {
    return fallback
  }
}

export function saveSession<T>(key: string, value: T | null) {
  try {
    if (value === null) sessionStorage.removeItem(key)
    else sessionStorage.setItem(key, JSON.stringify(value))
  } catch { /* Session storage can be unavailable. */ }
}

export function useRequestLifetime() {
  const lifetime = useRef<AbortController | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    return () => controller.abort()
  }, [])
  return lifetime
}

export function usePagedList<T extends { id: string }>(
  load: (cursor: string | null, signal: AbortSignal) => Promise<Page<T>>,
) {
  const [state, setState] = useState<{ items: T[]; cursor: string | null }>({ items: [], cursor: null })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const pending = useRef<AbortController | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    pending.current = controller
    setState({ items: [], cursor: null })
    setLoading(true)
    setError('')
    void load(null, controller.signal).then(({ items, nextCursor }) => {
      if (!controller.signal.aborted) setState({ items, cursor: nextCursor })
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setError(describeApiError(failure))
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [load, revision])

  async function more() {
    const signal = pending.current?.signal
    if (loading || state.cursor === null || !signal || signal.aborted) return
    setLoading(true)
    setError('')
    try {
      const { items, nextCursor } = await load(state.cursor, signal)
      if (!signal.aborted) setState((old) => ({
        items: [...old.items, ...items.filter(({ id }) => !old.items.some((item) => item.id === id))],
        cursor: nextCursor === state.cursor ? null : nextCursor,
      }))
    } catch (failure) {
      if (!signal.aborted) setError(describeApiError(failure))
    } finally {
      if (!signal.aborted) setLoading(false)
    }
  }

  return { ...state, loading, error, more, reload: () => setRevision((current) => current + 1),
    update: (update: (items: T[]) => T[]) => setState((current) => ({ ...current, items: update(current.items) })),
  }
}

export async function loadAll<T>(
  load: (cursor: string | null) => Promise<Page<T>>,
): Promise<T[]> {
  const items: T[] = []
  const cursors = new Set<string>()
  let cursor: string | null = null
  do {
    const page = await load(cursor)
    items.push(...page.items)
    cursor = page.nextCursor
    if (cursor !== null) {
      if (cursors.has(cursor)) throw new Error('分页游标重复')
      cursors.add(cursor)
    }
  } while (cursor !== null)
  return items
}

export function useJob<T extends { id: string; status: JobStatus }>(
  id: string | null, load: (id: string, signal: AbortSignal) => Promise<T>,
) {
  const [value, setValue] = useState<T | null>(null)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)

  function refresh(next?: T) {
    setError('')
    if (next) setValue(next)
    setRevision((current) => current + 1)
  }

  useEffect(() => {
    if (!id) return
    const controller = new AbortController()
    let timer: number | undefined
    async function poll(taskId: string) {
      try {
        const next = await load(taskId, controller.signal)
        if (controller.signal.aborted) return
        setValue(next)
        setError('')
        if (isActiveJob(next.status)) timer = window.setTimeout(() => void poll(taskId), 1700)
      } catch (failure) {
        if (!controller.signal.aborted) setError(describeApiError(failure))
      }
    }
    void poll(id)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [id, load, revision])

  return { value: id && value?.id === id ? value : null, error, refresh }
}

export function safeLink(url: string) {
  try {
    const parsed = new URL(url)
    if ((parsed.protocol === 'http:' || parsed.protocol === 'https:') && !parsed.username && !parsed.password) {
      return parsed.href
    }
  } catch { /* Display link text for invalid source URLs. */ }
  return undefined
}
