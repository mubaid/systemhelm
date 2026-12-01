import { useState, useEffect, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../lib/api'
import * as Icons from 'lucide-react'
import { Search, Download, CheckCircle2, AlertCircle, Loader2, X } from 'lucide-react'

interface StoreApp {
  id: string
  name: string
  category: string
  description: string
  packages: string[]
  icon: string
  installed: boolean
}

function IconComponent({ name, size = 20 }: { name: string; size?: number }) {
  const LucideIcons = Icons as unknown as Record<string, React.ComponentType<{ size?: number }>>
  const Icon = LucideIcons[name] || LucideIcons.Package
  return <Icon size={size} />
}

export default function AppStorePage() {
  const [apps, setApps] = useState<StoreApp[]>([])
  const [filter, setFilter] = useState('')
  const [selectedCategory, setSelectedCategory] = useState('All')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [installing, setInstalling] = useState<string | null>(null)
  const navigate = useNavigate()

  const fetchCatalog = useCallback(async () => {
    try {
      const data = await api.get<StoreApp[]>('/store').then((r) => r.data)
      setApps(data)
      setError(null)
    } catch {
      setError('Failed to load app catalog')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { document.title = 'SystemHelm - App Store' }, [])
  useEffect(() => { fetchCatalog() }, [fetchCatalog])

  const handleInstall = async (app: StoreApp) => {
    setInstalling(app.id)
    setSuccess(null)
    setError(null)
    try {
      const result = await api.post('/store/install', { id: app.id }).then((r) => r.data)
      if (result.status === 'ok') {
        setSuccess(`'${app.name}' installed successfully${result.post_output ? ` — ${result.post_output}` : ''}`)
        await fetchCatalog()
      } else {
        setError(result.message || `Failed to install '${app.name}'`)
      }
    } catch (e: unknown) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setError(detail || `Failed to install '${app.name}'`)
    } finally {
      setInstalling(null)
    }
  }

  const categories = ['All', ...Array.from(new Set(apps.map((a) => a.category))).sort()]

  const filtered = apps.filter((a) => {
    const matchCategory = selectedCategory === 'All' || a.category === selectedCategory
    const matchSearch = a.name.toLowerCase().includes(filter.toLowerCase())
      || a.description.toLowerCase().includes(filter.toLowerCase())
    return matchCategory && matchSearch
  })

  return (
    <div className="p-4 lg:p-6 space-y-4">
      <div>
        <h1 className="text-xl font-bold text-white">App Store</h1>
        <p className="text-sm text-gray-400 mt-0.5">Browse and install popular server applications</p>
      </div>

      <div className="flex flex-col sm:flex-row gap-3">
        <div className="relative flex-1 sm:flex-none sm:w-80">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-500" size={16} />
          <input value={filter} onChange={(e) => setFilter(e.target.value)}
            placeholder="Search apps..."
            className="w-full pl-9 pr-8 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white placeholder-gray-500 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
          {filter && (
            <button onClick={() => setFilter('')} className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-500 hover:text-gray-300" title="Clear search">
              <X size={14} />
            </button>
          )}
        </div>
        <div className="flex gap-2 overflow-x-auto pb-1 scrollbar-hide">
          {categories.map((cat) => (
            <button key={cat} onClick={() => setSelectedCategory(cat)}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium whitespace-nowrap transition-colors ${
                selectedCategory === cat
                  ? 'bg-blue-600 text-white'
                  : 'bg-gray-800 text-gray-400 hover:text-white hover:bg-gray-700'
              }`}>
              {cat}
            </button>
          ))}
        </div>
      </div>

      {success && (
        <div className="flex items-start gap-2 p-3 bg-emerald-500/10 border border-emerald-500/30 rounded-lg text-emerald-400 text-sm">
          <CheckCircle2 size={16} className="mt-0.5 shrink-0" />
          <div className="flex-1">{success}</div>
          <button onClick={() => setSuccess(null)} className="shrink-0"><X size={14} /></button>
        </div>
      )}
      {error && (
        <div className="flex items-center gap-2 p-3 bg-red-500/10 border border-red-500/30 rounded-lg text-red-400 text-sm">
          <AlertCircle size={16} /> {error}
          <button onClick={() => setError(null)} className="ml-auto"><X size={14} /></button>
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center py-20"><Loader2 className="animate-spin" size={32} /></div>
      ) : filtered.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-20 text-gray-500">
          <Icons.Package size={48} className="mb-4 opacity-50" />
          <p className="text-lg">{filter || selectedCategory !== 'All' ? 'No apps match your filters' : 'No apps available'}</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {filtered.map((app) => (
            <div key={app.id} className={`bg-gray-900 border rounded-xl p-4 transition-colors ${
              app.installed ? 'border-emerald-500/30' : installing === app.id ? 'border-amber-500/30' : 'border-gray-800 hover:border-gray-700'
            }`}>
              <div className="flex items-start gap-3 mb-3">
                <div className={`p-2 rounded-lg shrink-0 ${
                  app.installed ? 'bg-emerald-500/10 text-emerald-400' : 'bg-blue-500/10 text-blue-400'
                }`}>
                  <IconComponent name={app.icon} size={20} />
                </div>
                <div className="flex-1 min-w-0">
                  <h3 className="text-white font-medium text-sm truncate">{app.name}</h3>
                  <span className="text-xs text-gray-500">{app.category}</span>
                </div>
                {app.installed && (
                  <span className="text-xs text-emerald-400 flex items-center gap-1 shrink-0">
                    <CheckCircle2 size={12} /> Installed
                  </span>
                )}
              </div>
              <p className="text-xs text-gray-400 mb-4 line-clamp-2">{app.description}</p>
              <div className="flex items-center justify-between">
                <code className="text-[10px] text-gray-600 font-mono truncate max-w-[60%]">
                  {app.packages.join(', ')}
                </code>
                {app.installed ? (
                  <button onClick={() => navigate('/apps')}
                    className="px-3 py-1.5 text-xs text-emerald-400 bg-emerald-500/10 hover:bg-emerald-500/20 rounded-lg transition-colors">
                    Manage
                  </button>
                ) : (
                  <button onClick={() => handleInstall(app)} disabled={installing !== null}
                    className={`px-3 py-1.5 text-xs rounded-lg transition-colors flex items-center gap-1.5 ${
                      installing === app.id
                        ? 'text-amber-400 bg-amber-500/10'
                        : 'text-white bg-blue-600 hover:bg-blue-700 disabled:opacity-30 disabled:cursor-not-allowed'
                    }`}>
                    {installing === app.id ? (<><Loader2 size={12} className="animate-spin" /> Installing</>) : (<><Download size={12} /> Install</>)}
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
