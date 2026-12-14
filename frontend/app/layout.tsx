import type { Metadata, Viewport } from 'next'
import { Inter } from 'next/font/google'
import './globals.css'
import { AuthProvider } from '@/lib/auth-context'
import QueryProvider from './query-provider'
import { Toaster } from '@/components/ui/sonner'
import dynamic from 'next/dynamic'

const inter = Inter({ subsets: ['latin'] })

// The flag is written out here, not read from DEMO_MODE, so the bundler drops the banner (and
// its import) from builds without it.
const DemoBanner =
  process.env.NEXT_PUBLIC_DEMO_MODE === 'true'
    ? dynamic(() => import('@/components/demo/demo-banner'))
    : null

export const metadata: Metadata = {
  title: 'BrokeNoMore',
  description: 'Your personal finance AI',
}

// The on-screen keyboard shrinks the page (instead of covering the bottom of it), so the chat
// input stays above the keyboard on Android; iOS scrolls the focused field into view anyway.
export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
  interactiveWidget: 'resizes-content',
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className={inter.className}>
        <QueryProvider>
          <AuthProvider>
            {DemoBanner && <DemoBanner />}
            {children}
            <Toaster />
          </AuthProvider>
        </QueryProvider>
      </body>
    </html>
  )
}
