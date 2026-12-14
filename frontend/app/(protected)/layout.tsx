import { Fragment, ReactNode } from 'react'
import Nav from '@/components/nav'
import DemoGuard from '@/components/demo/demo-guard'
import dynamic from 'next/dynamic'

// The flag is written out here, not read from DEMO_MODE, so the bundler can drop the demo
// code from builds without it.
const Guard = process.env.NEXT_PUBLIC_DEMO_MODE === 'true' ? DemoGuard : Fragment
const Guide =
  process.env.NEXT_PUBLIC_DEMO_MODE === 'true' ? dynamic(() => import('@/components/demo/demo-guide')) : () => null

export default function ProtectedLayout({ children }: { children: ReactNode }) {
  return (
    <Guard>
      {/* No minimum height on phones: the demo banner sits above this, and a full-screen minimum would make the page scroll by the banner's height */}
      <div className="md:min-h-screen md:min-h-dvh flex flex-col">
        <Nav />
        <Guide />
        <main className="flex-1 container mx-auto px-4 sm:px-6 py-6 sm:py-8 max-w-6xl">
          {children}
        </main>
      </div>
    </Guard>
  )
}
