type ProblemField = {
  location: 'body' | 'path' | 'query' | 'header'
  field: string
  message: string
}

type Problem = {
  title?: string
  code?: string
  detail?: string
  errors?: ProblemField[]
}

type RequestOptions = {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: object
  signal?: AbortSignal
  accessToken?: string
  expectedUserId?: string
  idempotencyKey?: string
  ifMatch?: string
  onResponseHeaders?: (headers: Headers) => void
  onUploadProgress?: (percent: number) => void
  responseType?: 'blob'
}

export type ApiRequest = <T>(path: string, options?: RequestOptions) => Promise<T>

export class ApiError extends Error {
  readonly status: number
  readonly code?: string
  readonly fieldErrors: ProblemField[]

  constructor(status: number, problem: Problem = {}) {
    super(problem.detail || problem.title || '请求失败')
    this.name = 'ApiError'
    this.status = status
    this.code = problem.code
    this.fieldErrors = problem.errors ?? []
  }
}

const errorMessages: Record<string, string> = {
  AUTH_REQUIRED: '会话已失效，请重新登录',
  INVALID_CREDENTIALS: '用户名或密码错误',
  UNTRUSTED_ORIGIN: '请求来源未获授权，请从知屿页面重试',
  USERNAME_TAKEN: '该用户名已被使用',
  NAME_CONFLICT: '当前范围内已存在同名项目',
  CONTAINER_NOT_EMPTY: '该目录仍有内容，请清空后再删除',
  RESOURCE_NOT_FOUND: '该资源不存在或已无法访问',
  RELATED_RESOURCE_NOT_FOUND: '关联资源不存在或已无法访问',
  VALIDATION_FAILED: '请检查输入内容',
  RATE_LIMITED: '操作过于频繁，请稍后重试',
  SERVICE_UNAVAILABLE: '服务暂时不可用，请稍后重试',
  FILE_TOO_LARGE: '文件超过上传大小限制',
  UNSUPPORTED_FILE_TYPE: '暂不支持此文件类型',
  CHAT_TURN_RUNNING: '上一轮还在生成，请稍后再发送',
}

export function describeApiError(error: unknown) {
  if (error instanceof ApiError) {
    if (error.code && errorMessages[error.code]) return errorMessages[error.code]
    if (error.status >= 500) return '服务暂时不可用，请稍后重试'
    return error.message
  }
  return '请求未完成，请检查连接后重试'
}

export function isAborted(error: unknown): boolean {
  return error instanceof Error && error.name === 'AbortError'
}

function upload(path: string, headers: Headers, body: FormData, signal: AbortSignal | undefined, progress: (percent: number) => void): Promise<Response> {
  return new Promise((resolve, reject) => {
    signal?.throwIfAborted()
    const xhr = new XMLHttpRequest()
    const abort = () => xhr.abort()
    xhr.open('POST', path)
    headers.forEach((value, name) => xhr.setRequestHeader(name, value))
    xhr.upload.onprogress = ({ lengthComputable, loaded, total }) => {
      if (lengthComputable && total > 0) progress(Math.round(100 * loaded / total))
    }
    xhr.onload = () => resolve(new Response(xhr.responseText, {
      status: xhr.status,
      headers: { 'Content-Type': xhr.getResponseHeader('Content-Type') ?? '' },
    }))
    xhr.onerror = () => reject(new Error('上传请求失败'))
    xhr.onabort = () => reject(signal?.reason ?? new DOMException('上传已取消', 'AbortError'))
    xhr.onloadend = () => signal?.removeEventListener('abort', abort)
    signal?.addEventListener('abort', abort, { once: true })
    xhr.send(body)
  })
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, signal, accessToken, expectedUserId, idempotencyKey,
    ifMatch, onResponseHeaders, onUploadProgress, responseType } = options
  const headers = new Headers({ Accept: 'application/json, application/problem+json' })
  const form = body instanceof FormData ? body : undefined
  if (body !== undefined && !form) headers.set('Content-Type', 'application/json')
  if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`)
  if (expectedUserId) headers.set('X-Expected-User-Id', expectedUserId)
  if (idempotencyKey) headers.set('Idempotency-Key', idempotencyKey)
  if (ifMatch) headers.set('If-Match', ifMatch)

  const url = `/api/v1${path}`
  const response = form && onUploadProgress
    ? await upload(url, headers, form, signal, onUploadProgress)
    : await fetch(url, {
      method,
      headers,
      body: form ?? (body === undefined ? undefined : JSON.stringify(body)),
      signal,
      credentials: 'omit',
      cache: 'no-store',
    })

  if (!response.ok) {
    const problem = response.headers.get('Content-Type')?.includes('application/problem+json')
      ? await response.json().catch(() => ({}))
      : {}
    throw new ApiError(response.status, problem ?? {})
  }

  onResponseHeaders?.(response.headers)
  if (responseType === 'blob') return await response.blob() as T
  return response.status === 204 ? undefined as T : await response.json()
}

export type AccountRequests = ReturnType<typeof createAccountRequests>

export function createAccountRequests({ userId, accessToken, isCurrent, onInvalidated }: {
  userId: string
  accessToken: string
  isCurrent?: () => boolean
  onInvalidated: () => void
}) {
  const account = new AbortController()

  function invalidate() {
    account.abort()
    onInvalidated()
  }

  function checkScope(signal: AbortSignal) {
    signal.throwIfAborted()
    if (isCurrent?.() === false) {
      invalidate()
      signal.throwIfAborted()
    }
  }

  async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
    const signal = options.signal ? AbortSignal.any([account.signal, options.signal]) : account.signal
    checkScope(signal)
    try {
      const result = await apiRequest<T>(path, { ...options, signal, accessToken, expectedUserId: userId })
      checkScope(signal)
      return result
    } catch (error) {
      checkScope(signal)
      if (error instanceof ApiError && error.status === 401) invalidate()
      throw error
    }
  }

  return { request, close: () => account.abort() }
}

export function applyFieldErrors<T extends string>(error: unknown, fields: readonly T[]) {
  if (!(error instanceof ApiError)) return []
  return error.fieldErrors.flatMap(({ location, field, message }) => {
    const name = fields.find((candidate) => candidate === field)
    return location === 'body' && name ? [{ name, errors: [message] }] : []
  })
}
