import { useState, useEffect, useCallback } from 'react'
import { api } from '../lib/api'
import { ToggleLeft, ToggleRight, Zap, Loader2, X, CheckCircle2, AlertCircle, RefreshCw } from 'lucide-react'

interface TimerInfo {
  unit: string
  description: string
  active: boolean
  triggered: boolean
  next_trigger: string
  last_trigger: string
}

export default function TimersPage() {
  const [timers, setTimers] = useState<TimerInfo[]>([])
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [actionLoading, setActionLoading] = useState<string | null>(null)

  const fetchTimers = useCallback(async () => {
    try {
      const data = await api.get<TimerInfo[]>('/timers').then((r) => r.data)
      setTimers(data)
      setError(null)
    } catch {
      setError('Failed to load timers')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { document.title = 'SystemHelm - Timers' }, [])
  useEffect(() => { fetchTimers() }, [fetchTimers])

  const handleRefresh = async () => {
    setRefreshing(true)
    await fetchTimers()
    setRefreshing(false)
  }

  const handleToggle = async (unit: string, currentlyActive: boolean) => {
    setActionLoading(unit)
    try {
      if (currentlyActive) {
        await api.post(`/timers/${unit}/disable`)
        setSuccess(`Timer disabled`)
      } else {
        await api.post(`/timers/${unit}/enable`)
        setSuccess(`Timer enabled`)
      }
      await fetchTimers()
    } catch (e: unknown) {
      const msg = e instanceof Error && (e as { response?: { data?: { detail?: string } } }).response?.data?.detail
      setError(msg || `Failed to ${currentlyActive ? 'disable' : 'enable'} timer`)
    } finally {
      setActionLoading(null)
    }
  }

  const handleTrigger = async (unit: string) => {
    setActionLoading(`trigger-${unit}`)
    try {
      await api.post(`/timers/${unit}/trigger`)
      setSuccess('Timer triggered')
      await fetchTimers()
    } catch (e: unknown) {
      const msg = e instanceof Error && (e as { response?: { data?: { detail?: string } } }).response?.data?.detail
      setError(msg || 'Failed to trigger timer')
    } finally {
      setActionLoading(null)
    }
  }

  const dismissMsg = () => { setError(null); setSuccess(null) }

  if (loading) return <div className="p-6"><div className="animate-pulse h-96 bg-gray-800 rounded-xl" /></div>

  return (
    <div className="p-6 space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <h1 className="text-xl font-semibold text-white">Systemd Timers</h1>
        <button onClick={handleRefresh} disabled={refreshing}
          className="flex items-center gap-2 px-4 py-2 bg-gray-700 hover:bg-gray-600 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-50">
          <RefreshCw size={14} className={refreshing ? 'animate-spin' : ''} /> Refresh
        </button>
      </div>

      {error && <div className="bg-red-900/30 border border-red-800 rounded-xl p-3 text-red-400 text-sm flex items-center gap-2"><AlertCircle size={14} className="shrink-0" /><span>{error}</span><button onClick={dismissMsg} className="ml-auto text-red-400 hover:text-red-300"><X size={14} /></button></div>}
      {success && <div className="bg-emerald-900/30 border border-emerald-800 rounded-xl p-3 text-emerald-400 text-sm flex items-center gap-2"><CheckCircle2 size={14} className="shrink-0" /><span>{success}</span><button onClick={dismissMsg} className="ml-auto text-emerald-400 hover:text-emerald-300"><X size={14} /></button></div>}

      {timers.length === 0 ? (
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-8 text-center text-gray-400">
          <p className="text-lg">No timers found</p>
        </div>
      ) : (
        <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-800 text-gray-400">
                  <th className="text-left px-3 py-3 font-medium">Timer Unit</th>
                  <th className="text-left px-3 py-3 font-medium">Description</th>
                  <th className="text-left px-3 py-3 font-medium w-20">Active</th>
                  <th className="text-left px-3 py-3 font-medium">Next Trigger</th>
                  <th className="text-left px-3 py-3 font-medium">Last Trigger</th>
                  <th className="text-right px-3 py-3 font-medium w-32">Actions</th>
                </tr>
              </thead>
              <tbody>
                {timers.map((timer) => (
                  <tr key={timer.unit} className="border-b border-gray-800/50 hover:bg-gray-800/30">
                    <td className="px-3 py-3">
                      <code className="text-xs bg-gray-800 px-2 py-1 rounded font-mono text-amber-300 block max-w-xs truncate" title={timer.unit}>
                        {timer.unit}
                      </code>
                    </td>
                    <td className="px-3 py-3">
                      <span className="text-gray-400 text-xs truncate block max-w-xs" title={timer.description}>
                        {timer.description || '—'}
                      </span>
                    </td>
                    <td className="px-3 py-3">
                      <span className={`inline-flex items-center gap-1.5 ${timer.active ? 'text-emerald-400' : 'text-gray-500'}`}>
                        <span className={`w-2 h-2 rounded-full ${timer.active ? 'bg-emerald-400' : 'bg-gray-500'}`} />
                        {timer.active ? 'Active' : 'Inactive'}
                      </span>
                    </td>
                    <td className="px-3 py-3 text-gray-400 text-xs">
                      {timer.next_trigger || '—'}
                    </td>
                    <td className="px-3 py-3 text-gray-400 text-xs">
                      {timer.last_trigger || '—'}
                    </td>
                    <td className="px-3 py-3 text-right">
                      <div className="flex items-center justify-end gap-1">
                        <button onClick={() => handleToggle(timer.unit, timer.active)} disabled={!!actionLoading}
                          className={`p-1.5 rounded transition-colors disabled:opacity-50 ${timer.active ? 'text-gray-400 hover:text-red-400 hover:bg-gray-800' : 'text-gray-500 hover:text-emerald-400 hover:bg-gray-800'}`}
                          title={timer.active ? 'Disable' : 'Enable'}>
                          {actionLoading === timer.unit ? <Loader2 size={16} className="animate-spin" /> : timer.active ? <ToggleRight size={16} /> : <ToggleLeft size={16} />}
                        </button>
                        <button onClick={() => handleTrigger(timer.unit)} disabled={!!actionLoading}
                          className="p-1.5 text-gray-400 hover:text-amber-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50"
                          title="Trigger Now">
                          {actionLoading === `trigger-${timer.unit}` ? <Loader2 size={16} className="animate-spin" /> : <Zap size={16} />}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}