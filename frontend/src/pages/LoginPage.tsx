import { useState } from 'react'
import type { FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Wordmark } from '@/components/Wordmark'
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
        <Wordmark size="lg" />
        <div className="max-w-lg">
          <p className="font-heading text-[2.4rem] leading-[1.15]">
            Every number in the IC note carries its evidence.
          </p>
          <figure className="mt-10 rounded-xl bg-ink-soft p-6 shadow-[0_20px_50px_-20px_rgba(0,0,0,0.6)]">
            <p className="font-heading text-[15px] leading-7 text-white/80">
              …the Restated Consolidated Statement of Profit and Loss shows{' '}
              <mark className="evidence-inline rounded-[2px] px-1 text-ink">revenue from operations</mark>{' '}
              in the column for the year it belongs to…
            </p>
            <figcaption className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-sage">
              <span className="inline-flex rounded-full bg-tint px-2.5 py-0.5 whitespace-nowrap text-ink">
                Prospectus, cited page
              </span>
              <span>Five checks before a figure is usable.</span>
            </figcaption>
          </figure>
        </div>
        <p className="text-xs text-sage">Decision support, never decision making.</p>
      </section>

      <section className="flex items-center justify-center bg-mist p-6">
        <form
          onSubmit={submit}
          className="w-full max-w-sm rounded-2xl bg-white p-8 shadow-card"
          aria-labelledby="login-title"
        >
          <p className="font-heading text-xl text-ink lg:hidden">
            Saakshya <span lang="hi" className="text-base text-saffron">साक्ष्य</span>
          </p>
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
