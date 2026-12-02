import { apiRequest } from '../../services/apiClient'

export type User = {
  id: string
  username: string
  displayName: string
  avatarUrl: string | null
}

export type Credentials = {
  username: string
  password: string
}

type LoginResponse = {
  accessToken: string
  tokenType: 'Bearer'
  user: User
}

export const authApi = {
  current: (accessToken: string, signal: AbortSignal) =>
    apiRequest<User>('/auth/me', { accessToken, signal }),
  login: (body: Credentials, previousToken?: string) =>
    apiRequest<LoginResponse>('/auth/login', { method: 'POST', body, accessToken: previousToken }),
  register: (body: Credentials & { displayName?: string }) =>
    apiRequest<User>('/auth/register', { method: 'POST', body }),
}
