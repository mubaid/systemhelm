import { useState, useEffect, useCallback } from 'react'
import {
  activateMfa,
  disableMfa,
  getMfaStatus,
  startMfaSetup,
} from '../lib/api'
import type { MfaSetupResponse, MfaStatusResponse } from '../types/api'
import { Alert, getErrorDetail } from './ui'
import { ShieldCheck, ShieldOff, Loader2 } from 'lucide-react'

type Phase = 'idle' | 'scanning' | 'confirming' | 'enabled'

export function MfaCard() {
  const [status, setStatus] = useState<MfaStatusResponse | null>(null)
  const [phase, setPhase] = useState<Phase>('idle')
  const [setup, setSetup] = useState<MfaSetupResponse | null>(null)
  const [recoveryCodes, setRecoveryCodes] = useState<string[]>([])
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')
  const [disableCode, setDisableCode] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const refresh = useCallback(() => {
    getMfaStatus()
      .then(setStatus)
      .catch((err: unknown) => setError(getErrorDetail(err, 'Failed to load two-factor status')))
  }, [])

  useEffect(() => { refresh() }, [refresh])

  const beginSetup = async () => {
    setError('')
    setBusy(true)
    try {
      setSetup(await startMfaSetup())
      setPhase('scanning')
    } catch (err: unknown) {
      setError(getErrorDetail(err, 'Failed to start enrollment'))
    } finally {
      setBusy(false)
    }
  }

  const confirm = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      const result = await activateMfa(code)
      setRecoveryCodes(result.recovery_codes)
      setPhase('enabled')
      setCode('')
      setSetup(null)
      refresh()
    } catch (err: unknown) {
      setError(getErrorDetail(err, 'That code did not match.'))
    } finally {
      setBusy(false)
    }
  }

  const disable = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      await disableMfa(password, disableCode)
      setPassword('')
      setDisableCode('')
      setPhase('idle')
      refresh()
    } catch (err: unknown) {
      setError(getErrorDetail(err, 'Failed to disable two-factor authentication'))
    } finally {
      setBusy(false)
    }
  }

  const cancel = () => {
    setSetup(null)
    setCode('')
    setError('')
    setPhase('idle')
  }

  const enabled = status?.enabled

  return (
    <div className="bg-gray-900 border border-gray-800 rounded-xl p-6">
      <div className="flex items-start gap-4 mb-1">
        <div className={`w-10 h-10 rounded-lg flex items-center justify-center shrink-0 ${enabled ? 'bg-emerald-500/10 text-emerald-500' : 'bg-gray-800 text-gray-500'}`}>
          {enabled ? <ShieldCheck className="w-5 h-5" /> : <ShieldOff className="w-5 h-5" />}
        </div>
        <div className="flex-1 min-w-0">
          <h3 className="text-lg font-medium text-white">Two-Factor Authentication</h3>
          <p className="text-sm text-gray-400">
            {enabled
              ? `Enabled. ${status?.recovery_codes_left} recovery code${status?.recovery_codes_left === 1 ? '' : 's'} remaining.`
              : 'Require a time-based code from your authenticator app after your password.'}
          </p>
        </div>
      </div>

      {error && <div className="mt-4"><Alert variant="error" message={error} onDismiss={() => setError('')} /></div>}

      {phase === 'enabled' && (
        <div className="mt-4 space-y-3">
          <Alert variant="success" message="Two-factor authentication is active. Save these recovery codes now — they are shown only once." />
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
            {recoveryCodes.map((recoveryCode) => (
              <code key={recoveryCode} className="bg-gray-950 border border-gray-800 rounded px-2 py-1.5 text-xs text-gray-300 font-mono text-center">
                {recoveryCode}
              </code>
            ))}
          </div>
          <button onClick={() => setPhase('idle')}
            className="px-4 py-2 bg-gray-800 hover:bg-gray-700 text-white rounded-lg text-sm font-medium transition-colors">
            I have saved these codes
          </button>
        </div>
      )}

      {phase === 'scanning' && setup && (
        <form onSubmit={confirm} className="mt-5 space-y-4">
          <div className="flex flex-col sm:flex-row gap-5">
            <img src={setup.qr_svg} alt="QR code to scan with your authenticator app"
              className="w-40 h-40 bg-white rounded-lg p-2 shrink-0 self-start" />
            <div className="space-y-2 min-w-0">
              <p className="text-sm text-gray-400">Scan this code, or enter the secret manually:</p>
              <code className="block break-all bg-gray-950 border border-gray-800 rounded px-2 py-1.5 text-xs text-gray-300 font-mono">
                {setup.secret}
              </code>
            </div>
          </div>
          <div>
            <label htmlFor="mfa-code" className="block text-sm font-medium text-gray-300 mb-1">Confirm with a code</label>
            <input id="mfa-code" type="text" value={code} onChange={(e) => setCode(e.target.value)}
              className="w-full sm:w-64 px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white tracking-widest focus:outline-none focus:ring-2 focus:ring-indigo-500"
              autoComplete="one-time-code" inputMode="numeric" maxLength={16} required />
          </div>
          <div className="flex gap-2">
            <button type="submit" disabled={busy}
              className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white rounded-lg text-sm font-medium transition-colors">
              Activate
            </button>
            <button type="button" onClick={cancel} disabled={busy}
              className="px-4 py-2 text-sm text-gray-400 hover:text-gray-200 transition-colors">
              Cancel
            </button>
          </div>
        </form>
      )}

      {phase === 'idle' && enabled && (
        <form onSubmit={disable} className="mt-5 space-y-3">
          <div className="flex flex-col sm:flex-row gap-3">
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Password"
              className="w-full sm:w-56 px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
              autoComplete="current-password" required />
            <input type="text" value={disableCode} onChange={(e) => setDisableCode(e.target.value)} placeholder="Current code"
              className="w-full sm:w-40 px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white tracking-widest focus:outline-none focus:ring-2 focus:ring-indigo-500"
              autoComplete="one-time-code" inputMode="numeric" maxLength={16} required />
          </div>
          <button type="submit" disabled={busy}
            className="flex items-center gap-2 px-4 py-2 bg-red-600/90 hover:bg-red-600 disabled:opacity-50 text-white rounded-lg text-sm font-medium transition-colors">
            {busy && <Loader2 className="w-4 h-4 animate-spin" />}
            Disable two-factor
          </button>
        </form>
      )}

      {phase === 'idle' && !enabled && status && (
        <button onClick={beginSetup} disabled={busy}
          className="mt-4 flex items-center gap-2 px-4 py-2 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white rounded-lg text-sm font-medium transition-colors">
          {busy && <Loader2 className="w-4 h-4 animate-spin" />}
          Enable two-factor
        </button>
      )}
    </div>
  )
}
