'use client'

import { CircleHelp } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { OPEN_GUIDE_EVENT } from '@/components/demo/demo-ask'

/** "Help" in the nav bar (demo mode only): opens the welcome guide again. */
export default function DemoHelpButton() {
  return (
    <Button
      variant="ghost"
      className="text-indigo-300 hover:text-white hover:bg-indigo-800 text-sm"
      onClick={() => window.dispatchEvent(new Event(OPEN_GUIDE_EVENT))}
    >
      <CircleHelp className="w-4 h-4 mr-1.5" />
      Help
    </Button>
  )
}
