import axios, { AxiosError, type InternalAxiosRequestConfig } from 'axios'

export type WorkspaceRole = { name: string; label: string }
export type User = { id: string; email: string; full_name: string; role: string; active_role: string | null; roles: WorkspaceRole[]; permissions: string[] }
export type Session = { access_token: string; user: User }
export type Page<T> = { items: T[]; total: number; page: number; page_size: number }

// The access token lives in memory only; the refresh token is an httpOnly cookie.
let token: string | null = null
let onSignedOut: () => void = () => {}
export const setToken = (value: string | null) => { token = value }
export const onSessionLost = (handler: () => void) => { onSignedOut = handler }

const CSRF = { 'X-Requested-With': 'tradesure' }
export const api = axios.create({ baseURL: '/api/v1', timeout: 60_000 })

api.interceptors.request.use((config) => {
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

let refreshing: Promise<Session> | null = null
export function refreshSession(): Promise<Session> {
  // one refresh at a time: the server rejects a re-used refresh token
  refreshing ??= axios
    .post<Session>('/api/v1/auth/refresh', null, { headers: CSRF, withCredentials: true })
    .then((r) => { token = r.data.access_token; return r.data })
    .finally(() => { refreshing = null })
  return refreshing
}

api.interceptors.response.use(undefined, async (error: AxiosError) => {
  const config = error.config as (InternalAxiosRequestConfig & { retried?: boolean }) | undefined
  if (error.response?.status === 401 && config && !config.retried && !config.url?.startsWith('/auth/')) {
    config.retried = true
    try {
      await refreshSession()
    } catch {
      token = null
      onSignedOut()
      throw error
    }
    return api(config)
  }
  throw error
})

export const login = (email: string, password: string) =>
  api.post<Session>('/auth/login', { email, password }).then((r) => { setToken(r.data.access_token); return r.data })
export const logout = () => api.post('/auth/logout', null, { headers: CSRF }).finally(() => setToken(null))

export function errorMessage(error: unknown): string {
  const e = error as AxiosError<{ error?: { message: string; details?: unknown; correlation_id?: string } }>
  const body = e.response?.data?.error
  if (!body) return e.response ? `Request failed (${e.response.status})` : 'Cannot reach the server'
  const details = Array.isArray(body.details)
    ? ': ' + body.details.map((d: { field?: string; message?: string }) => `${d.field ?? ''} ${d.message ?? ''}`.trim()).join('; ')
    : ''
  const reference = e.response!.status >= 500 && body.correlation_id ? ` (reference ${body.correlation_id})` : ''
  return body.message + details + reference
}

export async function download(url: string, params?: object): Promise<void> {
  const response = await api.get(url, { params, responseType: 'blob' })
  const header = String(response.headers['content-disposition'] ?? '')
  const match = /filename\*=UTF-8''([^;]+)/.exec(header) ?? /filename="?([^";]+)"?/.exec(header)
  const link = document.createElement('a')
  link.href = URL.createObjectURL(response.data as Blob)
  link.download = match ? decodeURIComponent(match[1]) : 'download'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}

export const get = <T,>(url: string, params?: object) => api.get<T>(url, { params }).then((r) => r.data)
