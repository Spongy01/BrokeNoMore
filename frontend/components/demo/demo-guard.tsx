'use client'

import { ReactNode, useEffect, useState } from 'react'
import { useRouter } from 'next/navigation'
import { THREAD_ID_KEY } from '@/lib/chat-storage'
import {
  DEMO_MODE,
  TOKEN_KEY,
  appStorage,
  demoTokenValid,
  tokenExpiresAt,
} from '@/components/demo/demo-mode'

function endDemo(router: ReturnType<typeof useRouter>) {
  const store = appStorage()
  store.removeItem(TOKEN_KEY)
  store.removeItem('brokenomore_email')
  store.removeItem(THREAD_ID_KEY)
  router.replace('/login')
}

/**
 * Wraps the logged-in pages. Demo mode has no cookie, so the server can't tell whether a demo
 * is running; this checks the tab's token instead and sends an expired or missing one back to
 * the demo screen, also when the token runs out while the page is open. Without the flag it
 * renders its children untouched.
 */
export default function DemoGuard({ children }: { children: ReactNode }) {
  const router = useRouter()
  const [ready, setReady] = useState(!DEMO_MODE)

  useEffect(() => {
    if (!DEMO_MODE) return
    const token = appStorage().getItem(TOKEN_KEY)
    if (!demoTokenValid(token)) {
      endDemo(router)
      return
    }
    setReady(true)
    const exp = tokenExpiresAt(token as string)
    if (exp === null) return
    const timer = setTimeout(() => endDemo(router), Math.max(0, exp - Date.now()))
    return () => clearTimeout(timer)
  }, [router])

  return ready ? <>{children}</> : null
}
