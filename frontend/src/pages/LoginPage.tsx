import { useState, useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { login as apiLogin, verifyMfaLogin } from '../lib/api'
import { getErrorDetail } from '../components/ui'
import { useAuth } from '../hooks/useAuth'

const LAST_USER_KEY = 'systemhelm_last_user'

type Step = 'credentials' | 'code'

export default function LoginPage() {
  const [username, setUsername] = useState(() => localStorage.getItem(LAST_USER_KEY) || '')
  const [password, setPassword] = useState('')
  const [step, setStep] = useState<Step>('credentials')
  const [mfaToken, setMfaToken] = useState('')
  const [code, setCode] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const { login } = useAuth()
  const navigate = useNavigate()
  const passRef = useRef<HTMLInputElement>(null)
  const userRef = useRef<HTMLInputElement>(null)
  const codeRef = useRef<HTMLInputElement>(null)

  useEffect(() => { document.title = 'SystemHelm - Login' }, [])

  useEffect(() => {
    if (username) passRef.current?.focus()
    else userRef.current?.focus()
    // Intentionally mount-only: focuses the empty field once based on the restored
    // username. Adding `username` as a dep would steal focus on every keystroke.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (step === 'code') codeRef.current?.focus()
  }, [step])

  const finishLogin = () => {
    localStorage.setItem(LAST_USER_KEY, username)
    login(username)
    navigate('/dashboard', { replace: true })
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const result = await apiLogin(username, password)
      if (result.status === 'mfa_required') {
        // No session cookies exist yet. The pending token lives in state only:
        // persisting it would leave a login artefact in browser storage.
        setMfaToken(result.mfa_token || '')
        setStep('code')
        return
      }
      finishLogin()
    } catch (err: unknown) {
      setError(getErrorDetail(err, 'Invalid credentials'))
    } finally {
      setLoading(false)
    }
  }

  const handleCodeSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      await verifyMfaLogin(mfaToken, code)
      finishLogin()
    } catch (err: unknown) {
      setError(getErrorDetail(err, 'Invalid code'))
    } finally {
      setLoading(false)
    }
  }

  const backToPassword = () => {
    setStep('credentials')
    setMfaToken('')
    setCode('')
    setError('')
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-gray-950 px-4">
      <div className="w-full max-w-md">
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-8 shadow-2xl">
          <h1 className="text-2xl font-bold text-white mb-2">SystemHelm</h1>
          <p className="text-gray-400 mb-6 text-sm">
            {step === 'credentials' ? 'Sign in with your system credentials' : `Second factor for ${username}`}
          </p>
          {step === 'credentials' ? (
            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label htmlFor="username" className="block text-sm font-medium text-gray-300 mb-1">Username</label>
                <input ref={userRef} id="username" type="text" value={username} onChange={(e) => setUsername(e.target.value)}
                  className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent"
                  autoComplete="username" required />
              </div>
              <div>
                <label htmlFor="password" className="block text-sm font-medium text-gray-300 mb-1">Password</label>
                <input ref={passRef} id="password" type="password" value={password} onChange={(e) => setPassword(e.target.value)}
                  className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent"
                  autoComplete="current-password" required />
              </div>
              {error && <p className="text-red-400 text-sm">{error}</p>}
              <button type="submit" disabled={loading}
                className="w-full py-2.5 bg-blue-600 hover:bg-blue-700 disabled:bg-blue-800 disabled:cursor-not-allowed text-white font-medium rounded-lg transition-colors">
                {loading ? 'Signing in...' : 'Sign In'}
              </button>
            </form>
          ) : (
            <form onSubmit={handleCodeSubmit} className="space-y-4">
              <div>
                <label htmlFor="code" className="block text-sm font-medium text-gray-300 mb-1">Authentication code</label>
                <input ref={codeRef} id="code" type="text" value={code} onChange={(e) => setCode(e.target.value)}
                  className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent tracking-widest"
                  autoComplete="one-time-code" inputMode="numeric" maxLength={16} required />
                <p className="text-gray-500 text-xs mt-1">
                  Six digits from your authenticator app, or one of your recovery codes.
                </p>
              </div>
              {error && <p className="text-red-400 text-sm">{error}</p>}
              <button type="submit" disabled={loading}
                className="w-full py-2.5 bg-blue-600 hover:bg-blue-700 disabled:bg-blue-800 disabled:cursor-not-allowed text-white font-medium rounded-lg transition-colors">
                {loading ? 'Verifying...' : 'Verify'}
              </button>
              <button type="button" onClick={backToPassword} disabled={loading}
                className="w-full py-2 text-sm text-gray-400 hover:text-gray-200 transition-colors">
                Back
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  )
}
