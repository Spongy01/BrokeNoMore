'use client'

import { useState } from 'react'
import { ChevronRight } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { ToolCall } from '@/lib/types'

// "get_top_merchants" -> "Get top merchants"
function readableName(name: string): string {
  const words = name.replace(/_/g, ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

function formatValue(v: unknown): string {
  return typeof v === 'string' ? v : JSON.stringify(v)
}

/** A small, muted "N tools used" link under an assistant answer. Closed by default; opening it
 *  lists the calls in the order they ran. */
export function ToolCallsPanel({ calls }: { calls: ToolCall[] }) {
  const [open, setOpen] = useState(false)
  if (calls.length === 0) return null

  return (
    <div className="text-xs max-w-full min-w-0">
      <button
        type="button"
        onClick={() => setOpen(o => !o)}
        aria-expanded={open}
        className="inline-flex items-center gap-0.5 px-1 py-3 md:py-0 min-h-11 md:min-h-0 text-gray-400 hover:text-indigo-600 transition-colors"
      >
        <ChevronRight className={cn('w-3 h-3 transition-transform', open && 'rotate-90')} />
        {calls.length} {calls.length === 1 ? 'tool' : 'tools'} used
      </button>

      {open && (
        <ol className="mt-1 space-y-2 rounded-lg border border-indigo-100 bg-white/60 p-3 text-gray-600 min-w-0">
          {calls.map((call, i) => {
            // The SQL gets its own block, so it is not repeated as a key: value line
            const args = Object.entries(call.arguments).filter(
              ([k]) => !(call.sql && k === 'sql_query')
            )
            return (
              <li key={i} className="space-y-1">
                <div className="flex items-center gap-2">
                  <span className="font-medium text-gray-700">
                    {i + 1}. {readableName(call.name)}
                  </span>
                  {call.failed && (
                    <span className="rounded bg-red-50 border border-red-200 px-1.5 py-0.5 text-[10px] font-medium text-red-600">
                      Failed
                    </span>
                  )}
                </div>
                {args.length > 0 && (
                  <div className="font-mono text-[11px] text-gray-500 break-words">
                    {args.map(([k, v]) => (
                      <div key={k}>
                        {k}: {formatValue(v)}
                      </div>
                    ))}
                  </div>
                )}
                {call.sql && (
                  <pre className="overflow-x-auto rounded bg-indigo-50 px-2 py-1.5 font-mono text-[11px] text-indigo-800 whitespace-pre-wrap">
                    <code>{call.sql}</code>
                  </pre>
                )}
                {call.result_preview && (
                  <pre
                    className={cn(
                      'overflow-x-auto whitespace-pre-wrap break-words font-mono text-[11px]',
                      call.failed ? 'text-red-600' : 'text-gray-500'
                    )}
                  >
                    {call.result_preview}
                  </pre>
                )}
              </li>
            )
          })}
        </ol>
      )}
    </div>
  )
}
