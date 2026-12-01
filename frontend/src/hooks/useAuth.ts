import { createContext, useContext } from 'react'

export interface AuthContextType {
  user: string | null
  login: (username: string) => void
  logout: () => Promise<void>
  isAuthenticated: boolean
  isChecking: boolean
}

export const AuthContext = createContext<AuthContextType>({
  user: null,
  login: () => {},
  logout: async () => {},
  isAuthenticated: false,
  isChecking: true,
})

export function useAuth() {
  return useContext(AuthContext)
}
