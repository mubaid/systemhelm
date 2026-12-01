import { useState, useEffect, useCallback } from 'react'
import { getServices, controlService } from '../lib/api'
import type { ServiceInfo } from '../types/api'
import { Play, Square, RotateCw, Search, Loader2, X, CheckCircle2, AlertCircle, Star } from 'lucide-react'

const stateColors: Record<string, string> = {
  active: 'bg-emerald-500/20 text-emerald-400 border-emerald-500/30',
  inactive: 'bg-gray-500/20 text-gray-400 border-gray-500/30',
  failed: 'bg-red-500/20 text-red-400 border-red-500/30',
}

type ActionState = 'start' | 'stop' | 'restart'

const actionLabels: Record<ActionState, { ing: string; ed: string }> = {
  start: { ing: 'Starting', ed: 'started' },
  stop: { ing: 'Stopping', ed: 'stopped' },
  restart: { ing: 'Restarting', ed: 'restarted' },
}

export default function ServicesPage() {
  const [services, setServices] = useState<ServiceInfo[]>([])
  const [favorites, setFavorites] = useState<Set<string>>(() => {
    try {
      const stored = localStorage.getItem('svc_favorites')
      return stored ? new Set(JSON.parse(stored)) : new Set()
    } catch {
      return new Set()
    }
  })
  const [filter, setFilter] = useState('')
  const [loading, setLoading] = useState(true)
  const [actionState, setActionState] = useState<{ name: string; action: ActionState; status: 'pending' | 'loading' | 'success' | 'error'; message?: string } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [confirmAction, setConfirmAction] = useState<{ name: string; action: ActionState } | null>(null)

  const fetchServices = useCallback(async () => {
    try {
      const data = await getServices()
      setServices(data)
      setError(null)
    } catch {
      setError('Failed to load services')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { document.title = 'SystemHelm - Services' }, [])
  useEffect(() => { fetchServices() }, [fetchServices])

  const handleAction = async (name: string, action: ActionState) => {
    setConfirmAction(null)
    setActionState({ name, action, status: 'loading' })
    try {
      const result = await controlService(name, action) as { status?: string; message?: string }
      const serverMessage = typeof result?.message === 'string' && result.message
        ? result.message
        : `${actionLabels[action].ed} ${name} successfully`
      // The control call succeeded — lock in success first. Refreshing the
      // list afterwards must never downgrade this to an error: right after a
      // (self-)restart the backend can be briefly unreachable, and a failed
      // refresh would otherwise surface a false "Failed to restart".
      setActionState({ name, action, status: 'success', message: serverMessage })
      try {
        await fetchServices()
      } catch {
        // Keep the success state; the list will refresh on next load. For a
        // SystemHelm self-restart, retry once after a delay to pick up the
        // post-restart states once the backend is back.
        if (name === 'systemhelm' && action !== 'stop') {
          setTimeout(() => { fetchServices() }, 8000)
        }
      }
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setActionState({ name, action, status: 'error', message: detail || `Failed to ${action} ${name}` })
    }
  }

  const dismissActionState = () => setActionState(null)

  const toggleFavorite = (name: string) => {
    setFavorites((prev) => {
      const next = new Set(prev)
      if (next.has(name)) {
        next.delete(name)
      } else {
        next.add(name)
      }
      localStorage.setItem('svc_favorites', JSON.stringify([...next]))
      return next
    })
  }

  const filtered = services.filter((s) =>
    s.name.toLowerCase().includes(filter.toLowerCase())
    || s.description.toLowerCase().includes(filter.toLowerCase()),
  )
  const sorted = [...filtered].sort((a, b) => {
    const aFav = favorites.has(a.name) ? 0 : 1
    const bFav = favorites.has(b.name) ? 0 : 1
    return aFav - bFav || a.name.localeCompare(b.name)
  })

  if (loading) return <div className="p-6"><div className="animate-pulse h-96 bg-gray-800 rounded-xl" /></div>

  return (
    <div className="p-6 space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <h1 className="text-xl font-semibold text-white">Services</h1>
        <div className="relative">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-500" />
          <input type="text" placeholder="Filter services..." value={filter} onChange={(e) => setFilter(e.target.value)}
            className="pl-9 pr-8 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-blue-500 w-full sm:w-64" />
          {filter && (
            <button onClick={() => setFilter('')} className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-500 hover:text-gray-300" title="Clear filter">
              <X size={14} />
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="bg-red-900/30 border border-red-800 rounded-xl p-3 text-red-400 text-sm flex items-center gap-2">
          <AlertCircle size={16} className="shrink-0" />
          <span>{error}</span>
          <button onClick={() => setError(null)} className="ml-auto text-red-400 hover:text-red-300"><X size={14} /></button>
        </div>
      )}

      {actionState && (
        <div className={`rounded-xl p-3 text-sm flex items-center gap-3 border ${
          actionState.status === 'loading' ? 'bg-blue-900/30 border-blue-800 text-blue-300'
            : actionState.status === 'success' ? 'bg-emerald-900/30 border-emerald-800 text-emerald-300'
              : 'bg-red-900/30 border-red-800 text-red-300'
        }`}>
          {actionState.status === 'loading' && <Loader2 size={16} className="shrink-0 animate-spin" />}
          {actionState.status === 'success' && <CheckCircle2 size={16} className="shrink-0" />}
          {actionState.status === 'error' && <AlertCircle size={16} className="shrink-0" />}
          <span className="flex-1">
            {actionState.status === 'loading'
              ? `${actionLabels[actionState.action].ing} ${actionState.name}...`
              : actionState.message}
          </span>
          {actionState.status !== 'loading' && (
            <button onClick={dismissActionState} className="shrink-0 opacity-60 hover:opacity-100 transition-opacity"><X size={14} /></button>
          )}
        </div>
      )}

      <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-gray-800 text-gray-400">
                <th className="text-left px-4 py-3 font-medium w-8"></th>
                <th className="text-left px-4 py-3 font-medium">Name</th>
                <th className="text-left px-4 py-3 font-medium hidden md:table-cell">Description</th>
                <th className="text-left px-4 py-3 font-medium">State</th>
                <th className="text-right px-4 py-3 font-medium">Actions</th>
              </tr>
            </thead>
            <tbody>
              {sorted.map((svc) => {
                const isFav = favorites.has(svc.name)
                const isLoading = actionState?.status === 'loading' && actionState.name === svc.name
                return (
                  <tr key={svc.name} className={`border-b border-gray-800/50 ${isLoading ? 'bg-blue-900/10' : 'hover:bg-gray-800/30'}`}>
                    <td className="px-4 py-3">
                      <button onClick={() => toggleFavorite(svc.name)}
                        className={`transition-colors ${isFav ? 'text-yellow-400 hover:text-yellow-300' : 'text-gray-600 hover:text-gray-400'}`}
                        title={isFav ? 'Remove from favorites' : 'Add to favorites'}>
                        <Star size={14} fill={isFav ? 'currentColor' : 'none'} />
                      </button>
                    </td>
                    <td className="px-4 py-3 text-white font-mono text-xs">{svc.name}</td>
                    <td className="px-4 py-3 text-gray-400 hidden md:table-cell truncate max-w-xs">{svc.description}</td>
                    <td className="px-4 py-3">
                      <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium border ${stateColors[svc.state] || stateColors.inactive}`}>
                        {svc.state}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex items-center justify-end gap-1">
                        {isLoading ? (
                          <div className="flex items-center gap-1.5 px-2 py-1">
                            <Loader2 size={14} className="animate-spin text-blue-400" />
                            <span className="text-xs text-blue-400">{actionLabels[actionState.action].ing}</span>
                          </div>
                        ) : (
                          <>
                            <button onClick={() => setConfirmAction({ name: svc.name, action: 'start' })} disabled={actionState?.status === 'loading'}
                              className="p-1.5 text-gray-400 hover:text-emerald-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Start"><Play size={14} /></button>
                            <button onClick={() => setConfirmAction({ name: svc.name, action: 'stop' })} disabled={actionState?.status === 'loading'}
                              className="p-1.5 text-gray-400 hover:text-red-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Stop"><Square size={14} /></button>
                            <button onClick={() => setConfirmAction({ name: svc.name, action: 'restart' })} disabled={actionState?.status === 'loading'}
                              className="p-1.5 text-gray-400 hover:text-blue-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Restart"><RotateCw size={14} /></button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>
      {confirmAction && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setConfirmAction(null)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-sm w-full" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-semibold text-white mb-2">Confirm Action</h3>
            <p className="text-gray-400 text-sm mb-4">{confirmAction.action} the <code className="text-white bg-gray-800 px-1.5 py-0.5 rounded">{confirmAction.name}</code> service?</p>
            <div className="flex gap-3 justify-end">
              <button onClick={() => setConfirmAction(null)} className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">Cancel</button>
              <button onClick={() => handleAction(confirmAction.name, confirmAction.action)}
                className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 text-white rounded-lg transition-colors">Confirm</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
