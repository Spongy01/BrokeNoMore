'use client'

import { EXAMPLE_QUESTIONS } from '@/components/demo/demo-examples'

/** The example questions as clickable chips, shown in the empty chat in demo mode. */
export default function DemoExampleChips({ onPick }: { onPick: (question: string) => void }) {
  return (
    <div className="flex flex-wrap gap-2 pl-11">
      {EXAMPLE_QUESTIONS.map(q => (
        <button
          key={q}
          type="button"
          onClick={() => onPick(q)}
          className="rounded-full border border-indigo-200 bg-white px-3 py-1.5 text-left text-xs text-indigo-700 transition-colors hover:bg-indigo-50"
        >
          {q}
        </button>
      ))}
    </div>
  )
}
