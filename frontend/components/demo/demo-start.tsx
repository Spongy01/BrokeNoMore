'use client'

import { useEffect, useState } from 'react'
import { useRouter } from 'next/navigation'
import { useAuth } from '@/lib/auth-context'
import { ApiError, apiPost } from '@/lib/api'
import type { LoginResponse } from '@/lib/types'
import { Button } from '@/components/ui/button'
import { TOKEN_KEY, appStorage, demoTokenValid } from '@/components/demo/demo-mode'

const START_TIMEOUT_MS = 90_000

/** The "Try the demo" screen that replaces the login page in demo mode. */
export default function DemoStart() {
  const { login } = useAuth()
  const router = useRouter()
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // A refresh in the same tab keeps the demo going
  useEffect(() => {
    if (demoTokenValid(appStorage().getItem(TOKEN_KEY))) router.replace('/dashboard')
  }, [router])

  async function start() {
    setLoading(true)
    setError(null)
    // A sleeping host can take up to a minute to wake; give up after 90 seconds so the screen
    // never waits forever
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), START_TIMEOUT_MS)
    try {
      const data = await apiPost<LoginResponse>('/demo/start', {}, { signal: controller.signal })
      login(data.access_token, 'Demo account')
      router.push('/dashboard')
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message) // the backend's own text, e.g. the per-IP start limit
      } else {
        setError("Couldn't reach the demo server. It may still be waking up, so please try again.")
      }
      setLoading(false)
    } finally {
      clearTimeout(timer)
    }
  }

  return (
    <div className="text-center space-y-5">
      <div className="space-y-2">
        <h2 className="text-xl font-bold text-indigo-900">Try the demo</h2>
        <p className="text-sm text-gray-500">
          BrokeNoMore answers questions about your spending in plain English. Try it on sample
          bank transactions, no sign-up needed.
        </p>
      </div>

      {error && (
        <div
          role="alert"
          className="space-y-2 text-sm text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-3"
        >
          <p>{error}</p>
          <Button
            onClick={start}
            variant="outline"
            size="sm"
            className="border-red-200 text-red-700 hover:bg-red-100"
          >
            Retry
          </Button>
        </div>
      )}

      {!error && (
        <Button
          onClick={start}
          disabled={loading}
          className="w-full bg-indigo-500 hover:bg-indigo-600 text-white"
        >
          {loading ? 'Starting…' : 'Try the demo'}
        </Button>
      )}
      {loading && (
        <p role="status" className="text-sm text-indigo-500">
          Starting the demo, this can take up to a minute the first time
        </p>
      )}
      <p className="text-xs text-indigo-400">Your demo ends when you close the tab.</p>
    </div>
  )
}
