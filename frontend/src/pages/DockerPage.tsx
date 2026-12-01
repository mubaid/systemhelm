import { useState, useEffect, useCallback, useRef } from 'react'
import {
  getContainers, getContainerStats, controlContainer, inspectContainer,
  getImages, pullImage, removeImage, getNetworks, getVolumes, streamDockerLogs
} from '../lib/api'
import type {
  ContainerInfo, ContainerStats, ContainerInspect,
  ImageInfo, NetworkInfo, VolumeInfo
} from '../types/api'
import {
  Container, Play, Square, RotateCw, Pause, Trash2, Loader2,
  CheckCircle2, AlertCircle, X, Eye, RefreshCw, ChevronDown,
  ChevronUp, FileText, Layers, Network, Database, Download
} from 'lucide-react'

const STATE_COLORS: Record<string, string> = {
  running: 'text-emerald-400 bg-emerald-400/10',
  exited: 'text-gray-400 bg-gray-400/10',
  paused: 'text-yellow-400 bg-yellow-400/10',
  created: 'text-blue-400 bg-blue-400/10',
  restarting: 'text-purple-400 bg-purple-400/10',
  dead: 'text-red-400 bg-red-400/10',
}

type Tab = 'containers' | 'images' | 'networks' | 'volumes'

export default function DockerPage() {
  const [activeTab, setActiveTab] = useState<Tab>('containers')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [actionLoading, setActionLoading] = useState(false)

  const [containers, setContainers] = useState<ContainerInfo[]>([])
  const [containerStats, setContainerStats] = useState<ContainerStats[]>([])
  const [images, setImages] = useState<ImageInfo[]>([])
  const [networks, setNetworks] = useState<NetworkInfo[]>([])
  const [volumes, setVolumes] = useState<VolumeInfo[]>([])

  const [inspectData, setInspectData] = useState<ContainerInspect | null>(null)
  const [showInspect, setShowInspect] = useState(false)
  const [showLogs, setShowLogs] = useState(false)
  const [logContainer, setLogContainer] = useState<{ name: string } | null>(null)
  const [logLines, setLogLines] = useState<string[]>([])
  const [showStats, setShowStats] = useState(false)

  const [showPullForm, setShowPullForm] = useState(false)
  const [pullForm, setPullForm] = useState({ image: '', tag: 'latest' })

  const [expandedContainer, setExpandedContainer] = useState<string | null>(null)

  const logEventSourceRef = useRef<EventSource | null>(null)
  const logContainerRef = useRef<HTMLDivElement>(null)
  // Tracks whether the log viewer was closed/replaced while a stream
  // connection was still being established (avoids stale render-time state).
  const logViewerCancelledRef = useRef(false)

  useEffect(() => { document.title = 'SystemHelm - Docker' }, [])

  // Unmount cleanup: an open `docker logs -f` stream holds a server-side
  // guard slot until closed — never orphan it on navigation.
  useEffect(() => {
    return () => {
      logViewerCancelledRef.current = true
      logEventSourceRef.current?.close()
      logEventSourceRef.current = null
    }
  }, [])

  const fetchAll = useCallback(async () => {
    try {
      const [c, stats, img, net, vol] = await Promise.all([
        getContainers(),
        getContainerStats(),
        getImages(),
        getNetworks(),
        getVolumes(),
      ])
      setContainers(c)
      setContainerStats(stats)
      setImages(img)
      setNetworks(net)
      setVolumes(vol)
      setError(null)
    } catch {
      setError('Failed to load Docker data')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { fetchAll() }, [fetchAll])

  const handleControl = async (name: string, action: string) => {
    setActionLoading(true)
    try {
      await controlContainer(name, action as 'start' | 'stop' | 'restart' | 'pause' | 'unpause')
      setSuccess(`Container '${name}' ${action}ed`)
      await fetchAll()
    } catch (e: unknown) {
      setError((e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || `Failed to ${action} container`)
    } finally {
      setActionLoading(false)
    }
  }

  const handleInspect = async (name: string) => {
    try {
      const data = await inspectContainer(name)
      setInspectData(data)
      setShowInspect(true)
    } catch {
      setError(`Failed to inspect container '${name}'`)
    }
  }

  const handleViewLogs = (name: string) => {
    // Close-before-replace: the previous `docker logs -f` stream holds a
    // per-user guard slot server-side until closed — overwriting the ref
    // without closing would orphan it (3 container switches = self-429).
    if (logEventSourceRef.current) {
      logEventSourceRef.current.close()
      logEventSourceRef.current = null
    }
    logViewerCancelledRef.current = false
    setLogContainer({ name })
    setLogLines([])
    setShowLogs(true)
    const params = new URLSearchParams()
    params.append('lines', '200')
    streamDockerLogs(name, params).then((es) => {
      // The viewer may have been closed (or replaced) while the refresh was
      // in flight — a ref flag, not render-time state (stale closure).
      if (logViewerCancelledRef.current) {
        es.close()
        return
      }
      // A newer stream may already have replaced this one; never overwrite it.
      if (logEventSourceRef.current && logEventSourceRef.current !== es) {
        es.close()
        return
      }
      logEventSourceRef.current = es
      es.onmessage = (event) => {
        const data = JSON.parse(event.data)
        setLogLines((prev) => [...prev.slice(-1000), data.line])
      }
      es.onerror = () => {
        es.close()
      }
    }).catch(() => {
      if (!logViewerCancelledRef.current) {
        setError('Session expired — container logs need a fresh login')
      }
    })
  }

  const handleViewStats = () => {
    setShowStats(true)
  }

  const closeLogs = () => {
    logViewerCancelledRef.current = true
    if (logEventSourceRef.current) {
      logEventSourceRef.current.close()
      logEventSourceRef.current = null
    }
    setShowLogs(false)
    setLogContainer(null)
    setLogLines([])
  }

  useEffect(() => {
    if (showLogs && logLines.length > 0 && logContainerRef.current) {
      logContainerRef.current.scrollTop = logContainerRef.current.scrollHeight
    }
  }, [logLines, showLogs])

  const handlePullImage = async () => {
    if (!pullForm.image.trim()) return
    setActionLoading(true)
    try {
      await pullImage(pullForm)
      setSuccess(`Image '${pullForm.image}:${pullForm.tag}' pulled`)
      setShowPullForm(false)
      setPullForm({ image: '', tag: 'latest' })
      await fetchAll()
    } catch (e: unknown) {
      setError((e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || 'Failed to pull image')
    } finally {
      setActionLoading(false)
    }
  }

  const handleRemoveImage = async (name: string) => {
    setActionLoading(true)
    try {
      await removeImage(name)
      setSuccess(`Image '${name}' removed`)
      await fetchAll()
    } catch (e: unknown) {
      setError((e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || 'Failed to remove image')
    } finally {
      setActionLoading(false)
    }
  }

  const dismissMsg = () => { setError(null); setSuccess(null) }

  if (loading) return <div className="p-6"><div className="animate-pulse h-96 bg-gray-800 rounded-xl" /></div>

  const tabs: { id: Tab; label: string; icon: typeof Container; count: number }[] = [
    { id: 'containers', label: 'Containers', icon: Container, count: containers.length },
    { id: 'images', label: 'Images', icon: Layers, count: images.length },
    { id: 'networks', label: 'Networks', icon: Network, count: networks.length },
    { id: 'volumes', label: 'Volumes', icon: Database, count: volumes.length },
  ]

  return (
    <div className="p-6 space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <h1 className="text-xl font-semibold text-white">Docker</h1>
        <button onClick={fetchAll} disabled={actionLoading}
          className="flex items-center gap-2 px-4 py-2 bg-gray-700 hover:bg-gray-600 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-50">
          <RefreshCw size={14} className={actionLoading ? 'animate-spin' : ''} /> Refresh
        </button>
      </div>

      {error && <div className="bg-red-900/30 border border-red-800 rounded-xl p-3 text-red-400 text-sm flex items-center gap-2"><AlertCircle size={14} className="shrink-0" /><span>{error}</span><button onClick={dismissMsg} className="ml-auto text-red-400 hover:text-red-300"><X size={14} /></button></div>}
      {success && <div className="bg-emerald-900/30 border border-emerald-800 rounded-xl p-3 text-emerald-400 text-sm flex items-center gap-2"><CheckCircle2 size={14} className="shrink-0" /><span>{success}</span><button onClick={dismissMsg} className="ml-auto text-emerald-400 hover:text-emerald-300"><X size={14} /></button></div>}

      <div className="flex gap-1 bg-gray-900 border border-gray-800 rounded-xl p-1 overflow-x-auto">
        {tabs.map((tab) => (
          <button key={tab.id} onClick={() => setActiveTab(tab.id)}
            className={`flex items-center gap-2 px-4 py-2 text-sm font-medium rounded-lg transition-colors whitespace-nowrap ${activeTab === tab.id ? 'bg-blue-600 text-white' : 'text-gray-400 hover:text-white hover:bg-gray-800'}`}>
            <tab.icon size={16} />
            {tab.label}
            <span className={`text-xs px-1.5 py-0.5 rounded-full ${activeTab === tab.id ? 'bg-blue-500/30 text-blue-200' : 'bg-gray-800 text-gray-500'}`}>{tab.count}</span>
          </button>
        ))}
      </div>

      {activeTab === 'containers' && (
        <div className="space-y-2">
          {containers.length === 0 ? (
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-8 text-center text-gray-400">
              <p className="text-lg mb-2">No containers found</p>
              <p className="text-sm">Pull an image or create a container to get started</p>
            </div>
          ) : (
            <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-gray-800 text-gray-400">
                      <th className="text-left px-3 py-3 font-medium w-8"></th>
                      <th className="text-left px-3 py-3 font-medium">Name</th>
                      <th className="text-left px-3 py-3 font-medium">Image</th>
                      <th className="text-left px-3 py-3 font-medium">State</th>
                      <th className="text-left px-3 py-3 font-medium hidden lg:table-cell">Status</th>
                      <th className="text-left px-3 py-3 font-medium hidden lg:table-cell">Ports</th>
                      <th className="text-right px-3 py-3 font-medium">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {containers.map((c) => {
                      const isExpanded = expandedContainer === c.id
                      return (
                        <tr key={c.id} className={`border-b border-gray-800/50 ${isExpanded ? 'bg-gray-800/30' : 'hover:bg-gray-800/30'}`}>
                          <td className="px-3 py-3">
                            <button onClick={() => setExpandedContainer(isExpanded ? null : c.id)}
                              className="text-gray-400 hover:text-white transition-colors">
                              {isExpanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
                            </button>
                          </td>
                          <td className="px-3 py-3">
                            <span className="font-mono text-sm text-white">{c.name}</span>
                          </td>
                          <td className="px-3 py-3">
                            <span className="text-sm text-blue-300">{c.image}</span>
                          </td>
                          <td className="px-3 py-3">
                            <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium capitalize ${STATE_COLORS[c.state] || 'text-gray-400 bg-gray-400/10'}`}>
                              {c.state}
                            </span>
                          </td>
                          <td className="px-3 py-3 text-gray-400 text-xs hidden lg:table-cell">{c.status}</td>
                          <td className="px-3 py-3 text-gray-400 text-xs hidden lg:table-cell font-mono">{c.ports || '-'}</td>
                          <td className="px-3 py-3">
                            <div className="flex items-center justify-end gap-1">
                              {c.state === 'running' ? (
                                <>
                                  <button onClick={() => handleControl(c.name, 'stop')} disabled={actionLoading}
                                    className="p-1.5 text-gray-400 hover:text-yellow-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Stop">
                                    <Square size={14} />
                                  </button>
                                  <button onClick={() => handleControl(c.name, 'restart')} disabled={actionLoading}
                                    className="p-1.5 text-gray-400 hover:text-blue-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Restart">
                                    <RotateCw size={14} />
                                  </button>
                                  <button onClick={() => handleControl(c.name, 'pause')} disabled={actionLoading}
                                    className="p-1.5 text-gray-400 hover:text-purple-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Pause">
                                    <Pause size={14} />
                                  </button>
                                </>
                              ) : (
                                <button onClick={() => handleControl(c.name, 'start')} disabled={actionLoading}
                                  className="p-1.5 text-gray-400 hover:text-emerald-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Start">
                                  <Play size={14} />
                                </button>
                              )}
                              <button onClick={() => handleViewLogs(c.name)}
                                className="p-1.5 text-gray-400 hover:text-cyan-400 hover:bg-gray-800 rounded transition-colors" title="Logs">
                                <FileText size={14} />
                              </button>
                              <button onClick={() => handleInspect(c.name)}
                                className="p-1.5 text-gray-400 hover:text-blue-400 hover:bg-gray-800 rounded transition-colors" title="Inspect">
                                <Eye size={14} />
                              </button>
                              <button onClick={() => handleControl(c.name, 'stop')} disabled={actionLoading}
                                className="p-1.5 text-gray-400 hover:text-red-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Remove">
                                <Trash2 size={14} />
                              </button>
                            </div>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <button onClick={handleViewStats}
            className="flex items-center gap-2 px-4 py-2 bg-gray-800 hover:bg-gray-700 text-white text-sm font-medium rounded-lg transition-colors">
            <RefreshCw size={14} /> View Live Stats
          </button>
        </div>
      )}

      {activeTab === 'images' && (
        <div className="space-y-4">
          <div className="flex justify-end">
            <button onClick={() => setShowPullForm(true)} disabled={actionLoading}
              className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-50">
              <Download size={14} /> Pull Image
            </button>
          </div>

          {images.length === 0 ? (
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-8 text-center text-gray-400">
              <p className="text-lg mb-2">No images found</p>
              <p className="text-sm">Click "Pull Image" to download a Docker image</p>
            </div>
          ) : (
            <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-gray-800 text-gray-400">
                      <th className="text-left px-3 py-3 font-medium">Repository</th>
                      <th className="text-left px-3 py-3 font-medium">Tag</th>
                      <th className="text-left px-3 py-3 font-medium">ID</th>
                      <th className="text-left px-3 py-3 font-medium">Size</th>
                      <th className="text-left px-3 py-3 font-medium hidden lg:table-cell">Created</th>
                      <th className="text-right px-3 py-3 font-medium">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {images.map((img) => (
                      <tr key={`${img.id}-${img.tag}`} className="border-b border-gray-800/50 hover:bg-gray-800/30">
                        <td className="px-3 py-3 font-mono text-sm text-white">{img.repository}</td>
                        <td className="px-3 py-3 text-sm text-blue-300">{img.tag}</td>
                        <td className="px-3 py-3 text-xs text-gray-400 font-mono">{img.id}</td>
                        <td className="px-3 py-3 text-sm text-gray-300">{img.size}</td>
                        <td className="px-3 py-3 text-xs text-gray-500 hidden lg:table-cell">{img.created}</td>
                        <td className="px-3 py-3 text-right">
                          <button onClick={() => handleRemoveImage(`${img.repository}:${img.tag}`)} disabled={actionLoading}
                            className="p-1.5 text-gray-400 hover:text-red-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Remove">
                            <Trash2 size={14} />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {activeTab === 'networks' && (
        networks.length === 0 ? (
          <div className="bg-gray-900 border border-gray-800 rounded-xl p-8 text-center text-gray-400">
            <p className="text-lg mb-2">No networks found</p>
          </div>
        ) : (
          <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-gray-800 text-gray-400">
                    <th className="text-left px-3 py-3 font-medium">Name</th>
                    <th className="text-left px-3 py-3 font-medium">ID</th>
                    <th className="text-left px-3 py-3 font-medium">Driver</th>
                    <th className="text-left px-3 py-3 font-medium">Scope</th>
                    <th className="text-left px-3 py-3 font-medium">Internal</th>
                  </tr>
                </thead>
                <tbody>
                  {networks.map((net) => (
                    <tr key={net.id} className="border-b border-gray-800/50 hover:bg-gray-800/30">
                      <td className="px-3 py-3 font-mono text-sm text-white">{net.name}</td>
                      <td className="px-3 py-3 text-xs text-gray-400 font-mono">{net.id}</td>
                      <td className="px-3 py-3 text-sm text-gray-300">{net.driver}</td>
                      <td className="px-3 py-3 text-xs text-gray-500">{net.scope}</td>
                      <td className="px-3 py-3 text-xs">{net.internal ? <span className="text-yellow-400">Yes</span> : <span className="text-gray-500">No</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )
      )}

      {activeTab === 'volumes' && (
        volumes.length === 0 ? (
          <div className="bg-gray-900 border border-gray-800 rounded-xl p-8 text-center text-gray-400">
            <p className="text-lg mb-2">No volumes found</p>
          </div>
        ) : (
          <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-gray-800 text-gray-400">
                    <th className="text-left px-3 py-3 font-medium">Name</th>
                    <th className="text-left px-3 py-3 font-medium">Driver</th>
                    <th className="text-left px-3 py-3 font-medium hidden lg:table-cell">Mountpoint</th>
                    <th className="text-left px-3 py-3 font-medium">Scope</th>
                  </tr>
                </thead>
                <tbody>
                  {volumes.map((vol) => (
                    <tr key={vol.name} className="border-b border-gray-800/50 hover:bg-gray-800/30">
                      <td className="px-3 py-3 font-mono text-sm text-white">{vol.name}</td>
                      <td className="px-3 py-3 text-sm text-gray-300">{vol.driver}</td>
                      <td className="px-3 py-3 text-xs text-gray-500 font-mono hidden lg:table-cell">{vol.mountpoint}</td>
                      <td className="px-3 py-3 text-xs text-gray-500">{vol.scope}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )
      )}

      {showInspect && inspectData && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowInspect(false)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-3xl w-full max-h-[80vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-semibold text-white mb-4 flex items-center justify-between">
              <span>Inspect: {inspectData.name}</span>
              <button onClick={() => setShowInspect(false)} className="text-gray-400 hover:text-white"><X size={20} /></button>
            </h3>
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-4 text-sm">
                <div>
                  <span className="text-gray-400">ID</span>
                  <p className="text-white font-mono text-xs">{inspectData.id}</p>
                </div>
                <div>
                  <span className="text-gray-400">Image</span>
                  <p className="text-white font-mono text-xs">{inspectData.image}</p>
                </div>
                <div>
                  <span className="text-gray-400">Status</span>
                  <p className="text-white capitalize">{String((inspectData.state as Record<string, unknown>)?.Status || '')}</p>
                </div>
                <div>
                  <span className="text-gray-400">Running</span>
                  <p className="text-white">{String((inspectData.state as Record<string, unknown>)?.Running)}</p>
                </div>
              </div>
              {inspectData.mounts && inspectData.mounts.length > 0 && (
                <div>
                  <h4 className="text-sm font-medium text-gray-300 mb-2">Mounts</h4>
                  <div className="bg-gray-800 rounded-lg p-3 space-y-2">
                    {inspectData.mounts.map((m, i) => {
                      const src = (m as Record<string, unknown>).Source || (m as Record<string, unknown>).source || ''
                      const dst = (m as Record<string, unknown>).Destination || (m as Record<string, unknown>).destination || ''
                      return (
                        <div key={i} className="text-xs font-mono text-gray-300">
                          <span className="text-blue-300">{String(src)}</span>
                          <span className="text-gray-500"> → </span>
                          <span className="text-emerald-300">{String(dst)}</span>
                        </div>
                      )
                    })}
                  </div>
                </div>
              )}
              <div>
                <h4 className="text-sm font-medium text-gray-300 mb-2">Full Config</h4>
                <pre className="bg-gray-800 rounded-lg p-3 text-xs text-gray-300 overflow-x-auto max-h-60 overflow-y-auto">
                  {JSON.stringify(inspectData, null, 2)}
                </pre>
              </div>
            </div>
          </div>
        </div>
      )}

      {showLogs && logContainer && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={closeLogs}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl w-full max-w-4xl max-h-[80vh] flex flex-col" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between p-4 border-b border-gray-700">
              <h3 className="text-lg font-semibold text-white">Logs: {logContainer.name}</h3>
              <button onClick={closeLogs} className="text-gray-400 hover:text-white"><X size={20} /></button>
            </div>
            <div ref={logContainerRef} className="flex-1 overflow-y-auto p-4 font-mono text-xs text-gray-300 space-y-0.5 min-h-0">
              {logLines.length === 0 ? (
                <div className="text-gray-500 text-center py-8">Waiting for logs...</div>
              ) : (
                logLines.map((line, i) => <div key={i} className="whitespace-pre-wrap break-all">{line}</div>)
              )}
            </div>
          </div>
        </div>
      )}

      {showStats && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowStats(false)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-4xl w-full max-h-[80vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-semibold text-white">Container Stats</h3>
              <button onClick={() => setShowStats(false)} className="text-gray-400 hover:text-white"><X size={20} /></button>
            </div>
            {containerStats.length === 0 ? (
              <p className="text-gray-400 text-center py-8">No running containers</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-gray-800 text-gray-400">
                      <th className="text-left px-3 py-3 font-medium">Name</th>
                      <th className="text-left px-3 py-3 font-medium">CPU %</th>
                      <th className="text-left px-3 py-3 font-medium">Memory</th>
                      <th className="text-left px-3 py-3 font-medium">Mem %</th>
                      <th className="text-left px-3 py-3 font-medium hidden lg:table-cell">Net I/O</th>
                      <th className="text-left px-3 py-3 font-medium hidden lg:table-cell">Block I/O</th>
                      <th className="text-left px-3 py-3 font-medium">PIDs</th>
                    </tr>
                  </thead>
                  <tbody>
                    {containerStats.map((s) => (
                      <tr key={s.id} className="border-b border-gray-800/50">
                        <td className="px-3 py-3 font-mono text-sm text-white">{s.name}</td>
                        <td className="px-3 py-3 text-sm text-blue-300">{s.cpu_percent}</td>
                        <td className="px-3 py-3 text-xs text-gray-300 font-mono">{s.memory_usage}</td>
                        <td className="px-3 py-3 text-sm text-purple-300">{s.memory_percent}</td>
                        <td className="px-3 py-3 text-xs text-gray-400 font-mono hidden lg:table-cell">{s.net_io}</td>
                        <td className="px-3 py-3 text-xs text-gray-400 font-mono hidden lg:table-cell">{s.block_io}</td>
                        <td className="px-3 py-3 text-sm text-gray-300">{s.pids}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {showPullForm && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowPullForm(false)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-md w-full" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-semibold text-white mb-4">Pull Image</h3>
            <div className="mb-3">
              <label className="block text-xs text-gray-400 mb-1">Image Name</label>
              <input type="text" value={pullForm.image} onChange={(e) => setPullForm({ ...pullForm, image: e.target.value })}
                placeholder="nginx, redis, alpine..."
                className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-blue-500" />
            </div>
            <div className="mb-4">
              <label className="block text-xs text-gray-400 mb-1">Tag</label>
              <input type="text" value={pullForm.tag} onChange={(e) => setPullForm({ ...pullForm, tag: e.target.value })}
                placeholder="latest"
                className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-blue-500" />
            </div>
            <div className="flex gap-3 justify-end">
              <button onClick={() => setShowPullForm(false)} className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">Cancel</button>
              <button onClick={handlePullImage} disabled={actionLoading || !pullForm.image.trim()}
                className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 text-white rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50">
                {actionLoading && <Loader2 size={14} className="animate-spin" />}
                Pull
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
