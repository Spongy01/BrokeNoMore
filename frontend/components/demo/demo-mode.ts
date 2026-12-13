// Frontend demo mode. Everything in components/demo/ is inert unless NEXT_PUBLIC_DEMO_MODE=true;
// the flag is read at build time.
import type { QueryClient } from '@tanstack/react-query'

export const DEMO_MODE = process.env.NEXT_PUBLIC_DEMO_MODE === 'true'
export const GITHUB_URL = 'https://github.com/Spongy01/BrokeNoMore'

export const TOKEN_KEY = 'brokenomore_token'
export const DEMO_USAGE_KEY = ['demo-usage']

// The demo keeps its token and chat thread in sessionStorage, so closing the tab ends it
// and a new visit never shows an old demo user's data. Otherwise it is localStorage as always.
export function appStorage(): Storage {
  return DEMO_MODE ? sessionStorage : localStorage
}

/** Expiry of a JWT in milliseconds, or null if it can't be read. */
export function tokenExpiresAt(token: string): number | null {
  try {
    const payload = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')))
    return typeof payload.exp === 'number' ? payload.exp * 1000 : null
  } catch {
    return null
  }
}

export function demoTokenValid(token: string | null): boolean {
  if (!token) return false
  const exp = tokenExpiresAt(token)
  return exp === null || Date.now() < exp
}

/** Refresh the banner's "questions left" after a chat answer. */
export function refreshDemoUsage(queryClient: QueryClient): void {
  if (DEMO_MODE) queryClient.invalidateQueries({ queryKey: DEMO_USAGE_KEY })
}

/**
 * Friendly text for the backend's demo errors. The backend's own messages are already plain
 * ("You've used all 20 demo questions. Clone the repo to keep going."), so they are kept;
 * only the token message, which talks about raw tokens, is reworded, and an unrecognised 429
 * gets a generic line. With the flag off the message is returned unchanged.
 */
export function demoErrorMessage(message: string, status: number): string {
  if (!DEMO_MODE) return message
  if (status === 429) {
    if (/demo tokens/i.test(message)) {
      return "You've used up this demo's AI allowance. Clone the repo to keep going."
    }
    const known = /demo questions|daily budget|demo transactions|demo sessions/i.test(message)
    return known
      ? message
      : "You've reached a demo limit. Please try again later, or clone the repo to run the full app."
  }
  return message // 400s (message length, transaction amount) are already readable
}
