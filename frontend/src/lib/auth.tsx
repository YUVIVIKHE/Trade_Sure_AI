import { useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import * as client from './api'

type Auth = {
  user: client.User | null
  ready: boolean
  can: (permission: string) => boolean
  selectionRequired: boolean
  signIn: (email: string, password: string) => Promise<void>
  selectRole: (role: string) => Promise<void>
  signOut: () => Promise<void>
}
const Context = createContext<Auth | null>(null)
export const AuthContext = Context

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<client.User | null>(null)
  const [ready, setReady] = useState(false)
  const [selectionRequired, setSelectionRequired] = useState(false)
  const queries = useQueryClient()
  const navigate = useNavigate()

  useEffect(() => {
    client.onSessionLost(() => {
      queries.clear()
      setUser(null)
      setSelectionRequired(false)
      navigate('/', { replace: true })
    })
    client.refreshSession().then((s) => { setUser(s.user); setSelectionRequired(!s.user.active_role) }).catch(() => {}).finally(() => setReady(true))
  }, [queries, navigate])

  const value: Auth = {
    user,
    ready,
    can: (permission) => !!user?.permissions.includes(permission),
    selectionRequired,
    signIn: async (email, password) => {
      const session = await client.login(email, password)
      queries.clear()
      setUser(session.user)
      setSelectionRequired(true)
      navigate('/', { replace: true })
    },
    selectRole: async (role) => {
      const response = await client.api.post<{ access_token: string; user: client.User }>('/auth/select-role', { role })
      client.setToken(response.data.access_token)
      queries.clear()
      setUser(response.data.user)
      setSelectionRequired(false)
      navigate('/', { replace: true })
    },
    signOut: async () => {
      await client.logout().catch(() => {})
      queries.clear() // nothing from this session may be shown to the next person
      setUser(null)
      setSelectionRequired(false)
      navigate('/', { replace: true })
    },
  }
  return <Context.Provider value={value}>{children}</Context.Provider>
}

export function useAuth(): Auth {
  const value = useContext(Context)
  if (!value) throw new Error('useAuth needs AuthProvider')
  return value
}
