import { useState, useEffect, useCallback } from 'react'
import { getApps, uninstallApp } from '../lib/api'
import type { AppInfo } from '../types/api'
import { Search, Trash2, Loader2, X, CheckCircle2, AlertCircle, Package } from 'lucide-react'

function formatSize(bytes: number): string {
  if (bytes === 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  const i = Math.floor(Math.log(bytes) / Math.log(1024))
  const val = bytes / Math.pow(1024, i)
  return `${val.toFixed(i === 0 ? 0 : 1)} ${units[i]}`
}

export default function AppsPage() {
  const [apps, setApps] = useState<AppInfo[]>([])
  const [filter, setFilter] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [uninstalling, setUninstalling] = useState<string | null>(null)
  const [confirmUninstall, setConfirmUninstall] = useState<string | null>(null)
  const [sortCol, setSortCol] = useState<'name' | 'size_bytes'>('name')
  const [sortAsc, setSortAsc] = useState(true)

  const fetchApps = useCallback(async () => {
    try {
      const data = await getApps()
      setApps(data)
      setError(null)
    } catch {
      setError('Failed to load installed apps')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { document.title = 'SystemHelm - Apps' }, [])
  useEffect(() => { fetchApps() }, [fetchApps])

  const handleUninstall = async (name: string) => {
    setUninstalling(name)
    setSuccess(null)
    setError(null)
    try {
      await uninstallApp(name)
      setSuccess(`Package '${name}' uninstalled successfully`)
      await fetchApps()
      setConfirmUninstall(null)
    } catch (e: unknown) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setError(detail || `Failed to uninstall '${name}'`)
    } finally {
      setUninstalling(null)
    }
  }

  const filtered = apps.filter((a) =>
    a.name.toLowerCase().includes(filter.toLowerCase())
    || a.description.toLowerCase().includes(filter.toLowerCase()),
  )

  const toggleSort = (col: 'name' | 'size_bytes') => {
    if (sortCol === col) setSortAsc((p) => !p)
    else { setSortCol(col); setSortAsc(true) }
  }

  const SortIcon = ({ col }: { col: string }) => {
    if (sortCol !== col) return <span className="ml-1 text-gray-600">↕</span>
    return <span className="ml-1 text-gray-300">{sortAsc ? '↑' : '↓'}</span>
  }

  const sorted = [...filtered].sort((a, b) => {
    const av = a[sortCol]
    const bv = b[sortCol]
    if (typeof av === 'string' && typeof bv === 'string')
      return sortAsc ? av.localeCompare(bv) : bv.localeCompare(av)
    return sortAsc ? (av as number) - (bv as number) : (bv as number) - (av as number)
  })

  return (
    <div className="p-4 lg:p-6 space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Installed Apps</h1>
          <p className="text-sm text-gray-400 mt-0.5">{apps.length} apps installed</p>
        </div>
      </div>

      <div className="relative">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-500" size={16} />
        <input value={filter} onChange={(e) => setFilter(e.target.value)}
          placeholder="Search apps..."
          className="w-full sm:w-80 pl-9 pr-8 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white placeholder-gray-500 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
        {filter && (
          <button onClick={() => setFilter('')} className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-500 hover:text-gray-300" title="Clear search">
            <X size={14} />
          </button>
        )}
      </div>

      {success && (
        <div className="flex items-center gap-2 p-3 bg-emerald-500/10 border border-emerald-500/30 rounded-lg text-emerald-400 text-sm">
          <CheckCircle2 size={16} /> {success}
          <button onClick={() => setSuccess(null)} className="ml-auto"><X size={14} /></button>
        </div>
      )}
      {error && (
        <div className="flex items-center gap-2 p-3 bg-red-500/10 border border-red-500/30 rounded-lg text-red-400 text-sm">
          <AlertCircle size={16} /> {error}
          <button onClick={() => setError(null)} className="ml-auto"><X size={14} /></button>
        </div>
      )}
      {uninstalling && (
        <div className="flex items-center gap-3 p-3 bg-amber-500/10 border border-amber-500/30 rounded-lg text-amber-400 text-sm">
          <Loader2 size={16} className="animate-spin" />
          Uninstalling <code className="bg-amber-500/20 px-1.5 py-0.5 rounded text-xs font-mono">{uninstalling}</code>... This may take a moment.
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center py-20"><Loader2 className="animate-spin" size={32} /></div>
      ) : filtered.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-20 text-gray-500">
          <Package size={48} className="mb-4 opacity-50" />
          <p className="text-lg">{filter ? 'No apps match your search' : 'No apps found'}</p>
          <p className="text-sm mt-1">Apps installed via apt-get will appear here</p>
        </div>
      ) : (
        <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-gray-800">
                <th className="text-left px-4 py-3 text-gray-400 font-medium cursor-pointer select-none hover:text-gray-200 transition-colors"
                    onClick={() => toggleSort('name')}>
                  App<SortIcon col="name" />
                </th>
                <th className="text-left px-4 py-3 text-gray-400 font-medium hidden md:table-cell">Version</th>
                <th className="text-left px-4 py-3 text-gray-400 font-medium hidden lg:table-cell">Description</th>
                <th className="text-right px-4 py-3 text-gray-400 font-medium cursor-pointer select-none hover:text-gray-200 transition-colors"
                    onClick={() => toggleSort('size_bytes')}>
                  Size<SortIcon col="size_bytes" />
                </th>
                <th className="text-right px-4 py-3 text-gray-400 font-medium">Action</th>
              </tr>
            </thead>
            <tbody>
              {sorted.map((app) => (
                <tr key={app.name} className={`border-b border-gray-800/50 transition-colors ${uninstalling === app.name ? 'bg-amber-500/5 opacity-50' : 'hover:bg-gray-800/50'}`}>
                  <td className="px-4 py-3">
                    <span className="font-mono text-white text-xs">{app.name}</span>
                  </td>
                  <td className="px-4 py-3 text-gray-400 hidden md:table-cell font-mono text-xs">{app.version}</td>
                  <td className="px-4 py-3 text-gray-400 max-w-xs truncate hidden lg:table-cell">{app.description}</td>
                  <td className="px-4 py-3 text-right text-gray-400 tabular-nums">{formatSize(app.size_bytes)}</td>
                  <td className="px-4 py-3 text-right">
                    <button onClick={() => setConfirmUninstall(app.name)}
                      disabled={uninstalling !== null}
                      className="p-1.5 text-gray-500 hover:text-red-400 hover:bg-red-500/10 rounded-lg transition-colors disabled:opacity-30 disabled:cursor-not-allowed"
                      title={`Uninstall ${app.name}`}>
                      {uninstalling === app.name ? <Loader2 size={16} className="animate-spin" /> : <Trash2 size={16} />}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {confirmUninstall && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => uninstalling === null && setConfirmUninstall(null)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-md w-full shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center gap-3 mb-4">
              <div className="p-2 bg-red-500/10 rounded-lg"><Trash2 size={20} className="text-red-400" /></div>
              <h2 className="text-lg font-bold text-white">Uninstall Package</h2>
            </div>
            <p className="text-gray-300 mb-2">Are you sure you want to remove <code className="bg-gray-800 px-1.5 py-0.5 rounded text-sm text-white">{confirmUninstall}</code>?</p>
            <p className="text-sm text-gray-400 mb-6">This will permanently remove the package and its configuration files. This action cannot be undone.</p>
            <div className="flex gap-3 justify-end">
              <button onClick={() => setConfirmUninstall(null)} disabled={uninstalling !== null}
                className="px-4 py-2 text-sm text-gray-300 bg-gray-800 hover:bg-gray-700 rounded-lg transition-colors disabled:opacity-30 disabled:cursor-not-allowed">Cancel</button>
              <button onClick={() => handleUninstall(confirmUninstall)} disabled={uninstalling !== null}
                className="px-4 py-2 text-sm text-white bg-red-600 hover:bg-red-700 rounded-lg transition-colors disabled:opacity-50 flex items-center gap-2 min-w-[120px] justify-center">
                {uninstalling === confirmUninstall ? (<><Loader2 size={14} className="animate-spin" /> Uninstalling...</>) : 'Uninstall'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
