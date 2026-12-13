import { ReactNode } from 'react'
import { DEMO_MODE, GITHUB_URL } from '@/components/demo/demo-mode'

/**
 * Wraps a CSV upload control. With the demo flag off it returns the control unchanged. In demo
 * mode the control is dimmed and unclickable, and hovering or focusing it shows a tooltip with
 * a link to the repo.
 */
export default function DemoCsvTip({ children }: { children: ReactNode }) {
  if (!DEMO_MODE) return <>{children}</>
  return (
    <div className="group relative h-full" tabIndex={0}>
      <div className="h-full opacity-50 pointer-events-none select-none" aria-disabled="true">
        {children}
      </div>
      <div className="absolute left-1/2 top-full z-20 hidden -translate-x-1/2 pt-2 group-hover:block group-focus-within:block group-focus:block">
        <div className="w-56 rounded-md border border-indigo-200 bg-white p-3 text-center text-xs text-gray-600 shadow-md">
          CSV upload is in the full app only.{' '}
          <a
            href={GITHUB_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="font-medium text-indigo-600 underline hover:text-indigo-800"
          >
            Get it on GitHub
          </a>
        </div>
      </div>
    </div>
  )
}
