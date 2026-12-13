'use client'

import { useEffect, useState } from 'react'
import { useRouter } from 'next/navigation'
import { useAuth } from '@/lib/auth-context'
import { apiPost } from '@/lib/api'
import type { LoginResponse } from '@/lib/types'
import { Button } from '@/components/ui/button'
import { TOKEN_KEY, appStorage, demoTokenValid } from '@/components/demo/demo-mode'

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
    try {
      const data = await apiPost<LoginResponse>('/demo/start', {})
      login(data.access_token, 'Demo account')
      router.push('/dashboard')
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't start the demo. Please try again.")
      setLoading(false)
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
        <p className="text-sm text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2">
          {error}
        </p>
      )}

      <Button
        onClick={start}
        disabled={loading}
        className="w-full bg-indigo-500 hover:bg-indigo-600 text-white"
      >
        {loading ? 'Setting up your demo…' : 'Try the demo'}
      </Button>
      <p className="text-xs text-indigo-400">Your demo ends when you close the tab.</p>
    </div>
  )
}
