import { useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { LOGIN_PATH, apiFetch, getToken, setOnUnauthorized, setToken } from './api'
import type { LoginResponse, Permission, Role, User } from './types'

/** Mirrors backend saakshya/auth.py ROLE_PERMISSIONS. It only hides controls; the server
 * enforces every permission itself. */
const MAKER: Permission[] = ['read', 'run', 'comment', 'submit']
export const ROLE_PERMISSIONS: Record<Role, ReadonlySet<Permission>> = {
  analyst: new Set(MAKER),
  reviewer: new Set([...MAKER, 'review']),
  approver: new Set([...MAKER, 'review', 'approve']),
  viewer: new Set(['read']),
}

export interface AuthValue {
  user: User | null
  /** True while a stored token is being checked against /auth/me. */
  checking: boolean
  login(username: string, password: string): Promise<User>
  logout(): void
  can(p: Permission): boolean
}

export const AuthContext = createContext<AuthValue | null>(null)

export function makeAuthValue(
  user: User | null,
  actions: Pick<AuthValue, 'login' | 'logout'>,
  checking = false,
): AuthValue {
  return {
    user,
    checking,
    ...actions,
    can: (p) => (user ? ROLE_PERMISSIONS[user.role].has(p) : false),
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [user, setUser] = useState<User | null>(null)
  const [checking, setChecking] = useState(() => getToken() !== null)

  const logout = useCallback(() => {
    setToken(null)
    setUser(null)
    queryClient.clear()
  }, [queryClient])

  useEffect(() => {
    setOnUnauthorized(() => {
      setUser(null)
      queryClient.clear()
    })
    return () => setOnUnauthorized(() => {})
  }, [queryClient])

  useEffect(() => {
    if (!getToken()) return
    let live = true
    apiFetch<User>('/auth/me')
      .then((me) => live && setUser(me))
      .catch(() => live && setUser(null))
      .finally(() => live && setChecking(false))
    return () => {
      live = false
    }
  }, [])

  const login = useCallback(async (username: string, password: string) => {
    const res = await apiFetch<LoginResponse>(LOGIN_PATH, {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    })
    setToken(res.access_token)
    setUser(res.user)
    return res.user
  }, [])

  const value = useMemo(
    () => makeAuthValue(user, { login, logout }, checking),
    [user, login, logout, checking],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthValue {
  const v = useContext(AuthContext)
  if (!v) throw new Error('useAuth must be used inside AuthProvider')
  return v
}
