import { useState } from 'react'
import type { FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ApiError } from '@/lib/api'
import { useAuth } from '@/lib/auth'

export function LoginPage() {
  const { login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await login(username.trim(), password)
      const from = (location.state as { from?: string } | null)?.from
      navigate(from && from !== '/login' ? from : '/cases', { replace: true })
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 401
          ? 'Invalid username or password'
          : 'The server did not respond. Check that the API is running and try again.',
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="grid min-h-svh lg:grid-cols-[1.1fr_1fr]">
      <section className="relative hidden flex-col justify-between overflow-hidden bg-ink p-12 text-white lg:flex">
        <div>
          <p className="font-heading text-2xl">Saakshya</p>
          <p className="mt-1 text-sm text-sage">साक्ष्य · evidence</p>
        </div>
        <div className="max-w-md">
          <p className="font-heading text-[2.1rem] leading-tight">
            Every number in the IC note carries its evidence.
          </p>
          <figure className="mt-10 rounded-md bg-ink-soft p-5 text-[13px] leading-6 text-white/80">
            <p>
              …the Restated Statement of Profit and Loss shows{' '}
              <mark className="rounded-[2px] bg-saffron/90 px-1 text-ink">profit for the year</mark>{' '}
              alongside the period column it belongs to…
            </p>
            <figcaption className="mt-3 inline-flex rounded-full bg-tint px-2.5 py-0.5 text-xs text-ink">
              Source page · highlighted line
            </figcaption>
          </figure>
        </div>
        <p className="text-xs text-sage">Decision support, never decision making.</p>
      </section>

      <section className="flex items-center justify-center bg-white p-6">
        <form onSubmit={submit} className="w-full max-w-sm" aria-labelledby="login-title">
          <p className="font-heading text-xl text-ink lg:hidden">Saakshya</p>
          <h1 id="login-title" className="mt-2 font-heading text-[1.65rem] text-ink">
            Sign in to the review workspace
          </h1>
          <p className="mt-1 text-sm text-slate">Use your DCM desk account.</p>
          <div className="mt-8 grid gap-4">
            <div className="grid gap-1.5">
              <Label htmlFor="username">Username</Label>
              <Input
                id="username"
                autoComplete="username"
                required
                autoFocus
                value={username}
                onChange={(e) => setUsername(e.target.value)}
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="password">Password</Label>
              <Input
                id="password"
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>
            {error && (
              <p role="alert" className="rounded-sm bg-vermilion/10 px-3 py-2 text-sm text-vermilion">
                {error}
              </p>
            )}
            <Button type="submit" className="mt-2 h-9" disabled={busy}>
              {busy ? 'Signing in…' : 'Sign in'}
            </Button>
          </div>
          <p className="mt-10 text-xs text-slate">
            Demo accounts are fictional. Policy and exposure data in this prototype are synthetic.
          </p>
        </form>
      </section>
    </main>
  )
}
