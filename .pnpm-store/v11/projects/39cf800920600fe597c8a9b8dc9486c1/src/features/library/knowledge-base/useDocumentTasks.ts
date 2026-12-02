import { useEffect, useRef, useState } from 'react'
import { ApiError, describeApiError, isAborted } from '../../../services/apiClient'
import type { DocumentApi, DocumentJob, DocumentLocation, JobStatus } from './documentApi'

type Transfer = {
  key: string
  file: File
  location: DocumentLocation
  status: 'uploading' | 'failed'
  progress: number
  error?: string
}

export function isActiveJob(status: JobStatus) {
  return status === 'pending' || status === 'running'
}

export type DocumentTasks = ReturnType<typeof useDocumentTasks>

export function useDocumentTasks(api: DocumentApi) {
  const [transfers, setTransfers] = useState<Transfer[]>([])
  const [jobs, setJobs] = useState<DocumentJob[]>([])
  const [names, setNames] = useState<Record<string, string>>({})
  const [loading, setLoading] = useState(true)
  const [nextCursor, setNextCursor] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [retrying, setRetrying] = useState('')
  const [revision, setRevision] = useState(0)
  const [loadVersion, setLoadVersion] = useState(0)
  const retryKeys = useRef(new Map<string, string>())
  const previousStatuses = useRef(new Map<string, JobStatus>())
  const loadedNames = useRef(new Map<string, string>())
  const loadedMore = useRef(false)
  const request = useRef<AbortController | null>(null)
  const inFlight = useRef(new Set<string>())
  const jobPending = jobs.some(({ status }) => isActiveJob(status))

  function refresh() {
    setLoadVersion((value) => value + 1)
  }

  function documentsChanged() {
    setRevision((value) => value + 1)
    refresh()
  }

  useEffect(() => {
    const controller = new AbortController()
    request.current = controller
    return () => controller.abort()
  }, [])

  function rememberName(id: string, name: string) {
    loadedNames.current.set(id, name)
    setNames((known) => ({ ...known, [id]: name }))
  }

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    const oldStatuses = previousStatuses.current
    const cachedNames = loadedNames.current
    let timer: number | undefined

    async function load() {
      try {
        const { items, nextCursor: cursor } = await api.jobs(null, signal)
        if (signal.aborted) return
        const known = new Set(items.map(({ id }) => id))
        // A pending job can fall out of the first page when new jobs are submitted.
        const older = [...oldStatuses].filter(([id, status]) => !known.has(id) && isActiveJob(status))
        const olderResults = await Promise.allSettled(older.map(([id]) => api.job(id, signal)))
        if (signal.aborted) return
        const stale = new Set<string>()
        for (const [i, result] of olderResults.entries()) {
          if (result.status === 'fulfilled') items.push(result.value)
          else if (result.reason instanceof ApiError && result.reason.status === 404) {
            stale.add(older[i][0])
            oldStatuses.delete(older[i][0])
          }
        }
        let changed = stale.size > 0
        for (const { id, status } of items) {
          const previous = oldStatuses.get(id)
          if (previous !== status) changed = true
          oldStatuses.set(id, status)
        }
        if (changed) setRevision((value) => value + 1)
        setJobs((current) => {
          const present = new Set(items.map(({ id }) => id))
          return [...items, ...current.filter(({ id }) => !present.has(id) && !stale.has(id))]
        })
        if (!loadedMore.current) setNextCursor(cursor)
        setError('')
        const unknownNames = [...new Set(items.map(({ documentId }) => documentId))]
          .filter((id) => !cachedNames.has(id))
        const details = await Promise.allSettled(unknownNames.map((id) => api.detail(id, signal)))
        if (signal.aborted) return
        const newNames: Record<string, string> = {}
        for (const [i, result] of details.entries()) {
          const id = unknownNames[i]
          if (result.status === 'fulfilled') newNames[id] = result.value.name
          else if (result.reason instanceof ApiError && result.reason.status === 404) newNames[id] = '已移除的文档'
        }
        Object.entries(newNames).forEach(([id, name]) => cachedNames.set(id, name))
        if (Object.keys(newNames).length) setNames((knownNames) => ({ ...knownNames, ...newNames }))
        if (items.some(({ status }) => isActiveJob(status)) || oldStatusesHasPending()) {
          timer = window.setTimeout(() => void load(), 2200)
        }
      } catch (failure) {
        if (!signal.aborted) {
          setError(describeApiError(failure))
          if (oldStatusesHasPending()) timer = window.setTimeout(() => void load(), 4500)
        }
      } finally {
        if (!signal.aborted) setLoading(false)
      }
    }

    function oldStatusesHasPending() {
      return [...oldStatuses.values()].some(isActiveJob)
    }

    void load()
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [api, loadVersion])

  async function runTransfer(transfer: Transfer) {
    if (inFlight.current.has(transfer.key)) return
    inFlight.current.add(transfer.key)
    function update(change: Partial<Transfer>) {
      setTransfers((current) => current.map((item) => item.key === transfer.key ? { ...item, ...change } : item))
    }
    update({ status: 'uploading', error: undefined, progress: 0 })
    try {
      const result = await api.upload(transfer.file, transfer.location, transfer.key, (progress) => update({ progress }))
      rememberName(result.documentId, transfer.file.name)
      setTransfers((current) => current.filter(({ key }) => key !== transfer.key))
      documentsChanged()
    } catch (failure) {
      if (!isAborted(failure)) update({ status: 'failed', error: describeApiError(failure) })
    } finally {
      inFlight.current.delete(transfer.key)
    }
  }

  function uploadFiles(files: File[], location: DocumentLocation) {
    const entries = files.map((file): Transfer => ({
      key: crypto.randomUUID(), file, location, status: 'uploading', progress: 0,
    }))
    setTransfers((current) => [...current, ...entries])
    for (const entry of entries) void runTransfer(entry)
  }

  async function retryJob(id: string) {
    if (inFlight.current.has(id)) return
    inFlight.current.add(id)
    const key = retryKeys.current.get(id) ?? crypto.randomUUID()
    retryKeys.current.set(id, key)
    setRetrying(id)
    setError('')
    try {
      const job = await api.retry(id, key)
      retryKeys.current.delete(id)
      setJobs((current) => current.map((item) => item.id === id ? job : item))
      documentsChanged()
    } catch (failure) {
      if (!isAborted(failure)) setError(describeApiError(failure))
    } finally {
      inFlight.current.delete(id)
      setRetrying('')
    }
  }

  async function loadMore() {
    if (!nextCursor || inFlight.current.has('more')) return
    inFlight.current.add('more')
    setError('')
    try {
      const { items, nextCursor: cursor } = await api.jobs(nextCursor, request.current?.signal)
      loadedMore.current = true
      setJobs((current) => [...current, ...items.filter(({ id }) => !current.some((job) => job.id === id))])
      setNextCursor(cursor)
      for (const job of items) {
        previousStatuses.current.set(job.id, job.status)
        if (!loadedNames.current.has(job.documentId)) {
          void api.detail(job.documentId, request.current?.signal).then(
            (doc) => rememberName(doc.id, doc.name),
            () => undefined,
          )
        }
      }
      if (items.some(({ status }) => isActiveJob(status)) && !jobPending) refresh()
    } catch (failure) {
      if (!isAborted(failure)) setError(describeApiError(failure))
    } finally {
      inFlight.current.delete('more')
    }
  }

  function forgetDocument(id: string) {
    for (const job of jobs) {
      if (job.documentId === id) previousStatuses.current.delete(job.id)
    }
    setJobs((current) => current.filter(({ documentId }) => documentId !== id))
    documentsChanged()
  }

  return {
    transfers, jobs, names, loading, error, retrying, nextCursor, revision,
    pending: transfers.filter(({ status }) => status === 'uploading').length + jobs.filter(({ status }) => isActiveJob(status)).length,
    uploadFiles, runTransfer, retryJob, loadMore, refresh, documentsChanged, forgetDocument,
    discardTransfer: (id: string) => setTransfers((current) => current.filter(({ key }) => key !== id)),
  }
}
