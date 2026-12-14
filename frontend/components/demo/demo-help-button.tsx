'use client'

import { CircleHelp } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { OPEN_GUIDE_EVENT } from '@/components/demo/demo-ask'

/** "Help" in the nav bar (demo mode only): opens the welcome guide again. */
export default function DemoHelpButton() {
  return (
    <Button
      variant="ghost"
      aria-label="Help"
      className="text-indigo-300 hover:text-white hover:bg-indigo-800 text-sm max-sm:w-11 max-sm:px-0"
      onClick={() => window.dispatchEvent(new Event(OPEN_GUIDE_EVENT))}
    >
      <CircleHelp className="w-5 h-5 sm:w-4 sm:h-4 sm:mr-1.5" />
      <span className="max-sm:sr-only">Help</span>
    </Button>
  )
}
