// The hand-off from the guide (or a chip) to the chat, and the event that opens the guide.
// No copy lives here, so builds without the demo flag carry none of the demo text.
import { useEffect } from 'react'
import { appStorage } from '@/components/demo/demo-mode'

export const OPEN_GUIDE_EVENT = 'brokenomore-demo-open-guide'
const ASK_KEY = 'brokenomore_demo_ask'
const ASK_EVENT = 'brokenomore-demo-ask'

/** Hands a question to the chat page. On the chat page it is sent right away; from another
 *  page the caller navigates to /chat first, and the chat picks the question up when it loads. */
export function askInChat(question: string): void {
  appStorage().setItem(ASK_KEY, question)
  window.dispatchEvent(new Event(ASK_EVENT))
}

/** Chat page side: calls onAsk with each question handed over by askInChat. */
export function useDemoAsk(onAsk: (question: string) => void): void {
  useEffect(() => {
    const take = () => {
      const q = appStorage().getItem(ASK_KEY)
      if (!q) return
      appStorage().removeItem(ASK_KEY)
      onAsk(q)
    }
    take() // a question left by the guide before this page loaded
    window.addEventListener(ASK_EVENT, take)
    return () => window.removeEventListener(ASK_EVENT, take)
    // onAsk is a state setter from the page, which never changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
}
