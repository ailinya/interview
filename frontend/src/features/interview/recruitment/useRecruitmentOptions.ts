import { useCallback, useEffect, useState } from 'react'
import { describeApiError } from '../../../services/apiClient'
import type { Page } from '../../collection/collectionApi'
import { loadAll } from '../../collection/collectionHooks'
import { positionStatusLabels, type RecruitmentApi } from './recruitmentApi'

type Loader<T> = (cursor: string | null, signal: AbortSignal) => Promise<Page<T>>

function useRecruitmentOptions<T>(load: Loader<T>, enabled = true) {
  const [result, setResult] = useState<{ load: Loader<T>; items: T[]; error?: string }>()
  const [revision, setRevision] = useState(0)
  const current = enabled && result?.load === load ? result : undefined

  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    const { signal } = controller
    void loadAll((cursor) => load(cursor, signal)).then((items) => {
      if (!signal.aborted) setResult({ load, items })
    }).catch((error) => {
      if (!signal.aborted) setResult({ load, items: [], error: describeApiError(error) })
    })
    return () => controller.abort()
  }, [load, enabled, revision])

  return {
    items: current?.items ?? [],
    error: current?.error,
    loading: enabled && !current,
    reload: () => { setResult(undefined); setRevision((value) => value + 1) },
  }
}

export function usePositionOptions(api: RecruitmentApi) {
  const load = useCallback((cursor: string | null, signal: AbortSignal) => api.positions(undefined, cursor, signal), [api])
  const positions = useRecruitmentOptions(load)
  return {
    ...positions,
    options: positions.items.map(({ id, name, status }) => ({ value: id, label: `${name} · ${positionStatusLabels[status]}` })),
  }
}

export function useEligibleCandidateOptions(api: RecruitmentApi, positionId?: string) {
  const load = useCallback((cursor: string | null, signal: AbortSignal) =>
    api.candidates({ positionId, parseStatus: 'succeeded' }, cursor, signal), [api, positionId])
  const candidates = useRecruitmentOptions(load, !!positionId)
  return {
    ...candidates,
    options: candidates.items.map(({ id, name, email }) => ({ value: id, label: `${name} · ${email}` })),
  }
}
