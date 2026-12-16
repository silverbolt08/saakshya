/** The one HTTP client of the workspace. Responses are returned exactly as the server sent
 * them: amounts stay decimal strings and nothing is parsed into numbers here. */

const TOKEN_KEY = 'saakshya.token'
export const API_PREFIX = '/api'
export const LOGIN_PATH = '/auth/login'

export class ApiError extends Error {
  readonly status: number
  readonly detail: string

  constructor(status: number, detail: string) {
    super(detail)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

let unauthorizedHandler: () => void = () => {}

/** Registers what happens after any 401 (the AuthProvider signs the user out). */
export function setOnUnauthorized(handler: () => void): void {
  unauthorizedHandler = handler
}

export function onUnauthorized(): void {
  unauthorizedHandler()
}

export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY)
}

export function setToken(token: string | null): void {
  if (token) sessionStorage.setItem(TOKEN_KEY, token)
  else sessionStorage.removeItem(TOKEN_KEY)
}

function detailOf(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    // FastAPI validation errors: [{loc, msg, ...}]
    return detail.map((d) => (d as { msg?: string }).msg ?? JSON.stringify(d)).join('; ')
  }
  return `Request failed (${status})`
}

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers)
  const token = getToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (typeof init.body === 'string' && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  const res = await fetch(`${API_PREFIX}${path}`, { ...init, headers })
  if (res.ok) return res
  let body: unknown
  try {
    body = await res.json()
  } catch {
    body = null
  }
  // A failed sign-in is an answer for the login form, not an expired session.
  if (res.status === 401 && path !== LOGIN_PATH) {
    setToken(null)
    onUnauthorized()
  }
  throw new ApiError(res.status, detailOf(body, res.status))
}

/** JSON request; `undefined` for an empty (204) response. */
export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await request(path, init)
  const text = await res.text()
  return (text ? JSON.parse(text) : undefined) as T
}

/** Binary request (PDF originals, output files) with the same auth and error handling. */
export async function apiFetchBlob(path: string, init?: RequestInit): Promise<Blob> {
  const res = await request(path, init)
  return res.blob()
}
