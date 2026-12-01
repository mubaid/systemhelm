import { useState, useEffect, useCallback } from 'react'
import {
  getWGStatus, wgControlService, createWGPeer, deleteWGPeer, toggleWGPeer, getWGPeerConfig, getWGPeerQR
} from '../lib/api'
import type { WGStatus, WGPeer, WGPeerCreate } from '../types/api'
import {
  Plus, Trash2, Loader2, X, CheckCircle2, AlertCircle,
  Download, QrCode, Eye, EyeOff, RefreshCw,
  Play, Square, RotateCw, ToggleLeft, ToggleRight, Clipboard, Wifi, WifiOff
} from 'lucide-react'

export default function WireGuardPage() {
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [actionLoading, setActionLoading] = useState(false)
  const [wgData, setWGData] = useState<WGStatus | null>(null)

  const [showAddPeer, setShowAddPeer] = useState(false)
  const [peerForm, setPeerForm] = useState<WGPeerCreate & { name: string }>({
    name: '', allowed_ips: '', endpoint: '', persistent_keepalive: 25,
    generate_keypair: true, private_key: '', public_key: '', dns: '', client_endpoint: ''
  })
  const [generatedConfig, setGeneratedConfig] = useState<{ config: string; privateKey: string; publicKey: string; allowedIPs: string } | null>(null)

  const [showQR, setShowQR] = useState(false)
  const [qrPeer, setQRPeer] = useState<WGPeer | null>(null)

  const [confirmDelete, setConfirmDelete] = useState<WGPeer | null>(null)
  const [confirmAction, setConfirmAction] = useState<'start' | 'stop' | 'restart' | null>(null)

  const [showPrivateKey, setShowPrivateKey] = useState<Record<string, boolean>>({})

  const fetchStatus = useCallback(async () => {
    try {
      const data = await getWGStatus()
      setWGData(data)
      setError(null)
    } catch {
      setError('Failed to load WireGuard status')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { document.title = 'SystemHelm - WireGuard' }, [])
  useEffect(() => { fetchStatus() }, [fetchStatus])

  const handleServiceControl = async (action: 'start' | 'stop' | 'restart') => {
    setConfirmAction(null)
    setActionLoading(true)
    try {
      await wgControlService(action)
      setSuccess(`WireGuard ${action}ed`)
      await fetchStatus()
    } catch (e: unknown) {
      setError((e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || `Failed to ${action} WireGuard`)
    } finally {
      setActionLoading(false)
    }
  }

  const handleAddPeer = async () => {
    setActionLoading(true)
    try {
      const result = await createWGPeer({
        ...peerForm,
        client_endpoint: peerForm.client_endpoint || wgData?.endpoint || '',
        dns: peerForm.dns || wgData?.dns || '10.9.0.1',
      })
      setGeneratedConfig({
        config: result.client_config || '',
        privateKey: result.private_key || '',
        publicKey: result.public_key || '',
        allowedIPs: result.allowed_ips || '',
      })
      setPeerForm({
        name: '', allowed_ips: '', endpoint: '', persistent_keepalive: 25,
        generate_keypair: true, private_key: '', public_key: '', dns: '', client_endpoint: ''
      })
      setShowAddPeer(false)
      setSuccess(`Peer '${peerForm.name || result.public_key?.slice(0, 8) || ''}' added`)
      await fetchStatus()
    } catch (e: unknown) {
      setError((e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || 'Failed to add peer')
    } finally {
      setActionLoading(false)
    }
  }

  const handleDeletePeer = async (peer: WGPeer) => {
    setConfirmDelete(null)
    setActionLoading(true)
    try {
      await deleteWGPeer(peer.public_key)
      setSuccess(`Peer '${peer.name || peer.public_key.slice(0, 8)}' deleted`)
      await fetchStatus()
    } catch (e: unknown) {
      setError((e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || 'Failed to delete peer')
    } finally {
      setActionLoading(false)
    }
  }

  const handleTogglePeer = async (peer: WGPeer) => {
    setActionLoading(true)
    try {
      await toggleWGPeer(peer.public_key, { enabled: !peer.enabled })
      setSuccess(`Peer '${peer.name || peer.public_key.slice(0, 8)}' ${peer.enabled ? 'disabled' : 'enabled'}`)
      await fetchStatus()
    } catch (e: unknown) {
      setError((e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || 'Failed to toggle peer')
    } finally {
      setActionLoading(false)
    }
  }

  const handleDownloadConfig = async (peer: WGPeer) => {
    try {
      const config = await getWGPeerConfig(peer.public_key)
      const blob = new Blob([config], { type: 'text/plain' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `wg-${peer.name || peer.public_key.slice(0, 8)}.conf`
      document.body.appendChild(a)
      a.click()
      document.body.removeChild(a)
      URL.revokeObjectURL(url)
    } catch {
      setError('Failed to download client config')
    }
  }

  const handleShowQR = async (peer: WGPeer) => {
    setQRPeer(peer)
    setShowQR(true)
  }

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text)
    setSuccess('Copied to clipboard')
    setTimeout(() => setSuccess(null), 2000)
  }

  const dismissMsg = () => { setError(null); setSuccess(null) }

  const formatBytes = (bytes: number) => {
    if (!bytes || bytes === 0) return '0 B'
    const k = 1024
    const sizes = ['B', 'KB', 'MB', 'GB']
    const i = Math.floor(Math.log(bytes) / Math.log(k))
    return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i]
  }

  const formatHandshake = (hs: string) => {
    if (!hs || hs === '0') return 'Never'
    const secs = Math.floor((Date.now() / 1000) - parseInt(hs))
    if (secs < 60) return `${secs}s ago`
    if (secs < 3600) return `${Math.floor(secs / 60)}m ago`
    if (secs < 86400) return `${Math.floor(secs / 3600)}h ago`
    return `${Math.floor(secs / 86400)}d ago`
  }

  if (loading) return <div className="p-6"><div className="animate-pulse h-96 bg-gray-800 rounded-xl" /></div>

  return (
    <div className="p-6 space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <h1 className="text-xl font-semibold text-white">WireGuard</h1>
        <div className="flex items-center gap-2">
          <div className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm ${wgData?.active ? 'bg-emerald-900/30 text-emerald-400 border border-emerald-800' : 'bg-gray-800 text-gray-400 border border-gray-700'}`}>
            <span className={`relative flex size-2`}>
              {wgData?.active && <span className="absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75 animate-ping" />}
              <span className={`relative inline-flex rounded-full size-2 ${wgData?.active ? 'bg-emerald-400' : 'bg-gray-500'}`} />
            </span>
            {wgData?.active ? 'Active' : 'Inactive'}
          </div>
          <button onClick={fetchStatus} disabled={actionLoading}
            className="flex items-center gap-2 px-4 py-2 bg-gray-700 hover:bg-gray-600 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-50">
            <RefreshCw size={14} className={actionLoading ? 'animate-spin' : ''} /> Refresh
          </button>
        </div>
      </div>

      {error && <div className="bg-red-900/30 border border-red-800 rounded-xl p-3 text-red-400 text-sm flex items-center gap-2"><AlertCircle size={14} className="shrink-0" /><span>{error}</span><button onClick={dismissMsg} className="ml-auto text-red-400 hover:text-red-300"><X size={14} /></button></div>}
      {success && <div className="bg-emerald-900/30 border border-emerald-800 rounded-xl p-3 text-emerald-400 text-sm flex items-center gap-2"><CheckCircle2 size={14} className="shrink-0" /><span>{success}</span><button onClick={dismissMsg} className="ml-auto text-emerald-400 hover:text-emerald-300"><X size={14} /></button></div>}

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
          <p className="text-xs text-gray-400 mb-1">Server Address</p>
          <p className="text-white font-mono text-sm">{wgData?.address || '-'}</p>
        </div>
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
          <p className="text-xs text-gray-400 mb-1">Listen Port</p>
          <p className="text-white font-mono text-sm">{wgData?.port || '-'}</p>
        </div>
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
          <p className="text-xs text-gray-400 mb-1">Endpoint</p>
          <p className="text-white font-mono text-xs truncate">{wgData?.endpoint || '-'}</p>
        </div>
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
          <p className="text-xs text-gray-400 mb-1">DNS</p>
          <p className="text-white font-mono text-sm">{wgData?.dns || '-'}</p>
        </div>
      </div>

      <div className="flex gap-2">
        {wgData?.active ? (
          <>
            <button onClick={() => setConfirmAction('stop')} disabled={actionLoading}
              className="flex items-center gap-2 px-4 py-2 bg-gray-700 hover:bg-gray-600 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-50">
              <Square size={14} /> Stop
            </button>
            <button onClick={() => setConfirmAction('restart')} disabled={actionLoading}
              className="flex items-center gap-2 px-4 py-2 bg-gray-700 hover:bg-gray-600 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-50">
              <RotateCw size={14} /> Restart
            </button>
          </>
        ) : (
          <button onClick={() => setConfirmAction('start')} disabled={actionLoading}
            className="flex items-center gap-2 px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-50">
            <Play size={14} /> Start
          </button>
        )}
        <button onClick={() => { setShowAddPeer(true); setGeneratedConfig(null) }} disabled={actionLoading}
          className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-50">
          <Plus size={14} /> Add Peer
        </button>
      </div>

      {wgData?.peers.length === 0 ? (
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-8 text-center text-gray-400">
          <p className="text-lg mb-2">No peers configured</p>
          <p className="text-sm">Click "Add Peer" to create your first client</p>
        </div>
      ) : (
        <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-800 text-gray-400">
                  <th className="text-left px-3 py-3 font-medium w-10"></th>
                  <th className="text-left px-3 py-3 font-medium">Name</th>
                  <th className="text-left px-3 py-3 font-medium">Status</th>
                  <th className="text-left px-3 py-3 font-medium hidden lg:table-cell">Public Key</th>
                  <th className="text-left px-3 py-3 font-medium">Allowed IPs</th>
                  <th className="text-left px-3 py-3 font-medium hidden md:table-cell">Last Handshake</th>
                  <th className="text-left px-3 py-3 font-medium hidden md:table-cell">Transfer</th>
                  <th className="text-right px-3 py-3 font-medium">Actions</th>
                </tr>
              </thead>
              <tbody>
                {wgData?.peers.map((peer) => {
                  const showKey = showPrivateKey[peer.public_key]
                  return (
                    <tr key={peer.public_key} className={`border-b border-gray-800/50 ${!peer.enabled ? 'opacity-40' : !peer.connected ? 'opacity-70' : 'hover:bg-gray-800/30'}`}>
                      <td className="px-3 py-3">
                        <button onClick={() => handleTogglePeer(peer)} disabled={actionLoading}
                          className={`transition-colors ${peer.enabled ? 'text-emerald-400' : 'text-gray-500'}`}
                          title={peer.enabled ? 'Disable' : 'Enable'}>
                          {peer.enabled ? <ToggleRight size={20} /> : <ToggleLeft size={20} />}
                        </button>
                      </td>
                      <td className="px-3 py-3">
                        <span className="text-white font-medium">{peer.name || 'Unnamed'}</span>
                      </td>
                      <td className="px-3 py-3">
                        {peer.connected ? (
                          <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-xs font-medium bg-emerald-400/10 text-emerald-400 border border-emerald-400/20">
                            <Wifi size={12} /> Connected
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-xs font-medium bg-gray-500/10 text-gray-500 border border-gray-500/20">
                            <WifiOff size={12} /> Disconnected
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-3 hidden lg:table-cell">
                        <div className="flex items-center gap-1">
                          <code className="text-xs font-mono text-gray-400">
                            {showKey ? peer.public_key : peer.public_key.slice(0, 8) + '...'}
                          </code>
                          <button onClick={() => setShowPrivateKey(p => ({ ...p, [peer.public_key]: !p[peer.public_key] }))}
                            className="text-gray-500 hover:text-gray-300" title={showKey ? 'Hide' : 'Show'}>
                            {showKey ? <EyeOff size={12} /> : <Eye size={12} />}
                          </button>
                        </div>
                      </td>
                      <td className="px-3 py-3">
                        <code className="text-xs font-mono text-blue-300 bg-gray-800 px-2 py-0.5 rounded">{peer.allowed_ips}</code>
                      </td>
                      <td className="px-3 py-3 text-xs text-gray-400 hidden md:table-cell">
                        {peer.latest_handshake ? formatHandshake(peer.latest_handshake) : 'Never'}
                      </td>
                      <td className="px-3 py-3 text-xs text-gray-400 hidden md:table-cell">
                        <span className="text-emerald-400">↓ {formatBytes(peer.transfer_rx || 0)}</span>
                        {' '}
                        <span className="text-blue-400">↑ {formatBytes(peer.transfer_tx || 0)}</span>
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex items-center justify-end gap-1">
                          <button onClick={() => handleShowQR(peer)}
                            className="p-1.5 text-gray-400 hover:text-cyan-400 hover:bg-gray-800 rounded transition-colors" title="QR Code">
                            <QrCode size={14} />
                          </button>
                          <button onClick={() => handleDownloadConfig(peer)}
                            className="p-1.5 text-gray-400 hover:text-blue-400 hover:bg-gray-800 rounded transition-colors" title="Download Config">
                            <Download size={14} />
                          </button>
                          <button onClick={() => copyToClipboard(peer.public_key)}
                            className="p-1.5 text-gray-400 hover:text-gray-200 hover:bg-gray-800 rounded transition-colors" title="Copy Public Key">
                            <Clipboard size={14} />
                          </button>
                          <button onClick={() => setConfirmDelete(peer)} disabled={actionLoading}
                            className="p-1.5 text-gray-400 hover:text-red-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Delete">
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

      {showAddPeer && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => { setShowAddPeer(false); setGeneratedConfig(null) }}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-lg w-full max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            {!generatedConfig ? (
              <>
                <h3 className="text-lg font-semibold text-white mb-4">Add Peer</h3>
                <div className="space-y-3">
                  <div>
                    <label className="block text-xs text-gray-400 mb-1">Name</label>
                    <input type="text" value={peerForm.name} onChange={(e) => setPeerForm({ ...peerForm, name: e.target.value })}
                      placeholder="my-device"
                      className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-blue-500" />
                  </div>
                  <div>
                    <label className="block text-xs text-gray-400 mb-1">Allowed IPs (leave blank for auto)</label>
                    <input type="text" value={peerForm.allowed_ips} onChange={(e) => setPeerForm({ ...peerForm, allowed_ips: e.target.value })}
                      placeholder="10.9.0.3/32"
                      className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-blue-500 font-mono" />
                  </div>
                  <div>
                    <label className="block text-xs text-gray-400 mb-1">Client Endpoint (leave blank for default)</label>
                    <input type="text" value={peerForm.client_endpoint} onChange={(e) => setPeerForm({ ...peerForm, client_endpoint: e.target.value })}
                      placeholder={wgData?.endpoint || 'your-domain:port'}
                      className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-blue-500 font-mono" />
                  </div>
                  <div>
                    <label className="block text-xs text-gray-400 mb-1">DNS (leave blank for default)</label>
                    <input type="text" value={peerForm.dns} onChange={(e) => setPeerForm({ ...peerForm, dns: e.target.value })}
                      placeholder={wgData?.dns || '10.9.0.1'}
                      className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-blue-500 font-mono" />
                  </div>
                  <div>
                    <label className="block text-xs text-gray-400 mb-1">Persistent Keepalive (seconds)</label>
                    <input type="number" value={peerForm.persistent_keepalive} onChange={(e) => setPeerForm({ ...peerForm, persistent_keepalive: parseInt(e.target.value) || 0 })}
                      min={0} max={65535}
                      className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
                  </div>
                </div>
                <div className="flex gap-3 justify-end mt-4">
                  <button onClick={() => setShowAddPeer(false)} className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">Cancel</button>
                  <button onClick={handleAddPeer} disabled={actionLoading || !peerForm.name.trim()}
                    className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 text-white rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50">
                    {actionLoading && <Loader2 size={14} className="animate-spin" />}
                    Add Peer
                  </button>
                </div>
              </>
            ) : (
              <>
                <h3 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
                  <CheckCircle2 size={20} className="text-emerald-400" />
                  Peer Created
                </h3>
                <div className="space-y-3">
                  <div className="bg-gray-800 rounded-lg p-3">
                    <p className="text-xs text-gray-400 mb-1">Client Configuration</p>
                    <pre className="text-xs font-mono text-gray-300 whitespace-pre-wrap break-all max-h-48 overflow-y-auto">{generatedConfig.config}</pre>
                    <button onClick={() => copyToClipboard(generatedConfig.config)}
                      className="mt-2 flex items-center gap-1 text-xs text-blue-400 hover:text-blue-300">
                      <Clipboard size={12} /> Copy Config
                    </button>
                  </div>
                  <div className="bg-gray-800 rounded-lg p-3">
                    <p className="text-xs text-gray-400 mb-1">Private Key (save securely!)</p>
                    <code className="text-xs font-mono text-red-300 break-all">{generatedConfig.privateKey}</code>
                    <button onClick={() => copyToClipboard(generatedConfig.privateKey)}
                      className="mt-2 flex items-center gap-1 text-xs text-blue-400 hover:text-blue-300">
                      <Clipboard size={12} /> Copy Private Key
                    </button>
                  </div>
                </div>
                <div className="flex gap-3 justify-end mt-4">
                  <button onClick={() => { setShowAddPeer(false); setGeneratedConfig(null) }}
                    className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 text-white rounded-lg transition-colors">
                    Done
                  </button>
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {showQR && qrPeer && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => { setShowQR(false); setQRPeer(null) }}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-sm w-full" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-semibold text-white mb-4">QR Code: {qrPeer.name || qrPeer.public_key.slice(0, 8)}</h3>
            <div className="bg-white rounded-lg p-4 flex items-center justify-center">
              <img src={getWGPeerQR(qrPeer.public_key)} alt="WireGuard QR" className="max-w-full h-auto" />
            </div>
            <p className="text-xs text-gray-400 mt-3 text-center">Scan with WireGuard mobile app</p>
            <div className="flex justify-end mt-4">
              <button onClick={() => { setShowQR(false); setQRPeer(null) }}
                className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {confirmDelete && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setConfirmDelete(null)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-sm w-full" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-semibold text-white mb-2">Delete Peer</h3>
            <p className="text-gray-400 text-sm mb-4">Remove <code className="text-white bg-gray-800 px-1.5 py-0.5 rounded">{confirmDelete.name || confirmDelete.public_key.slice(0, 8)}</code>?</p>
            <div className="flex gap-3 justify-end">
              <button onClick={() => setConfirmDelete(null)} className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">Cancel</button>
              <button onClick={() => handleDeletePeer(confirmDelete)}
                className="px-4 py-2 text-sm bg-red-600 hover:bg-red-700 text-white rounded-lg transition-colors">Delete</button>
            </div>
          </div>
        </div>
      )}

      {confirmAction && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setConfirmAction(null)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-sm w-full" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-semibold text-white mb-2">Confirm</h3>
            <p className="text-gray-400 text-sm mb-4">{confirmAction} the WireGuard interface?</p>
            <div className="flex gap-3 justify-end">
              <button onClick={() => setConfirmAction(null)} className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">Cancel</button>
              <button onClick={() => handleServiceControl(confirmAction)}
                className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 text-white rounded-lg transition-colors">Confirm</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
