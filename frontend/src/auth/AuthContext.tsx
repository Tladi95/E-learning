import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import { apiRequest, type AuthUser, post } from './api'
import { AuthContext } from './context'

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null)
  const [loading, setLoading] = useState(true)
  const [authError, setAuthError] = useState<string | null>(null)

  const refresh =  useCallback(async () => {
    const result = await apiRequest<{ user: AuthUser | null }>('me/')
    setUser(result.user)
    return result.user
  }, [])

  useEffect(() => {
    let active = true
    apiRequest<{ user: AuthUser | null }>('me/')
      .then(({ user: currentUser }) => {
        if (active) setUser(currentUser)
      })
      .catch(() => {
        if (active) {
          setUser(null)
          setAuthError('Could not connect to the learning platform.')
        }
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  const logout = useCallback(async () => {
    await post<void>('logout/')
    setUser(null)
  }, [])

  const value = useMemo(
    () => ({ user, loading, authError, setUser, refresh, logout }),
    [user, loading, authError, refresh, logout],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
