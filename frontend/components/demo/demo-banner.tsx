'use client'

import { useQuery } from '@tanstack/react-query'
import { useAuth } from '@/lib/auth-context'
import { apiGet } from '@/lib/api'
import { DEMO_USAGE_KEY } from '@/components/demo/demo-mode'

interface DemoUsage {
  questions_used: number
  questions_left: number
  tokens_used: number
  tokens_left: number
  max_questions: number
  max_tokens: number
}

/** Thin bar on every page in demo mode. */
export default function DemoBanner() {
  const { token } = useAuth()
  const { data } = useQuery({
    queryKey: DEMO_USAGE_KEY,
    queryFn: () => apiGet<DemoUsage>('/demo/usage'),
    enabled: !!token,
    staleTime: 0,
    retry: 1,
  })

  // If the request failed there is no data, and the banner shows without either count.
  const nf = new Intl.NumberFormat('en-US')
  const counts = data
    ? `${nf.format(data.questions_left)} of ${nf.format(data.max_questions)} questions left · ${nf.format(data.tokens_left)} of ${nf.format(data.max_tokens)} tokens left`
    : null

  return (
    <div className="bg-amber-50 border-b border-amber-200 text-amber-900 text-xs px-3 sm:px-4 py-1.5 text-center">
      Demo account with sample data. It resets when you close this tab.
      {counts && <span className="block sm:inline sm:ml-2 font-semibold">{counts}</span>}
    </div>
  )
}
