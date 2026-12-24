import { useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import * as client from './api'

type Auth = {
  user: client.User | null
  ready: boolean
  can: (permission: string) => boolean
  signIn: (email: string, password: string) => Promise<void>
  signOut: () => Promise<void>
}
const Context = createContext<Auth | null>(null)
export const AuthContext = Context

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<client.User | null>(null)
  const [ready, setReady] = useState(false)
  const queries = useQueryClient()

  useEffect(() => {
    client.onSessionLost(() => { queries.clear(); setUser(null) })
    client.refreshSession().then((s) => setUser(s.user)).catch(() => {}).finally(() => setReady(true))
  }, [queries])

  const value: Auth = {
    user,
    ready,
    can: (permission) => !!user?.permissions.includes(permission),
    signIn: async (email, password) => setUser((await client.login(email, password)).user),
    signOut: async () => {
      await client.logout().catch(() => {})
      queries.clear() // nothing from this session may be shown to the next person
      setUser(null)
    },
  }
  return <Context.Provider value={value}>{children}</Context.Provider>
}

export function useAuth(): Auth {
  const value = useContext(Context)
  if (!value) throw new Error('useAuth needs AuthProvider')
  return value
}
