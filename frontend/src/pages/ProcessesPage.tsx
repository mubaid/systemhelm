import { useState, useEffect, useCallback } from 'react'
import { getProcesses, killProcess } from '../lib/api'
import type { ProcessInfo } from '../types/api'
import { Search, RefreshCw, XCircle, X } from 'lucide-react'

export default function ProcessesPage() {
  const [processes, setProcesses] = useState<ProcessInfo[]>([])
  const [filter, setFilter] = useState('')
  const [loading, setLoading] = useState(true)
  const [actionLoading, setActionLoading] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [confirmPid, setConfirmPid] = useState<{ pid: number; createTime: number } | null>(null)

  const fetchProcesses = useCallback(async () => {
    setLoading(true)
    try {
      const data = await getProcesses()
      setProcesses(data)
      setError(null)
    } catch {
      setError('Failed to load processes')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { document.title = 'SystemHelm - Processes' }, [])
  useEffect(() => { fetchProcesses() }, [fetchProcesses])

  const handleKill = async (pid: number, createTime: number) => {
    setActionLoading(pid)
    try {
      await killProcess(pid, createTime)
      await fetchProcesses()
    } catch {
      setError(`Failed to kill process ${pid}`)
    } finally {
      setActionLoading(null)
      setConfirmPid(null)
    }
  }

  const filtered = processes.filter((p) => p.command.toLowerCase().includes(filter.toLowerCase()) || p.user.toLowerCase().includes(filter.toLowerCase()))

  if (loading) return <div className="p-6"><div className="animate-pulse h-96 bg-gray-800 rounded-xl" /></div>

  return (
    <div className="p-6 space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <h1 className="text-xl font-semibold text-white">Processes</h1>
        <div className="flex items-center gap-3">
          <button onClick={fetchProcesses} className="p-2 text-gray-400 hover:text-white hover:bg-gray-800 rounded-lg transition-colors" title="Refresh"><RefreshCw size={16} /></button>
          <div className="relative">
            <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-500" />
            <input type="text" placeholder="Filter..." value={filter} onChange={(e) => setFilter(e.target.value)}
              className="pl-9 pr-8 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-blue-500 w-full sm:w-56" />
            {filter && (
              <button onClick={() => setFilter('')} className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-500 hover:text-gray-300" title="Clear filter">
                <X size={14} />
              </button>
            )}
          </div>
        </div>
      </div>
      {error && <div className="bg-red-900/30 border border-red-800 rounded-xl p-3 text-red-400 text-sm">{error}</div>}
      <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-gray-800 text-gray-400">
                <th className="text-left px-4 py-3 font-medium">PID</th>
                <th className="text-left px-4 py-3 font-medium">User</th>
                <th className="text-right px-4 py-3 font-medium">CPU%</th>
                <th className="text-right px-4 py-3 font-medium">MEM%</th>
                <th className="text-left px-4 py-3 font-medium hidden sm:table-cell">Command</th>
                <th className="text-right px-4 py-3 font-medium">Action</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((proc) => (
                <tr key={proc.pid} className="border-b border-gray-800/50 hover:bg-gray-800/30">
                  <td className="px-4 py-2.5 text-white font-mono text-xs">{proc.pid}</td>
                  <td className="px-4 py-2.5 text-gray-400 text-xs">{proc.user}</td>
                  <td className="px-4 py-2.5 text-right text-white font-mono text-xs">{proc.cpu_percent.toFixed(1)}</td>
                  <td className="px-4 py-2.5 text-right text-white font-mono text-xs">{proc.memory_percent.toFixed(1)}</td>
                  <td className="px-4 py-2.5 text-gray-300 font-mono text-xs hidden sm:table-cell truncate max-w-md">{proc.command}</td>
                  <td className="px-4 py-2.5 text-right">
                    <button onClick={() => setConfirmPid({ pid: proc.pid, createTime: proc.create_time })} disabled={actionLoading === proc.pid}
                      className="p-1.5 text-gray-400 hover:text-red-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Kill"><XCircle size={14} /></button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      {confirmPid != null && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setConfirmPid(null)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-sm w-full" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-semibold text-white mb-2">Kill Process</h3>
            <p className="text-gray-400 text-sm mb-4">Send SIGTERM to process <code className="text-white bg-gray-800 px-1.5 py-0.5 rounded">{confirmPid.pid}</code>?</p>
            <div className="flex gap-3 justify-end">
              <button onClick={() => setConfirmPid(null)} className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">Cancel</button>
              <button onClick={() => handleKill(confirmPid.pid, confirmPid.createTime)}
                className="px-4 py-2 text-sm bg-red-600 hover:bg-red-700 text-white rounded-lg transition-colors">Kill</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
