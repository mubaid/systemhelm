import { useState, useEffect, type ReactNode } from 'react'
import { getMe, logout as apiLogout } from '../lib/api'
import { AuthContext } from '../hooks/useAuth'

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<string | null>(null)
  const [isChecking, setIsChecking] = useState(true)

  useEffect(() => {
    getMe()
      .then((r) => setUser(r.username))
      .catch(() => setUser(null))
      .finally(() => setIsChecking(false))
  }, [])

  const login = (username: string) => {
    setUser(username)
  }

  const logout = async () => {
    try {
      await apiLogout()
    } catch {
      // Server logout failed (e.g. session already expired) — still clear
      // local auth state below so the user is signed out consistently.
    }
    setUser(null)
    window.location.href = '/login'
  }

  return (
    <AuthContext.Provider value={{ user, login, logout, isAuthenticated: !!user, isChecking }}>
      {children}
    </AuthContext.Provider>
  )
}
