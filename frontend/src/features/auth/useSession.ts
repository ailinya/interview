import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, createAccountRequests, describeApiError, isAborted, type AccountRequests } from '../../services/apiClient'
import { authApi, type Credentials, type User } from './authApi'
import { createTokenStorage, tokenStorageKey } from './tokenStorage'

type Session = { user: User; accessToken: string; requests: AccountRequests }
type RestoreReason = 'changed' | 'foreground' | 'expired'
const tokens = createTokenStorage()

export function useSession(reportError: (message: string) => void) {
  const [session, setSession] = useState<Session | null>(null)
  const [status, setStatus] = useState<'loading' | 'failed' | 'ready'>('loading')
  const [restoreError, setRestoreError] = useState('')
  const [notice, setNotice] = useState('')
  const [signingOut, setSigningOut] = useState(false)
  const current = useRef<Session | null>(null)
  const verification = useRef<{ token: string; controller: AbortController } | null>(null)
  const mutation = useRef<'login' | 'logout' | null>(null)
  const changedDuringLogin = useRef(false)

  const clearSession = useCallback(() => {
    current.current?.requests.close()
    current.current = null
    setSession(null)
  }, [])

  const cancelVerification = useCallback(() => {
    verification.current?.controller.abort()
    verification.current = null
  }, [])

  const verifySession = useCallback(async function verifySession(reason: RestoreReason) {
    const foreground = reason === 'foreground'
    if (foreground && mutation.current) return
    const token = tokens.read()
    if (verification.current?.token === token) return
    const hadSession = Boolean(current.current)
    cancelVerification()
    if (!token) {
      clearSession()
      if (reason === 'expired' || (foreground && hadSession)) setNotice('会话已失效，请重新登录')
      else if (!foreground) setNotice('')
      setStatus('ready')
      return
    }

    if (current.current?.accessToken !== token) {
      clearSession()
      setStatus('loading')
    }

    const controller = new AbortController()
    const pending = { token, controller }
    verification.current = pending
    try {
      const user = await authApi.current(token, controller.signal)
      if (controller.signal.aborted) return
      if (tokens.read() !== token) {
        void verifySession('changed')
        return
      }
      if (current.current?.accessToken !== token || current.current.user.id !== user.id) {
        current.current?.requests.close()
        const requests = createAccountRequests({
          userId: user.id,
          accessToken: token,
          isCurrent: () => tokens.read() === token,
          onInvalidated() {
            if (current.current?.requests !== requests) return
            const expired = tokens.clearIfCurrent(token)
            void verifySession(expired ? 'expired' : 'changed')
          },
        })
        const next = { user, accessToken: token, requests }
        current.current = next
        setSession(next)
      }
      setNotice('')
      setStatus('ready')
    } catch (error) {
      if (controller.signal.aborted) return
      if (tokens.read() !== token) {
        void verifySession('changed')
        return
      }
      if (error instanceof ApiError && error.status === 401) {
        const expired = tokens.clearIfCurrent(token)
        void verifySession(expired ? 'expired' : 'changed')
      } else if (!current.current) {
        setRestoreError(describeApiError(error))
        setStatus('failed')
      }
    } finally {
      if (verification.current === pending) verification.current = null
    }
  }, [cancelVerification, clearSession])

  useEffect(() => {
    function onChange(event: StorageEvent) {
      if (event.key !== tokenStorageKey && event.key !== null) return
      if (mutation.current === 'login') {
        if (event.key === tokenStorageKey) changedDuringLogin.current = true
        return
      }
      if (tokens.read() === (current.current?.accessToken ?? null) && !verification.current) return
      void verifySession('changed')
    }

    function onForeground() {
      if (document.visibilityState === 'visible') void verifySession('foreground')
    }

    void verifySession('changed')
    window.addEventListener('storage', onChange)
    window.addEventListener('focus', onForeground)
    document.addEventListener('visibilitychange', onForeground)
    window.addEventListener('pageshow', onForeground)

    return () => {
      cancelVerification()
      current.current?.requests.close()
      current.current = null
      window.removeEventListener('storage', onChange)
      window.removeEventListener('focus', onForeground)
      document.removeEventListener('visibilitychange', onForeground)
      window.removeEventListener('pageshow', onForeground)
    }
  }, [cancelVerification, verifySession])

  async function login(credentials: Credentials) {
    mutation.current = 'login'
    cancelVerification()
    const startingToken = tokens.read()
    let loggedIn = false
    try {
      const { accessToken, tokenType } = await authApi.login(credentials, startingToken ?? undefined)
      if (typeof accessToken !== 'string' || !accessToken || tokenType !== 'Bearer') {
        throw new ApiError(500)
      }
      if (!changedDuringLogin.current && tokens.read() === startingToken) {
        tokens.write(accessToken)
      }
      loggedIn = true
    } finally {
      mutation.current = null
      const needsVerification = loggedIn || changedDuringLogin.current || tokens.read() !== startingToken
      changedDuringLogin.current = false
      if (needsVerification) await verifySession('changed')
    }
  }

  async function logout() {
    const active = current.current
    if (!active || mutation.current) return
    mutation.current = 'logout'
    setSigningOut(true)
    cancelVerification()
    try {
      await active.requests.request('/auth/logout', { method: 'POST' })
      tokens.clearIfCurrent(active.accessToken)
      if (current.current === active) await verifySession('changed')
    } catch (error) {
      if (!isAborted(error) && current.current === active) reportError(describeApiError(error))
    } finally {
      mutation.current = null
      setSigningOut(false)
    }
  }

  return { session, status, notice, restoreError, signingOut, login, logout, retry: () => void verifySession('changed') }
}
