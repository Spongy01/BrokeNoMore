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
}

/** Thin bar on every page in demo mode. */
export default function DemoBanner() {
  const { token } = useAuth()
  const { data } = useQuery({
    queryKey: DEMO_USAGE_KEY,
    queryFn: () => apiGet<DemoUsage>('/demo/usage'),
    enabled: !!token,
    staleTime: 0,
    retry: false,
  })

  return (
    <div className="bg-amber-50 border-b border-amber-200 text-amber-900 text-xs px-4 py-1.5 text-center">
      Demo account with sample data. It resets when you close this tab.
      {data && (
        <span className="ml-2 font-semibold">
          {data.questions_left === 0
            ? 'No questions left.'
            : `${data.questions_left} ${data.questions_left === 1 ? 'question' : 'questions'} left.`}
        </span>
      )}
    </div>
  )
}
