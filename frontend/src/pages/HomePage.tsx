import { useState, useEffect, useCallback } from 'react'
import { ExternalLink, RefreshCw, Globe, Lock } from 'lucide-react'
import { getHomepageServices } from '../lib/api'
import type { DiscoveredService } from '../types/api'

function ServiceIcon({ name, color, size = 24 }: { name: string; color: string; size?: number }) {
  const iconStyle = { color }
  return (
    <div className="w-12 h-12 rounded-xl flex items-center justify-center" style={{ backgroundColor: color + '20' }}>
      <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={iconStyle}>
        {name === 'Globe' && <><circle cx="12" cy="12" r="10" /><line x1="2" y1="12" x2="22" y2="12" /><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z" /></>}
        {name === 'Lock' && <><rect x="3" y="11" width="18" height="11" rx="2" ry="2" /><path d="M7 11V7a5 5 0 0 1 10 0v4" /></>}
        {name === 'Shield' && <><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /></>}
        {name === 'Film' && <><rect x="2" y="2" width="20" height="20" rx="2.18" ry="2.18" /><line x1="7" y1="2" x2="7" y2="22" /><line x1="17" y1="2" x2="17" y2="22" /><line x1="2" y1="12" x2="22" y2="12" /><line x1="2" y1="7" x2="7" y2="7" /><line x1="2" y1="17" x2="7" y2="17" /><line x1="17" y1="17" x2="22" y2="17" /><line x1="17" y1="7" x2="22" y2="7" /></>}
        {name === 'BarChart3' && <><path d="M3 3v18h18" /><path d="M18 17V9" /><path d="M13 17V5" /><path d="M8 17v-3" /></>}
        {name === 'Video' && <><polygon points="23 7 16 12 23 17 23 7" /><rect x="1" y="5" width="15" height="14" rx="2" ry="2" /></>}
        {name === 'Tv' && <><rect x="2" y="7" width="20" height="15" rx="2" ry="2" /><polyline points="17 2 12 7 7 2" /></>}
        {name === 'Music' && <><path d="M9 18V5l12-2v13" /><circle cx="6" cy="18" r="3" /><circle cx="18" cy="16" r="3" /></>}
        {name === 'Search' && <><circle cx="11" cy="11" r="8" /><line x1="21" y1="21" x2="16.65" y2="16.65" /></>}
        {name === 'Satellite' && <><path d="M13 7L9 3 5 7l4 4" /><path d="M17 11l4 4-4 4-4-4" /><path d="M8 12l4 4" /><path d="M16 8l-4-4" /><path d="M12 16l-4-4" /></>}
        {name === 'Download' && <><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /><polyline points="7 10 12 15 17 10" /><line x1="12" y1="15" x2="12" y2="3" /></>}
        {name === 'RefreshCw' && <><polyline points="23 4 23 10 17 10" /><polyline points="1 20 1 14 7 14" /><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15" /></>}
        {name === 'Activity' && <><polyline points="22 12 18 12 15 21 9 3 6 12 2 12" /></>}
        {name === 'Settings' && <><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z" /></>}
        {name === 'Cpu' && <><rect x="4" y="4" width="16" height="16" rx="2" ry="2" /><rect x="9" y="9" width="6" height="6" /><line x1="9" y1="1" x2="9" y2="4" /><line x1="15" y1="1" x2="15" y2="4" /><line x1="9" y1="20" x2="9" y2="23" /><line x1="15" y1="20" x2="15" y2="23" /><line x1="20" y1="9" x2="23" y2="9" /><line x1="20" y1="14" x2="23" y2="14" /><line x1="1" y1="9" x2="4" y2="9" /><line x1="1" y1="14" x2="4" y2="14" /></>}
        {name === 'Wifi' && <><path d="M5 12.55a11 11 0 0 1 14.08 0" /><path d="M1.42 9a16 16 0 0 1 21.16 0" /><path d="M8.53 16.11a6 6 0 0 1 6.95 0" /><line x1="12" y1="20" x2="12.01" y2="20" /></>}
        {name === 'Container' && <><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" /><polyline points="3.27 6.96 12 12.01 20.73 6.96" /><line x1="12" y1="22.08" x2="12" y2="12" /></>}
        {name === 'LayoutDashboard' && <><rect x="3" y="3" width="7" height="7" /><rect x="14" y="3" width="7" height="7" /><rect x="14" y="14" width="7" height="7" /><rect x="3" y="14" width="7" height="7" /></>}
        {name === 'Cloud' && <><path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z" /></>}
        {name === 'Home' && <><path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" /><polyline points="9 22 9 12 15 12 15 22" /></>}
        {name === 'Database' && <><ellipse cx="12" cy="5" rx="9" ry="3" /><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3" /><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5" /></>}
        {name === 'Mail' && <><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z" /><polyline points="22,6 12,13 2,6" /></>}
        {name === 'FolderOpen' && <><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z" /></>}
        {name === 'Printer' && <><polyline points="6 9 6 2 18 2 18 9" /><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2" /><rect x="6" y="14" width="12" height="8" /></>}
        {name === 'Gamepad2' && <><line x1="6" y1="12" x2="10" y2="12" /><line x1="8" y1="10" x2="8" y2="14" /><line x1="15" y1="13" x2="15.01" y2="13" /><line x1="18" y1="11" x2="18.01" y2="11" /><path d="M17.32 5H6.68a4 4 0 0 0-3.978 3.59c-.006.052-.01.101-.017.152C2.604 9.416 2 14.456 2 16a3 3 0 0 0 3 3c1 0 1.805-.738 2.812-1.644l.363-.328C8.94 17.27 9.487 17 10 17h4c.513 0 1.06.27 1.825.956l.363.328C17.195 19.188 18 20 19 20a3 3 0 0 0 3-3c0-1.543-.604-6.584-.685-7.258-.007-.05-.011-.1-.017-.151A4 4 0 0 0 17.32 5z" /></>}
        {name === 'Server' && <><rect x="2" y="2" width="20" height="8" rx="2" ry="2" /><rect x="2" y="14" width="20" height="8" rx="2" ry="2" /><line x1="6" y1="6" x2="6.01" y2="6" /><line x1="6" y1="18" x2="6.01" y2="18" /></>}
        {name === 'GlobeLock' && <><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /><rect x="8" y="10" width="8" height="6" rx="1" /><path d="M10 10V8a2 2 0 0 1 4 0v2" /></>}
        {!name && <><rect x="2" y="2" width="20" height="20" rx="2" /><circle cx="12" cy="12" r="3" /></>}
      </svg>
    </div>
  )
}

export default function HomePage() {
  const [services, setServices] = useState<DiscoveredService[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState<'all' | 'known' | 'unknown'>('all')

  const fetchServices = useCallback(async () => {
    try {
      const data = await getHomepageServices()
      setServices(data)
      setError('')
    } catch {
      setError('Failed to discover services')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { fetchServices() }, [fetchServices])

  const filtered = filter === 'all' ? services : filter === 'known' ? services.filter(s => s.is_known) : services.filter(s => !s.is_known)

  const knownCount = services.filter(s => s.is_known).length
  const unknownCount = services.filter(s => !s.is_known).length

  if (loading) return <div className="p-6"><div className="animate-pulse grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-4">{Array.from({ length: 8 }).map((_, i) => <div key={i} className="h-28 bg-gray-800 rounded-xl" />)}</div></div>

  return (
    <div className="p-6 space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <h1 className="text-xl font-semibold text-white">My Apps</h1>
        <div className="flex items-center gap-3">
          <div className="flex items-center bg-gray-800 rounded-lg p-1">
            {([['all', 'All', services.length], ['known', 'Known', knownCount], ['unknown', 'Other', unknownCount]] as const).map(([key, label, count]) => (
              <button key={key} onClick={() => setFilter(key)}
                className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors ${filter === key ? 'bg-gray-700 text-white' : 'text-gray-400 hover:text-white'}`}>
                {label} ({count})
              </button>
            ))}
          </div>
          <button onClick={fetchServices} className="p-2 text-gray-400 hover:text-white hover:bg-gray-800 rounded-lg transition-colors" title="Refresh">
            <RefreshCw size={18} className={loading ? 'animate-spin' : ''} />
          </button>
        </div>
      </div>

      {error && (
        <div className="bg-red-900/30 border border-red-800 rounded-xl p-3 text-red-400 text-sm">{error}</div>
      )}

      {filtered.length === 0 ? (
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-8 text-center text-gray-400">
          <Globe size={32} className="mx-auto mb-3 opacity-50" />
          <p className="text-lg">No services detected</p>
          <p className="text-sm mt-1">Make sure your services are running</p>
        </div>
      ) : (
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-4">
          {filtered.map((service) => (
            <a
              key={service.port}
              href={service.is_loopback ? undefined : service.url}
              target="_blank"
              rel="noopener noreferrer"
              onClick={(e) => { if (service.is_loopback) e.preventDefault() }}
              className={`group bg-gray-900 border border-gray-800 rounded-xl p-4 hover:border-gray-700 transition-all ${
                service.is_loopback ? 'cursor-default' : 'cursor-pointer hover:shadow-lg'
              }`}
            >
              <div className="flex flex-col items-center text-center gap-3">
                <ServiceIcon name={service.icon} color={service.color} size={28} />
                <div className="min-w-0 w-full">
                  <p className="text-sm font-medium text-white truncate">{service.name}</p>
                  <div className="flex items-center justify-center gap-1.5 mt-1">
                    {service.is_loopback ? (
                      <Lock size={10} className="text-gray-500 shrink-0" />
                    ) : (
                      <Globe size={10} className="text-gray-500 shrink-0" />
                    )}
                    <span className="text-xs text-gray-500">:{service.port}</span>
                  </div>
                </div>
                {service.process && (
                  <p className="text-xs text-gray-600 truncate w-full" title={service.process}>{service.process}</p>
                )}
                {!service.is_loopback && (
                  <div className="opacity-0 group-hover:opacity-100 transition-opacity">
                    <ExternalLink size={14} className="text-gray-400" />
                  </div>
                )}
              </div>
            </a>
          ))}
        </div>
      )}
    </div>
  )
}
