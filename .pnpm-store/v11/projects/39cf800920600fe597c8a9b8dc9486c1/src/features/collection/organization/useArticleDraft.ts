import { useEffect, useRef, useState } from 'react'
import { ApiError, describeApiError } from '../../../services/apiClient'
import type { ArticleEdits, ArticleSnapshot, CollectionApi } from '../collectionApi'
import { readSession, saveSession, useRequestLifetime } from '../collectionHooks'

type Draft = ArticleEdits & { etag: string }
export const sameEdits = (a: ArticleEdits, b: ArticleEdits) => a.title === b.title && a.markdown === b.markdown

export function useArticleDraft(api: CollectionApi, userId: string, articleId: string) {
  const key = 'zhiyu.article.draft.' + userId + '.' + articleId
  const [snapshot, setSnapshot] = useState<ArticleSnapshot>()
  const [draft, setDraft] = useState<Draft>(() => readSession(key, { title: '', markdown: '', etag: '' }))
  const [loadError, setLoadError] = useState('')
  const [saveError, setSaveError] = useState('')
  const [saving, setSaving] = useState(false)
  const [conflict, setConflict] = useState(false)
  const [reading, setReading] = useState(false)
  const [revision, setRevision] = useState(0)
  const currentDraft = useRef(draft)
  const writing = useRef(false)
  const lifetime = useRequestLifetime()

  function store(value: Draft, synced: boolean) {
    currentDraft.current = value
    setDraft(value)
    saveSession(key, synced ? null : value)
  }

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    setReading(true)
    setLoadError('')
    void api.article(articleId, signal).then((next) => {
      if (signal.aborted) return
      setSnapshot(next)
      const savedDraft = currentDraft.current
      if (!savedDraft.etag || sameEdits(savedDraft, next.article)) {
        const clean = { title: next.article.title, markdown: next.article.markdown, etag: next.etag }
        currentDraft.current = clean
        setDraft(clean)
        saveSession(key, null)
        setConflict(false)
        setSaveError('')
      } else {
        setConflict(savedDraft.etag !== next.etag)
      }
    }).catch((failure: unknown) => {
      if (!signal.aborted) setLoadError(failure instanceof Error && !(failure instanceof ApiError) ? failure.message : describeApiError(failure))
    }).finally(() => {
      if (!signal.aborted) setReading(false)
    })
    return () => controller.abort()
  }, [api, articleId, key, revision])

  const dirty = !!snapshot && !sameEdits(draft, snapshot.article)
  const valid = draft.title.trim().length > 0 && [...draft.markdown].length <= 500000

  async function save() {
    if (!snapshot || !dirty || !valid || conflict || writing.current || reading) return
    const signal = lifetime.current?.signal
    writing.current = true
    setSaving(true)
    setSaveError('')
    const submitted = currentDraft.current
    try {
      const next = await api.saveArticle(articleId, { title: submitted.title.trim(), markdown: submitted.markdown }, submitted.etag, signal)
      if (signal?.aborted) return
      setSnapshot(next)
      const current = currentDraft.current
      const value = sameEdits(current, submitted)
        ? { title: next.article.title, markdown: next.article.markdown, etag: next.etag }
        : { ...current, etag: next.etag }
      store(value, sameEdits(value, next.article))
    } catch (failure) {
      if (signal?.aborted) return
      if (failure instanceof ApiError && failure.status === 412) {
        setConflict(true)
        setRevision((value) => value + 1)
      } else {
        setSaveError(failure instanceof Error && !(failure instanceof ApiError) ? failure.message : describeApiError(failure))
      }
    } finally {
      writing.current = false
      if (!signal?.aborted) setSaving(false)
    }
  }

  useEffect(() => {
    if (!dirty || !valid || conflict || saving || saveError || reading) return
    const timer = window.setTimeout(() => void save(), 1100)
    return () => window.clearTimeout(timer)
  })

  function resolve(useDraft: boolean) {
    if (!snapshot || reading || loadError) return
    const edited = useDraft ? currentDraft.current : snapshot.article
    const next = { title: edited.title, markdown: edited.markdown, etag: snapshot.etag }
    store(next, sameEdits(next, snapshot.article))
    setSaveError('')
    setConflict(false)
  }

  return { draft, snapshot, dirty, valid, conflict, loadError, saveError, saving, reading, save, resolve,
    reload: () => setRevision((value) => value + 1),
    change: (fields: Partial<ArticleEdits>) => {
      const next = { ...currentDraft.current, ...fields }
      store(next, !!snapshot && !writing.current && sameEdits(next, snapshot.article))
      setSaveError('')
    },
  }
}
