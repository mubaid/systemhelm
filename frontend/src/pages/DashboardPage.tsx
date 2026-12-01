import { useState, useEffect, useRef } from 'react'
import { getSystemInfo, getDiskIO, shutdown as apiShutdown, reboot as apiReboot, streamSystemStats } from '../lib/api'
import type { SystemStatsResponse, SystemInfo, DiskIOResponse } from '../types/api'
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from 'recharts'
import { Cpu, Thermometer, HardDrive, MemoryStick as Memory, Power, RotateCcw, AlertTriangle, Loader2, X, Clock, WifiOff, Monitor, Disc, Upload, Download } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

interface DataPoint {
  time: string
  cpu: number
  ram: number
}

function formatBytes(bytes: number): string {
  if (bytes === 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  const i = Math.floor(Math.log(bytes) / Math.log(1024))
  return `${(bytes / Math.pow(1024, i)).toFixed(1)} ${units[i]}`
}

function formatUptime(seconds: number): string {
  const d = Math.floor(seconds / 86400)
  const h = Math.floor((seconds % 86400) / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const parts = []
  if (d > 0) parts.push(`${d}d`)
  if (h > 0) parts.push(`${h}h`)
  parts.push(`${m}m`)
  return parts.join(' ')
}

function StatCard({ icon: Icon, label, value, max, color }: { icon: LucideIcon, label: string, value: number | string, max?: number, color: string }) {
  const pct = max !== undefined ? Math.min((Number(value) / max) * 100, 100) : 0
  return (
    <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
      <div className="flex items-center gap-2 mb-3">
        <Icon size={18} className="text-gray-400" />
        <span className="text-sm text-gray-400">{label}</span>
      </div>
      <div className="text-2xl font-bold text-white mb-2">{typeof value === 'number' ? `${value.toFixed(1)}%` : value}</div>
      {max !== undefined && (
        <div className="w-full bg-gray-800 rounded-full h-2">
          <div className="h-2 rounded-full transition-all" style={{ width: `${pct}%`, backgroundColor: color }} />
        </div>
      )}
    </div>
  )
}

export default function DashboardPage() {
  const [stats, setStats] = useState<SystemStatsResponse | null>(null)
  const [info, setInfo] = useState<SystemInfo | null>(null)
  const [diskIO, setDiskIO] = useState<DiskIOResponse | null>(null)
  const [history, setHistory] = useState<DataPoint[]>([])
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [powerAction, setPowerAction] = useState<'shutdown' | 'reboot' | null>(null)
  const [powerLoading, setPowerLoading] = useState(false)
  const [powerError, setPowerError] = useState<string | null>(null)
  const esRef = useRef<EventSource | null>(null)
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => { document.title = 'SystemHelm' }, [])

  useEffect(() => {
    getSystemInfo().then(setInfo).catch(() => {})
    getDiskIO().then(setDiskIO).catch(() => {})

    const ioInterval = setInterval(() => {
      getDiskIO().then(setDiskIO).catch(() => {})
    }, 5000)

    return () => clearInterval(ioInterval)
  }, [])

  useEffect(() => {
    let cancelled = false
    const connect = () => {
      if (cancelled) return
      streamSystemStats().then((es) => {
        if (cancelled) {
          es.close()
          return
        }
        esRef.current = es

        es.onmessage = (event) => {
          try {
            const data: SystemStatsResponse = JSON.parse(event.data)
            setStats(data)
            setError(null)
            setLoading(false)
            setHistory((prev) => {
              const point: DataPoint = { time: new Date().toLocaleTimeString(), cpu: data.cpu_percent, ram: data.ram_percent }
              const updated = [...prev, point]
              return updated.slice(-30)
            })
          } catch {
            setError('Failed to parse stream data')
          }
        }

        es.onerror = () => {
          es.close()
          if (esRef.current === es) esRef.current = null
          setError('Connection lost, reconnecting...')
          reconnectTimerRef.current = setTimeout(connect, 3000)
        }
      }).catch(() => {
        if (!cancelled) {
          setError('Session expired — stats stream needs a fresh login')
          setLoading(false)
        }
      })
    }

    connect()

    const handler = () => {
      if (document.hidden) {
        esRef.current?.close()
        esRef.current = null
        if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current)
      } else {
        connect()
      }
    }
    document.addEventListener('visibilitychange', handler)

    return () => {
      cancelled = true
      esRef.current?.close()
      esRef.current = null
      if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current)
      document.removeEventListener('visibilitychange', handler)
    }
  }, [])

  const handlePowerAction = async (action: 'shutdown' | 'reboot') => {
    setPowerAction(null)
    setPowerLoading(true)
    setPowerError(null)
    try {
      await (action === 'shutdown' ? apiShutdown() : apiReboot())
    } catch {
      setPowerError(`Failed to ${action} the system`)
    } finally {
      setPowerLoading(false)
    }
  }

  if (loading) return <div className="p-6"><div className="animate-pulse space-y-4"><div className="h-32 bg-gray-800 rounded-xl" /><div className="h-64 bg-gray-800 rounded-xl" /></div></div>
  if (error) return <div className="p-6 space-y-4"><div className="bg-amber-900/30 border border-amber-800 rounded-xl p-4 text-amber-400 flex items-center gap-3"><WifiOff size={18} className="shrink-0 animate-pulse" /><div><div className="font-medium">{error}</div><div className="text-sm opacity-75">Attempting to reconnect...</div></div></div></div>

  return (
    <div className="p-6 space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
        <h1 className="text-xl font-semibold text-white">Dashboard</h1>
        {info && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-gray-500">
            <span className="flex items-center gap-1"><Monitor size={12} />{info.hostname}</span>
            <span className="flex items-center gap-1"><Cpu size={12} />{info.cpu_model}{info.cpu_cores > 0 ? ` (${info.cpu_cores}C)` : ''}</span>
            <span className="hidden sm:inline">{info.os_version}</span>
            <span className="sm:hidden">{info.os_name}</span>
            <span className="font-mono bg-gray-800 px-1.5 py-0.5 rounded text-gray-400">{info.arch}</span>
          </div>
        )}
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
        <StatCard icon={Cpu} label="CPU" value={stats!.cpu_percent} max={100} color="#3b82f6" />
        <StatCard icon={Memory} label="RAM" value={stats!.ram_percent} max={100} color="#10b981" />
        <StatCard icon={HardDrive} label="Swap" value={stats!.swap_percent} max={100} color="#f59e0b" />
        <StatCard icon={HardDrive} label="Disk" value={stats!.disk_percent} max={100} color="#8b5cf6" />
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
          <div className="flex items-center gap-2 mb-3">
            <Clock size={18} className="text-gray-400" />
            <span className="text-sm text-gray-400">Uptime</span>
          </div>
          <div className="text-2xl font-bold text-white">{formatUptime(stats!.uptime_seconds)}</div>
        </div>
      </div>
      {stats!.cpu_temp != null && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <StatCard icon={Thermometer} label="CPU Temp" value={`${stats!.cpu_temp.toFixed(1)}°C`} color="#ef4444" />
        </div>
      )}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
          <h2 className="text-sm font-medium text-gray-300 mb-4">CPU Usage</h2>
          <ResponsiveContainer width="100%" height={240}>
            <LineChart data={history}>
              <CartesianGrid strokeDasharray="3 3" stroke="#374151" />
              <XAxis dataKey="time" tick={{ fontSize: 11, fill: '#9ca3af' }} />
              <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: '#9ca3af' }} />
              <Tooltip contentStyle={{ backgroundColor: '#1f2937', border: '1px solid #374151', borderRadius: '8px' }} labelStyle={{ color: '#9ca3af' }} />
              <Line type="monotone" dataKey="cpu" stroke="#3b82f6" strokeWidth={2} dot={false} name="CPU %" />
            </LineChart>
          </ResponsiveContainer>
        </div>
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
          <h2 className="text-sm font-medium text-gray-300 mb-4">RAM Usage</h2>
          <ResponsiveContainer width="100%" height={240}>
            <LineChart data={history}>
              <CartesianGrid strokeDasharray="3 3" stroke="#374151" />
              <XAxis dataKey="time" tick={{ fontSize: 11, fill: '#9ca3af' }} />
              <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: '#9ca3af' }} />
              <Tooltip contentStyle={{ backgroundColor: '#1f2937', border: '1px solid #374151', borderRadius: '8px' }} labelStyle={{ color: '#9ca3af' }} />
              <Line type="monotone" dataKey="ram" stroke="#10b981" strokeWidth={2} dot={false} name="RAM %" />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-sm text-gray-400">
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
          <span className="block text-gray-500">RAM</span>
          <span className="text-white font-medium">{formatBytes(stats!.ram_used)} / {formatBytes(stats!.ram_total)}</span>
        </div>
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
          <span className="block text-gray-500">Swap</span>
          <span className="text-white font-medium">{formatBytes(stats!.swap_used)} / {formatBytes(stats!.swap_total)}</span>
        </div>
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
          <span className="block text-gray-500">Disk</span>
          <span className="text-white font-medium">{formatBytes(stats!.disk_used)} / {formatBytes(stats!.disk_total)}</span>
        </div>
      </div>

      {/* Disk I/O */}
      {diskIO && (
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
          <h2 className="text-sm font-medium text-gray-300 mb-4 flex items-center gap-2">
            <Disc size={16} className="text-gray-400" />
            Disk I/O
          </h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-4">
            <div className="bg-gray-950/50 border border-gray-800/50 rounded-lg p-4">
              <div className="flex items-center gap-2 text-gray-400 text-xs mb-1">
                <Download size={14} className="text-blue-400" />
                Total Read
              </div>
              <div className="text-xl font-bold text-white">{formatBytes(diskIO.total_read_bytes)}</div>
            </div>
            <div className="bg-gray-950/50 border border-gray-800/50 rounded-lg p-4">
              <div className="flex items-center gap-2 text-gray-400 text-xs mb-1">
                <Upload size={14} className="text-amber-400" />
                Total Write
              </div>
              <div className="text-xl font-bold text-white">{formatBytes(diskIO.total_write_bytes)}</div>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-gray-500 text-xs uppercase tracking-wider border-b border-gray-800">
                  <th className="text-left pb-2 pr-4">Device</th>
                  <th className="text-right pb-2 pr-4">Read</th>
                  <th className="text-right pb-2 pr-4">Write</th>
                  <th className="text-right pb-2 pr-4 hidden sm:table-cell">R/s</th>
                  <th className="text-right pb-2 pr-4 hidden sm:table-cell">W/s</th>
                  <th className="text-right pb-2 hidden md:table-cell">Busy</th>
                </tr>
              </thead>
              <tbody>
                {diskIO.devices.slice(0, 8).map((dev) => (
                  <tr key={dev.device} className="border-b border-gray-800/30">
                    <td className="py-2 pr-4 text-white font-mono text-xs">{dev.device}</td>
                    <td className="py-2 pr-4 text-right text-blue-400 font-mono text-xs">{formatBytes(dev.read_bytes)}</td>
                    <td className="py-2 pr-4 text-right text-amber-400 font-mono text-xs">{formatBytes(dev.write_bytes)}</td>
                    <td className="py-2 pr-4 text-right text-gray-400 font-mono text-xs hidden sm:table-cell">{dev.read_count.toLocaleString()}</td>
                    <td className="py-2 pr-4 text-right text-gray-400 font-mono text-xs hidden sm:table-cell">{dev.write_count.toLocaleString()}</td>
                    <td className="py-2 text-right text-gray-500 font-mono text-xs hidden md:table-cell">{dev.busy_time_ms}ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Power Controls */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
        <h2 className="text-sm font-medium text-gray-300 mb-4 flex items-center gap-2">
          <Power size={16} className="text-gray-400" />
          Power Controls
        </h2>
        {powerError && (
          <div className="mb-4 bg-red-900/30 border border-red-800 rounded-lg p-3 text-red-400 text-sm flex items-center gap-2">
            <AlertTriangle size={14} className="shrink-0" />
            <span>{powerError}</span>
            <button onClick={() => setPowerError(null)} className="ml-auto text-red-400 hover:text-red-300"><X size={14} /></button>
          </div>
        )}
        <div className="flex flex-wrap gap-3">
          <button onClick={() => setPowerAction('shutdown')} disabled={powerLoading}
            className="flex items-center gap-2 px-4 py-2.5 bg-red-900/40 border border-red-800 hover:bg-red-900/60 text-red-300 hover:text-red-200 rounded-lg transition-colors text-sm font-medium disabled:opacity-50 disabled:cursor-not-allowed">
            <Power size={16} />
            Shutdown
          </button>
          <button onClick={() => setPowerAction('reboot')} disabled={powerLoading}
            className="flex items-center gap-2 px-4 py-2.5 bg-amber-900/40 border border-amber-800 hover:bg-amber-900/60 text-amber-300 hover:text-amber-200 rounded-lg transition-colors text-sm font-medium disabled:opacity-50 disabled:cursor-not-allowed">
            <RotateCcw size={16} />
            Reboot
          </button>
        </div>
        {powerLoading && (
          <div className="mt-3 flex items-center gap-2 text-sm text-blue-400">
            <Loader2 size={14} className="animate-spin" />
            Processing power action...
          </div>
        )}
      </div>

      {/* Power Confirmation Modal */}
      {powerAction && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setPowerAction(null)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-sm w-full" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center gap-3 mb-4">
              <div className="p-2 bg-red-900/50 rounded-lg">
                {powerAction === 'shutdown' ? <Power size={20} className="text-red-400" /> : <RotateCcw size={20} className="text-amber-400" />}
              </div>
              <div>
                <h3 className="text-lg font-semibold text-white">
                  {powerAction === 'shutdown' ? 'Shutdown System' : 'Reboot System'}
                </h3>
                <p className="text-gray-400 text-xs">This action requires root-level system privileges</p>
              </div>
            </div>
            <p className="text-gray-300 text-sm mb-6">
              Are you sure you want to <span className="font-medium text-white">{powerAction}</span> this machine?
              {powerAction === 'shutdown' ? ' All running processes will be terminated.' : ' All running services will be restarted.'}
            </p>
            <div className="flex gap-3 justify-end">
              <button onClick={() => setPowerAction(null)} disabled={powerLoading}
                className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors disabled:opacity-50">
                Cancel
              </button>
              <button onClick={() => handlePowerAction(powerAction)} disabled={powerLoading}
                className={`px-4 py-2 text-sm rounded-lg font-medium transition-colors flex items-center gap-2 ${
                  powerAction === 'shutdown'
                    ? 'bg-red-600 hover:bg-red-700 text-white'
                    : 'bg-amber-600 hover:bg-amber-700 text-white'
                } disabled:opacity-50`}>
                {powerLoading && <Loader2 size={14} className="animate-spin" />}
                {powerAction === 'shutdown' ? 'Shutdown' : 'Reboot'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
