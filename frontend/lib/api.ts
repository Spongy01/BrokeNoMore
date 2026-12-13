import { THREAD_ID_KEY } from '@/lib/chat-storage'
import { appStorage, demoErrorMessage } from '@/components/demo/demo-mode'

// The only place the backend URL is read: NEXT_PUBLIC_API_URL, defaulting to the local backend
export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'
const BASE_URL = API_URL

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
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

async function parseError(res: Response): Promise<string> {
  try {
    const body = await res.json()
    if (Array.isArray(body.detail)) {
      return body.detail[0]?.msg ?? 'Validation error'
    }
    return body.detail ?? 'Request failed'
  } catch {
    return 'Request failed'
  }
}

async function request(path: string, options: RequestInit): Promise<Response> {
  const token = getToken()
  const headers = new Headers(options.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const res = await fetch(`${BASE_URL}${path}`, { ...options, headers })
  if (res.status === 401) clearAuthAndRedirect()
  return res
}

export async function apiGet<T>(path: string): Promise<T> {
  const res = await request(path, {})
  if (!res.ok) throw new ApiError(demoErrorMessage(await parseError(res), res.status), res.status)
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
  if (!res.ok) throw new ApiError(demoErrorMessage(await parseError(res), res.status), res.status)
  return res.json()
}

export async function apiPostForm<T>(path: string, form: FormData): Promise<T> {
  const res = await request(path, { method: 'POST', body: form })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}
