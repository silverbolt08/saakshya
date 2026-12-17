import { LogOut } from 'lucide-react'
import { useAuth } from '@/lib/auth'
import { humanise } from '@/lib/format'

/** Name, role and sign-out, for the dark header bars. */
export function UserMenu() {
  const { user, logout } = useAuth()
  if (!user) return null
  const name = user.display_name.replace(/\s*\([^)]*\)\s*$/, '')
  return (
    <div className="flex items-center gap-3 text-sm">
      <div className="text-right leading-tight">
        <p className="text-white">{name}</p>
        <p className="text-xs text-sage">{humanise(user.role)}</p>
      </div>
      <button
        type="button"
        onClick={logout}
        className="rounded-sm p-1.5 text-sage hover:bg-white/10 hover:text-white"
        aria-label="Sign out"
        title="Sign out"
      >
        <LogOut className="size-4" />
      </button>
    </div>
  )
}
