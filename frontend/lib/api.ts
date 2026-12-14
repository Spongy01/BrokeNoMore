import { THREAD_ID_KEY } from '@/lib/chat-storage'
import { appStorage, demoErrorMessage } from '@/components/demo/demo-mode'

// The only place the backend URL is read: NEXT_PUBLIC_API_URL, defaulting to the local backend
export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'
const BASE_URL = API_URL

// The messages people see when a request fails. Raw text such as "Failed to fetch" or
// "Not Found", and status codes, never reach the screen.
export const MESSAGES = {
  network: "Can't reach the server right now. It may be waking up, so try again in a minute.",
  server: 'Something went wrong on our side. Please try again.',
  busy: 'The AI is busy right now. Try again in a few seconds.',
}

export class ApiError extends Error {
  status: number // 0 when the server could not be reached
  code?: string // the backend's stable error code, e.g. "question_limit"
  constructor(message: string, status: number, code?: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

/** True for failures worth a "Try again": no connection, a server or AI error, or a busy AI.
 *  Demo limits and bad requests are not. */
export function isRetryable(err: unknown): boolean {
  if (!(err instanceof ApiError)) return true
  return err.status === 0 || err.status >= 500 || err.code === 'rate_limited'
}

function getToken(): string | null {
  if (typeof window === 'undefined') return null
  return appStorage().getItem('brokenomore_token')
}

function clearAuthAndRedirect(): never {
  appStorage().removeItem('brokenomore_token')
  appStorage().removeItem('brokenomore_email')
  appStorage().removeItem(THREAD_ID_KEY)
  document.cookie = 'brokenomore_token=; path=/; max-age=0'
  window.location.href = '/login'
  throw new Error('Unauthorized')
}

// The backend answers errors as {"detail": "...", "code": "..."}. Its own wording is kept for
// expected errors (demo limits, bad input); anything that looks internal or raw gets a fixed message.
async function toApiError(res: Response): Promise<ApiError> {
  let detail: unknown
  let code: string | undefined
  try {
    const body = await res.json()
    detail = body.detail
    code = typeof body.code === 'string' ? body.code : undefined
  } catch {
    // not JSON: handled below
  }
  let message: string
  if (code === 'rate_limited') {
    message = MESSAGES.busy
  } else if (res.status >= 500 || ['server_error', 'model_unavailable', 'timeout'].includes(code ?? '')) {
    message = MESSAGES.server
  } else if (Array.isArray(detail)) {
    message = typeof detail[0]?.msg === 'string' ? detail[0].msg : MESSAGES.server
  } else if (typeof detail !== 'string' || ['Not Found', 'Method Not Allowed'].includes(detail)) {
    message = MESSAGES.server
  } else {
    message = detail
  }
  return new ApiError(demoErrorMessage(message, res.status), res.status, code)
}

async function request(path: string, options: RequestInit): Promise<Response> {
  const token = getToken()
  const headers = new Headers(options.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  let res: Response
  try {
    res = await fetch(`${BASE_URL}${path}`, { ...options, headers })
  } catch {
    // Offline, server down, blocked, or timed out: the browser's own text ("Failed to fetch") is not shown
    throw new ApiError(MESSAGES.network, 0, 'network')
  }
  if (res.status === 401) clearAuthAndRedirect()
  return res
}

/** The signed-in user's own source (account) names, most used first. */
export function getSources(): Promise<string[]> {
  return apiGet<string[]>('/transactions/sources')
}

export async function apiGet<T>(path: string): Promise<T> {
  const res = await request(path, {})
  if (!res.ok) throw await toApiError(res)
  return res.json()
}

// The browser's IANA time zone, e.g. "America/New_York". The agent uses it to work out the
// user's own "today"; undefined if the browser can't say, and the server then uses its date.
function browserTimeZone(): string | undefined {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || undefined
  } catch {
    return undefined
  }
}

// These requests carry the time zone: /query, /query/{thread}/resume (where add_transaction is
// confirmed and saved), and /demo/start (the sample data ends on the visitor's today)
const CHAT_PATH = /^\/(query(\/[^/]+\/resume)?|demo\/start)$/

export async function apiPost<T>(
  path: string,
  body: object,
  options?: { signal?: AbortSignal }
): Promise<T> {
  const payload = CHAT_PATH.test(path) ? { timezone: browserTimeZone(), ...body } : body
  const res = await request(path, {
    signal: options?.signal,
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (res.status === 204) return undefined as T
  if (!res.ok) throw await toApiError(res)
  return res.json()
}

export async function apiPostForm<T>(path: string, form: FormData): Promise<T> {
  const res = await request(path, { method: 'POST', body: form })
  if (!res.ok) throw await toApiError(res)
  return res.json()
}
