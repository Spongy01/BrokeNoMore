'use client'

import { useState, useRef, useEffect } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ApiError, MESSAGES, apiGet, apiPost, isRetryable } from '@/lib/api'
import { THREAD_ID_KEY } from '@/lib/chat-storage'
import dynamic from 'next/dynamic'
import { useDemoAsk } from '@/components/demo/demo-ask'
import { DEMO_MODE, appStorage, refreshDemoUsage } from '@/components/demo/demo-mode'
import type { PendingTransaction, QueryResponse, ThreadHistory, ToolCall } from '@/lib/types'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { SendHorizontal, SquarePen } from 'lucide-react'
import { cn } from '@/lib/utils'
import { MarkdownMessage } from '@/components/chat/MarkdownMessage'
import { PendingTransactionCard } from '@/components/chat/PendingTransactionCard'
import { ToolCallsPanel } from '@/components/chat/ToolCallsPanel'

interface Message {
  role: 'user' | 'assistant' | 'error'
  content: string
  toolCalls?: ToolCall[]
  // On a failed reply that is worth retrying: what "Try again" sends or resolves again
  retry?: { text: string } | { approved: boolean }
}

// Written out so the bundler drops the demo code from builds without the flag
const ExampleChips =
  process.env.NEXT_PUBLIC_DEMO_MODE === 'true'
  ? dynamic(() => import('@/components/demo/demo-example-chips'))
  : (() => null) as React.ComponentType<{ onPick: (question: string) => void }>
const useAsk = process.env.NEXT_PUBLIC_DEMO_MODE === 'true' ? useDemoAsk : () => {}

const WELCOME: Message = {
  role: 'assistant',
  content: "Hi! I'm your finance AI. Ask me anything about your spending — for example, \"How much did I spend on food last month?\"",
}

export default function ChatPage() {
  const [messages, setMessages] = useState<Message[]>([WELCOME])
  const [threadId, setThreadId] = useState<string | null>(null)
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const [historyLoading, setHistoryLoading] = useState(false)
  const [pending, setPending] = useState<PendingTransaction[] | null>(null)
  const [resolving, setResolving] = useState(false)
  const [asked, setAsked] = useState<string | null>(null)
  const queryClient = useQueryClient()
  const rootRef = useRef<HTMLDivElement>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const bottomRef = useRef<HTMLDivElement>(null)
  const [inputFocused, setInputFocused] = useState(false)

  // On phones the chat fills exactly the visible screen below the nav, and the page itself never
  // scrolls: only the message list does. The height comes from the visual viewport, which shrinks
  // when the keyboard opens (on iOS Safari too), so the input row sits right above the keyboard.
  useEffect(() => {
    const el = rootRef.current
    if (!el) return
    const phone = window.matchMedia('(max-width: 767px)')
    const vv = window.visualViewport
    document.documentElement.classList.add('chat-page')
    let wasCompact = false
    function fit() {
      if (!el) return
      if (!phone.matches || !vv) {
        el.style.height = ''
        return
      }
      const docTop = el.getBoundingClientRect().top + window.scrollY
      let height: number
      if (vv.height - docTop < 260) {
        // Very little room (small phone, keyboard open): hide the nav by scrolling the chat to
        // the top of the visible area, and give the chat all of it
        height = Math.round(vv.height)
        if (Math.abs(window.scrollY - docTop) > 1) window.scrollTo(0, docTop)
        wasCompact = true
      } else {
        height = Math.round(vv.pageTop + vv.height - docTop)
        if (wasCompact) window.scrollTo(0, 0) // the keyboard closed: bring the nav back
        wasCompact = false
      }
      const value = `${height}px`
      if (el.style.height !== value) {
        el.style.height = value
        const list = listRef.current
        if (list) list.scrollTop = list.scrollHeight
      }
    }
    fit()
    vv?.addEventListener('resize', fit)
    vv?.addEventListener('scroll', fit)
    window.addEventListener('resize', fit)
    const observer = new ResizeObserver(fit)
    observer.observe(document.body)
    return () => {
      document.documentElement.classList.remove('chat-page')
      vv?.removeEventListener('resize', fit)
      vv?.removeEventListener('scroll', fit)
      window.removeEventListener('resize', fit)
      observer.disconnect()
      if (el) el.style.height = ''
    }
  }, [])

  // Restore the saved conversation on mount
  useEffect(() => {
    const saved = appStorage().getItem(THREAD_ID_KEY)
    if (!saved) return
    let cancelled = false
    setHistoryLoading(true)
    apiGet<ThreadHistory>(`/query/${encodeURIComponent(saved)}/messages`)
      .then(history => {
        if (cancelled) return
        setThreadId(saved)
        setMessages([
          WELCOME,
          ...history.messages.map(m => ({ role: m.role, content: m.content, toolCalls: m.tool_calls })),
        ])
        setPending(history.pending_transactions)
      })
      .catch(err => {
        if (cancelled) return
        // Unknown or foreign thread: forget it and start fresh, silently
        if (err instanceof ApiError && (err.status === 403 || err.status === 404)) {
          appStorage().removeItem(THREAD_ID_KEY)
        } else {
          // Transient failure: keep the thread so the next message still continues it
          setThreadId(saved)
        }
      })
      .finally(() => {
        if (!cancelled) setHistoryLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  function startNewChat() {
    appStorage().removeItem(THREAD_ID_KEY)
    setThreadId(null)
    setMessages([WELCOME])
    setPending(null)
    setInput('')
  }

  useEffect(() => {
    if (window.matchMedia('(min-width: 768px)').matches) {
      bottomRef.current?.scrollIntoView({ behavior: 'smooth' }) // desktop: as before
      return
    }
    // Phones: scroll the list itself, never the page
    const list = listRef.current
    if (list) list.scrollTo({ top: list.scrollHeight, behavior: 'smooth' })
  }, [messages, pending, loading])

  async function sendMessage(question?: string) {
    const text = (question ?? input).trim()
    if (!text || loading || historyLoading || pending || resolving) return

    setInput('')
    setMessages(prev => [...prev, { role: 'user', content: text }])
    setLoading(true)

    try {
      const body = threadId
        ? { message: text, thread_id: threadId }
        : { message: text }
      const data = await apiPost<QueryResponse>('/query', body)
      setThreadId(data.thread_id)
      appStorage().setItem(THREAD_ID_KEY, data.thread_id)
      if (data.pending_transactions?.length) {
        setPending(data.pending_transactions)
      } else {
        setMessages(prev => [
          ...prev,
          { role: 'assistant', content: data.response, toolCalls: data.tool_calls },
        ])
      }
    } catch (err) {
      setMessages(prev => [
        ...prev,
        {
          role: 'error',
          content: err instanceof ApiError ? err.message : MESSAGES.server,
          retry: isRetryable(err) ? { text } : undefined,
        },
      ])
    } finally {
      setLoading(false)
      refreshDemoUsage(queryClient)
    }
  }

  // Demo: a question picked in the guide or on a chip is sent once the chat is ready; if a
  // confirmation is waiting it goes into the input box instead
  useAsk(setAsked)
  useEffect(() => {
    if (!asked || loading || historyLoading) return
    setAsked(null)
    if (pending || resolving) setInput(asked)
    else sendMessage(asked)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asked, loading, historyLoading])

  async function resolvePending(approved: boolean) {
    if (!threadId || resolving) return
    setResolving(true)
    try {
      const data = await apiPost<QueryResponse>(
        `/query/${encodeURIComponent(threadId)}/resume`,
        { approved }
      )
      setPending(data.pending_transactions?.length ? data.pending_transactions : null)
      if (!data.pending_transactions?.length) {
        setMessages(prev => [
          ...prev,
          { role: 'assistant', content: data.response, toolCalls: data.tool_calls },
        ])
      }
      if (approved) queryClient.invalidateQueries({ queryKey: ['transactions'] })
    } catch (err) {
      // 409: nothing is waiting any more (e.g. resolved in another tab), so drop the card
      if (err instanceof ApiError && err.status === 409) setPending(null)
      setMessages(prev => [
        ...prev,
        {
          role: 'error',
          content: err instanceof ApiError ? err.message : MESSAGES.server,
          retry: isRetryable(err) && !(err instanceof ApiError && err.status === 409) ? { approved } : undefined,
        },
      ])
    } finally {
      setResolving(false)
      refreshDemoUsage(queryClient)
    }
  }

  // "Try again" on a failed reply: the failed question stays in the chat, and the same one is sent again
  function retryFailed(index: number) {
    const failed = messages[index]
    if (!failed?.retry || loading || resolving) return
    const retry = failed.retry
    if ('text' in retry) {
      // drop the error and the question above it; sending adds the question back at the end
      const drop = messages[index - 1]?.role === 'user' ? [index - 1, index] : [index]
      setMessages(prev => prev.filter((_, j) => !drop.includes(j)))
      sendMessage(retry.text)
    } else {
      setMessages(prev => prev.filter((_, j) => j !== index))
      resolvePending(retry.approved)
    }
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      sendMessage()
    }
  }

  return (
    <div
      ref={rootRef}
      className={cn(
        // -mb cancels the page padding on phones so the chat ends exactly at the screen bottom
        'flex flex-col -mb-6 sm:-mb-8 md:mb-0',
        DEMO_MODE
          ? 'h-[calc(100dvh-11.5rem)] md:h-[calc(100dvh-8.75rem)]'
          : 'h-[calc(100dvh-8.5rem)] md:h-[calc(100dvh-7rem)]'
      )}
    >
      <div className="flex justify-end pb-2">
        <Button
          variant="ghost"
          size="sm"
          onClick={startNewChat}
          disabled={loading || historyLoading || resolving}
          className="text-indigo-600 hover:text-indigo-700 hover:bg-indigo-50"
        >
          <SquarePen className="w-4 h-4 mr-1.5" />
          New chat
        </Button>
      </div>

      <div ref={listRef} className="flex-1 min-h-0 overflow-y-auto overscroll-contain space-y-4 pb-4">
        {messages.map((msg, i) => (
          <div
            key={i}
            className={cn('flex gap-3', msg.role === 'user' ? 'justify-end' : 'justify-start')}
          >
            {msg.role !== 'user' && (
              <div className="w-8 h-8 rounded-full bg-indigo-500 flex items-center justify-center text-sm flex-shrink-0 mt-0.5">
                🤖
              </div>
            )}
            <div
              className={cn(
                'flex flex-col gap-1 min-w-0 max-w-[85%] md:max-w-[75%]',
                msg.role === 'user' ? 'items-end' : 'items-start'
              )}
            >
              <div
                className={cn(
                  'rounded-2xl px-4 py-2.5 text-sm leading-relaxed break-words max-w-full',
                  msg.role === 'user'
                    ? 'bg-indigo-500 text-white rounded-tr-sm'
                    : msg.role === 'error'
                    ? 'bg-red-50 border border-red-200 text-red-700 rounded-tl-sm'
                    : 'bg-white border border-indigo-200 text-gray-800 rounded-tl-sm'
                )}
              >
                {msg.role === 'assistant' ? <MarkdownMessage content={msg.content} /> : msg.content}
              </div>
              {msg.role === 'error' && msg.retry && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => retryFailed(i)}
                  disabled={loading || resolving}
                  className="md:h-7 border-red-200 text-red-700 hover:bg-red-50"
                >
                  Try again
                </Button>
              )}
              {msg.role === 'assistant' && msg.toolCalls && msg.toolCalls.length > 0 && (
                <ToolCallsPanel calls={msg.toolCalls} />
              )}
            </div>
          </div>
        ))}

        {messages.length === 1 && !loading && !historyLoading && !pending && (
          <ExampleChips onPick={sendMessage} />
        )}

        {pending && (
          <div className="flex gap-3 justify-start">
            <div className="w-8 h-8 rounded-full bg-indigo-500 flex items-center justify-center text-sm flex-shrink-0 mt-0.5">
              🤖
            </div>
            <PendingTransactionCard
              transactions={pending}
              busy={resolving}
              onConfirm={() => resolvePending(true)}
              onCancel={() => resolvePending(false)}
            />
          </div>
        )}

        {historyLoading && (
          <p className="text-center text-xs text-gray-400">Loading conversation…</p>
        )}

        {loading && (
          <div className="flex gap-3 justify-start">
            <div className="w-8 h-8 rounded-full bg-indigo-200 flex items-center justify-center text-sm flex-shrink-0">
              🤖
            </div>
            <div className="bg-white border border-indigo-200 rounded-2xl rounded-tl-sm px-4 py-3">
              <div className="flex gap-1 items-center">
                <span className="w-1.5 h-1.5 bg-indigo-300 rounded-full animate-bounce [animation-delay:0ms]" />
                <span className="w-1.5 h-1.5 bg-indigo-300 rounded-full animate-bounce [animation-delay:150ms]" />
                <span className="w-1.5 h-1.5 bg-indigo-300 rounded-full animate-bounce [animation-delay:300ms]" />
              </div>
            </div>
          </div>
        )}

        <div ref={bottomRef} />
      </div>

      <div
        className={cn(
          'shrink-0 flex gap-2 pt-3 border-t border-indigo-100 md:pt-4 md:pb-0',
          // the home-indicator inset only matters while the keyboard is closed
          inputFocused ? 'pb-2' : 'pb-[max(0.75rem,env(safe-area-inset-bottom))]'
        )}
      >
        <Input
          value={input}
          onChange={e => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          onFocus={() => setInputFocused(true)}
          onBlur={() => setInputFocused(false)}
          placeholder={pending ? 'Confirm or cancel the transaction above…' : 'Ask about your finances…'}
          disabled={loading || historyLoading || !!pending || resolving}
          className="flex-1 min-w-0 text-ellipsis rounded-full border-indigo-200 bg-white focus-visible:ring-indigo-400 px-5"
        />
        <Button
          onClick={() => sendMessage()}
          disabled={loading || historyLoading || !!pending || resolving || !input.trim()}
          size="icon"
          className="rounded-full bg-indigo-500 hover:bg-indigo-600 text-white w-11 h-11 md:w-10 md:h-10 flex-shrink-0"
        >
          <SendHorizontal className="w-4 h-4" />
        </Button>
      </div>
    </div>
  )
}
