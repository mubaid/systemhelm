import { useState, useEffect, useCallback, useRef } from 'react'
import { api, streamLogs } from '../lib/api'
import type { LogEntry } from '../types/api'
import { Filter, Pause, Loader2, X, CheckCircle2, AlertCircle, Activity, Search } from 'lucide-react'

const PRIORITY_COLORS: Record<string, string> = {
  emerg: 'text-red-400',
  alert: 'text-red-400',
  crit: 'text-red-400',
  err: 'text-red-400',
  warning: 'text-yellow-400',
  notice: 'text-blue-400',
  info: 'text-gray-400',
  debug: 'text-gray-600',
}

const PRIORITIES = ['emerg', 'alert', 'crit', 'err', 'warning', 'notice', 'info', 'debug']

export default function LogsPage() {
  const [logs, setLogs] = useState<LogEntry[]>([])
  const [units, setUnits] = useState<string[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [fetchLoading, setFetchLoading] = useState(false)
  const [liveTail, setLiveTail] = useState(false)
  
  const [filters, setFilters] = useState({
    unit: '',
    priority: '',
    search: '',
    lines: 100,
  })

  const eventSourceRef = useRef<EventSource | null>(null)
  const tableRef = useRef<HTMLDivElement>(null)
  const isNearBottomRef = useRef(true)

  const fetchLogs = useCallback(async () => {
    setFetchLoading(true)
    try {
      const params = new URLSearchParams()
      if (filters.unit) params.append('unit', filters.unit)
      if (filters.priority) params.append('priority', filters.priority)
      if (filters.search) params.append('search', filters.search)
      params.append('lines', String(filters.lines))

      const response = await fetch(`/api/logs?${params.toString()}`, {
        credentials: 'include',
      })
      if (!response.ok) throw new Error('Failed to fetch logs')
      const data: LogEntry[] = await response.json()
      setLogs(data)
      setError(null)
    } catch {
      setError('Failed to load logs')
    } finally {
      setFetchLoading(false)
      setLoading(false)
    }
  }, [filters.unit, filters.priority, filters.search, filters.lines])

  const fetchUnits = useCallback(async () => {
    const data: string[] = await api.get('/logs/units').then((r) => r.data)
    setUnits(data)
  }, [])

  useEffect(() => { document.title = 'SystemHelm - Logs' }, [])
  useEffect(() => { fetchLogs() }, [fetchLogs])
  useEffect(() => { fetchUnits() }, [fetchUnits])

  useEffect(() => {
    if (!liveTail) {
      if (eventSourceRef.current) {
        eventSourceRef.current.close()
        eventSourceRef.current = null
      }
      return
    }

    const params = new URLSearchParams()
    if (filters.unit) params.append('unit', filters.unit)
    if (filters.priority) params.append('priority', filters.priority)
    if (filters.search) params.append('search', filters.search)
    params.append('lines', String(filters.lines))

    let cancelled = false
    streamLogs(params).then((eventSource) => {
      if (cancelled) {
        eventSource.close()
        return
      }
      eventSourceRef.current = eventSource

      eventSource.onmessage = (event) => {
        const newLog: LogEntry = JSON.parse(event.data)
        setLogs((prev) => [...prev, newLog])
      }

      eventSource.onerror = () => {
        setError('Live tail connection lost')
        setLiveTail(false)
        eventSource.close()
      }
    }).catch(() => {
      if (!cancelled) {
        setError('Session expired — live tail needs a fresh login')
        setLiveTail(false)
      }
    })

    return () => {
      cancelled = true
      eventSourceRef.current?.close()
      eventSourceRef.current = null
    }
  }, [liveTail, filters.unit, filters.priority, filters.search, filters.lines])

  useEffect(() => {
    if (!isNearBottomRef.current) return
    if (tableRef.current) {
      tableRef.current.scrollTop = tableRef.current.scrollHeight
    }
  }, [logs])

  const handleScroll = () => {
    if (!tableRef.current) return
    const { scrollTop, scrollHeight, clientHeight } = tableRef.current
    isNearBottomRef.current = scrollHeight - scrollTop - clientHeight < 100
  }

  const dismissMsg = () => { setError(null); setSuccess(null) }

  if (loading) return <div className="p-6"><div className="animate-pulse h-96 bg-gray-800 rounded-xl" /></div>

  return (
    <div className="p-6 space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <h1 className="text-xl font-semibold text-white">System Logs</h1>
        <div className="flex items-center gap-2">
          {liveTail && (
            <span className="flex items-center gap-2 text-sm text-emerald-400">
              <span className="relative flex size-2">
                <span className="absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75 animate-ping" />
                <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-400" />
              </span>
              Live
            </span>
          )}
        </div>
      </div>

      {error && <div className="bg-red-900/30 border border-red-800 rounded-xl p-3 text-red-400 text-sm flex items-center gap-2"><AlertCircle size={14} className="shrink-0" /><span>{error}</span><button onClick={dismissMsg} className="ml-auto text-red-400 hover:text-red-300"><X size={14} /></button></div>}
      {success && <div className="bg-emerald-900/30 border border-emerald-800 rounded-xl p-3 text-emerald-400 text-sm flex items-center gap-2"><CheckCircle2 size={14} className="shrink-0" /><span>{success}</span><button onClick={dismissMsg} className="ml-auto text-emerald-400 hover:text-emerald-300"><X size={14} /></button></div>}

      <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="flex-1 min-w-[150px]">
            <label className="block text-xs text-gray-400 mb-1 flex items-center gap-1"><Filter size={12} /> Unit</label>
            <div className="relative">
              <input
                type="text"
                value={filters.unit}
                onChange={(e) => setFilters({ ...filters, unit: e.target.value })}
                placeholder="e.g., sshd"
                list="units-list"
                className="w-full px-3 pr-8 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
              {filters.unit && (
                <button onClick={() => setFilters({ ...filters, unit: '' })} className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-500 hover:text-gray-300" title="Clear">
                  <X size={14} />
                </button>
              )}
            </div>
            <datalist id="units-list">
              {units.map((u) => <option key={u} value={u} />)}
            </datalist>
          </div>

          <div className="min-w-[140px]">
            <label className="block text-xs text-gray-400 mb-1">Priority</label>
            <select
              value={filters.priority}
              onChange={(e) => setFilters({ ...filters, priority: e.target.value })}
              className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              <option value="">All</option>
              {PRIORITIES.map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
          </div>

          <div className="flex-1 min-w-[200px]">
            <label className="block text-xs text-gray-400 mb-1 flex items-center gap-1"><Search size={12} /> Search</label>
            <div className="relative">
              <input
                type="text"
                value={filters.search}
                onChange={(e) => setFilters({ ...filters, search: e.target.value })}
                placeholder="Search in message..."
                className="w-full px-3 pr-8 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
              {filters.search && (
                <button onClick={() => setFilters({ ...filters, search: '' })} className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-500 hover:text-gray-300" title="Clear search">
                  <X size={14} />
                </button>
              )}
            </div>
          </div>

          <div className="w-24">
            <label className="block text-xs text-gray-400 mb-1">Lines</label>
            <input
              type="number"
              value={filters.lines}
              onChange={(e) => setFilters({ ...filters, lines: Math.max(1, parseInt(e.target.value) || 100) })}
              min={1}
              max={10000}
              className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>

          <button
            onClick={fetchLogs}
            disabled={fetchLoading}
            className="px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50"
          >
            {fetchLoading ? <Loader2 size={14} className="animate-spin" /> : <Filter size={14} />}
            Fetch Logs
          </button>

          <button
            onClick={() => setLiveTail(!liveTail)}
            disabled={fetchLoading}
            className={`px-4 py-2 text-sm font-medium rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50 ${liveTail ? 'bg-emerald-600 hover:bg-emerald-700 text-white' : 'bg-gray-700 hover:bg-gray-600 text-white'}`}
          >
            {liveTail ? <Pause size={14} /> : <Activity size={14} />}
            {liveTail ? 'Stop Tail' : 'Live Tail'}
          </button>
        </div>
      </div>

      {logs.length === 0 ? (
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-8 text-center text-gray-400">
          <p className="text-lg mb-2">No logs found</p>
          <p className="text-sm">Adjust your filters or try fetching logs again</p>
        </div>
      ) : (
        <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
          <div ref={tableRef} onScroll={handleScroll} className="overflow-x-auto max-h-[500px] overflow-y-auto">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-gray-900 z-10">
                <tr className="border-b border-gray-800 text-gray-400">
                  <th className="text-left px-3 py-3 font-medium w-40">Timestamp</th>
                  <th className="text-left px-3 py-3 font-medium w-40">Unit</th>
                  <th className="text-left px-3 py-3 font-medium w-24">Priority</th>
                  <th className="text-left px-3 py-3 font-medium">Message</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((log, idx) => (
                  <tr key={`${log.timestamp}-${log.unit}-${idx}`} className="border-b border-gray-800/50 hover:bg-gray-800/30">
                    <td className="px-3 py-2 font-mono text-xs text-gray-500 whitespace-nowrap">
                      {log.timestamp.replace('Z', '').replace('T', ' ')}
                    </td>
                    <td className="px-3 py-2 font-mono text-xs text-blue-300 whitespace-nowrap">
                      {log.unit}
                    </td>
                    <td className={`px-3 py-2 font-mono text-xs uppercase whitespace-nowrap ${PRIORITY_COLORS[log.priority] || 'text-gray-400'}`}>
                      {log.priority}
                    </td>
                    <td className="px-3 py-2 font-mono text-xs text-gray-300 break-all">
                      {log.message}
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