'use client'

import { useEffect, useState } from 'react'
import { usePathname, useRouter } from 'next/navigation'
import { useQuery } from '@tanstack/react-query'
import { apiGet } from '@/lib/api'
import {
  DEMO_MODE,
  DEMO_USAGE_KEY,
  GITHUB_URL,
  appStorage,
} from '@/components/demo/demo-mode'
import { OPEN_GUIDE_EVENT, askInChat } from '@/components/demo/demo-ask'
import { EXAMPLE_QUESTIONS } from '@/components/demo/demo-examples'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

const SEEN_KEY = 'brokenomore_demo_guide_seen'

// Falls back to the backend's default if the usage request fails
const DEFAULT_QUESTIONS = 20

/**
 * The welcome guide. It opens by itself the first time the dashboard loads in a demo session
 * (remembered in sessionStorage, like the demo token) and again from the nav bar's Help button.
 */
export default function DemoGuide() {
  const router = useRouter()
  const pathname = usePathname()
  const [open, setOpen] = useState(false)
  const [details, setDetails] = useState(false)

  // The same request and cache entry as the banner
  const { data } = useQuery({
    queryKey: DEMO_USAGE_KEY,
    queryFn: () => apiGet<{ max_questions: number }>('/demo/usage'),
    retry: 1,
  })
  const questions = data?.max_questions ?? DEFAULT_QUESTIONS

  useEffect(() => {
    if (!DEMO_MODE || !pathname.startsWith('/dashboard')) return
    if (appStorage().getItem(SEEN_KEY)) return
    appStorage().setItem(SEEN_KEY, '1')
    setOpen(true)
  }, [pathname])

  useEffect(() => {
    const show = () => setOpen(true)
    window.addEventListener(OPEN_GUIDE_EVENT, show)
    return () => window.removeEventListener(OPEN_GUIDE_EVENT, show)
  }, [])

  function ask(question: string) {
    setOpen(false)
    askInChat(question)
    if (!pathname.startsWith('/chat')) router.push('/chat')
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="max-h-[calc(100dvh-1.5rem)] md:max-h-[90dvh] overflow-y-auto sm:max-w-xl">
        <DialogHeader className="pr-7 sm:pr-0">
          <DialogTitle className="text-indigo-900">Welcome to the BrokeNoMore demo</DialogTitle>
          <DialogDescription>
            An AI agent that answers questions about spending. You&rsquo;re using made-up bank data, so ask anything.
          </DialogDescription>
        </DialogHeader>

        <ul className="list-disc space-y-1.5 pl-5 text-sm text-gray-700">
          <li>Ask about the sample spending in plain English.</li>
          <li>To add a transaction, just tell the chat. It asks you to confirm before it saves.</li>
          <li>Click &ldquo;N tools used&rdquo; under an answer to see the tools and SQL the agent ran.</li>
          <li>You have {questions} questions in this demo.</li>
        </ul>

        <div>
          <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-indigo-500">
            Try one
          </p>
          <div className="flex flex-col gap-2">
            {EXAMPLE_QUESTIONS.map(q => (
              <button
                key={q}
                type="button"
                onClick={() => ask(q)}
                className="rounded-lg border border-indigo-200 bg-white px-3 py-3 md:py-2 min-h-11 md:min-h-0 text-left text-sm text-indigo-700 transition-colors hover:bg-indigo-50"
              >
                {q}
              </button>
            ))}
          </div>
        </div>

        <p className="text-xs text-gray-500">
          Built with LangGraph, Gemini and Text-to-SQL.{' '}
          <a
            href={GITHUB_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-block py-3 -my-3 md:py-0 md:my-0 font-medium text-indigo-600 underline hover:text-indigo-800"
          >
            View the code on GitHub
          </a>
        </p>

        <div className="border-t border-indigo-100 pt-3">
          <button
            type="button"
            onClick={() => setDetails(d => !d)}
            aria-expanded={details}
            className="py-3 md:py-0 min-h-11 md:min-h-0 text-sm font-medium text-indigo-600 hover:text-indigo-800"
          >
            {details ? 'Hide details' : 'More details'}
          </button>

          {details && (
            <div className="mt-3 space-y-3 text-sm text-gray-700">
              <section>
                <h3 className="font-semibold text-indigo-900">The sample data</h3>
                <p>
                  About 3 months of made-up transactions on Demo Checking and Demo Credit Card,
                  ending today.
                </p>
              </section>
              <section>
                <h3 className="font-semibold text-indigo-900">What the agent can do</h3>
                <p>
                  It totals spending by category, month and account, and lists recent
                  transactions. Any other question goes through read-only SQL. It can add a
                  transaction after you confirm it. It sticks to personal finance and declines
                  other topics.
                </p>
              </section>
              <section>
                <h3 className="font-semibold text-indigo-900">How it is built</h3>
                <ul className="list-disc space-y-1 pl-5">
                  <li>A LangGraph agent that calls tools.</li>
                  <li>Gemini as the model.</li>
                  <li>Read-only Text-to-SQL for questions the other tools can&rsquo;t answer.</li>
                  <li>A confirm step before anything is written.</li>
                  <li>
                    An eval set of 33 questions, where it picks the right tool on the first try 97%
                    of the time.
                  </li>
                </ul>
              </section>
              <section>
                <h3 className="font-semibold text-indigo-900">Demo limits</h3>
                <p>
                  {questions} questions and a cap on AI tokens. CSV upload is turned off. Demo
                  data is deleted a few hours after you start.
                </p>
              </section>
            </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
