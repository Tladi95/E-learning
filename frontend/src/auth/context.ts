import { createContext } from 'react'
import type { AuthUser } from './api'

export type AuthContextValue = {
  user: AuthUser | null
  loading: boolean
  authError: string | null
  setUser: (user: AuthUser | null) => void
  refresh: () => Promise<AuthUser | null>
  logout: () => Promise<void>
}

export const AuthContext = createContext<AuthContextValue | null>(null)
