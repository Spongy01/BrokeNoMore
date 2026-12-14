'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { useAuth } from '@/lib/auth-context'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Button } from '@/components/ui/button'
import dynamic from 'next/dynamic'
import { ChevronDown, LayoutDashboard, Menu, MessageSquare } from 'lucide-react'

const NAV_LINKS = [
  { href: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { href: '/chat', label: 'Chat', icon: MessageSquare },
]

// Written out so the bundler drops the demo button from builds without the flag
const HelpButton = process.env.NEXT_PUBLIC_DEMO_MODE === 'true' ? dynamic(() => import('@/components/demo/demo-help-button')) : () => null

export default function Nav() {
  const pathname = usePathname()
  const { user, logout } = useAuth()

  return (
    <nav className="bg-indigo-900 text-white px-4 md:px-6 py-2 md:py-3 flex items-center gap-2 md:gap-6">
      <span className="text-indigo-300 font-extrabold text-lg mr-auto md:mr-4 whitespace-nowrap">🪙 BrokeNoMore</span>

      {/* Phones and small tablets: Help and a menu with the pages and the account */}
      <div className="flex items-center gap-1 md:hidden">
        <HelpButton />
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Menu"
              className="text-indigo-300 hover:text-white hover:bg-indigo-800"
            >
              <Menu className="w-5 h-5" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-56">
            {NAV_LINKS.map(({ href, label, icon: Icon }) => (
              <DropdownMenuItem key={href} asChild className="cursor-pointer">
                <Link href={href} className={pathname.startsWith(href) ? 'font-semibold text-indigo-700' : ''}>
                  <Icon className="w-4 h-4 mr-2" />
                  {label}
                </Link>
              </DropdownMenuItem>
            ))}
            <DropdownMenuSeparator />
            <DropdownMenuLabel className="truncate font-normal text-gray-500">
              {user?.email ?? 'Account'}
            </DropdownMenuLabel>
            <DropdownMenuItem className="text-red-600 cursor-pointer" onClick={() => logout()}>
              Sign out
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      <div className="hidden md:flex items-center gap-1">
        {NAV_LINKS.map(({ href, label, icon: Icon }) => (
          <Link
            key={href}
            href={href}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
              pathname.startsWith(href)
                ? 'bg-indigo-800 text-white'
                : 'text-indigo-300 hover:text-white hover:bg-indigo-800'
            }`}
          >
            <Icon className="w-4 h-4" />
            {label}
          </Link>
        ))}
      </div>

      <div className="ml-auto hidden md:flex items-center gap-1">
        <HelpButton />
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              className="text-indigo-300 hover:text-white hover:bg-indigo-800 text-sm max-w-[16rem]"
            >
              <span className="truncate">{user?.email ?? 'Account'}</span>
              <ChevronDown className="w-4 h-4 ml-1" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem
              className="text-red-600 cursor-pointer"
              onClick={() => logout()}
            >
              Sign out
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </nav>
  )
}
