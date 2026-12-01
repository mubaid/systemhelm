import { useState, useEffect, useCallback } from 'react'
import { getStorage, getSmartInfo } from '../lib/api'
import type { StorageInfo, SmartDeviceInfo } from '../types/api'
import { HardDrive, Usb, AlertCircle, Activity, Thermometer, Clock, CheckCircle2, XCircle, Info, ChevronRight, X, FolderOpen, Layers, Cpu } from 'lucide-react'

function formatBytes(bytes: number): string {
  if (bytes === 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  const i = Math.floor(Math.log(bytes) / Math.log(1024))
  return `${(bytes / Math.pow(1024, i)).toFixed(1)} ${units[i]}`
}

export default function StoragePage() {
  const [storage, setStorage] = useState<StorageInfo | null>(null)
  const [smart, setSmart] = useState<SmartDeviceInfo[]>([])
  const [loading, setLoading] = useState(true)
  const [smartLoading, setSmartLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [selectedDisk, setSelectedDisk] = useState<SmartDeviceInfo | null>(null)

  const fetchStorage = useCallback(async () => {
    try {
      const data = await getStorage()
      setStorage(data)
      setError(null)
    } catch {
      setError('Failed to load storage info')
    } finally {
      setLoading(false)
    }
  }, [])

  const fetchSmart = useCallback(async () => {
    try {
      const data = await getSmartInfo()
      setSmart(data)
    } catch {
      // SMART might fail or not be installed, we fail silently to not block the main page
    } finally {
      setSmartLoading(false)
    }
  }, [])

  useEffect(() => { document.title = 'SystemHelm - Storage' }, [])
  useEffect(() => { 
    fetchStorage()
    fetchSmart()
  }, [fetchStorage, fetchSmart])

  if (loading) return <div className="p-6"><div className="animate-pulse h-96 bg-gray-800 rounded-xl" /></div>
  if (!storage) return <div className="p-6"><div className="bg-red-900/30 border border-red-800 rounded-xl p-4 text-red-400">{error}</div></div>

  return (
    <div className="p-6 space-y-8 max-w-7xl mx-auto">
      <div>
        <h1 className="text-2xl font-bold text-white flex items-center gap-2 mb-1">
          <HardDrive className="text-blue-500" />
          Storage &amp; Mounts
        </h1>
        <p className="text-gray-400">View file systems, disk health, and attached USB devices.</p>
      </div>

      {error && <div className="bg-red-900/30 border border-red-800 rounded-xl p-4 text-red-400 text-sm flex items-center gap-3"><AlertCircle size={18} className="shrink-0" /><span>{error}</span></div>}

      {/* S.M.A.R.T Disk Health Section */}
      {!smartLoading && smart.length > 0 && (
        <div className="space-y-4">
          <h2 className="text-lg font-medium text-white flex items-center gap-2">
            <Activity size={18} className="text-emerald-400" />
            Physical Disks & Health
          </h2>
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
            {smart.map((disk, i) => {
              const isMdraid = disk.device_type === 'mdraid'
              const isMmc = disk.device_type === 'mmc'
              const isNvme = disk.device_type === 'nvme'
              const TypeIcon = isMdraid ? Layers : isMmc ? Cpu : HardDrive

              return (
              <div key={i} className="bg-gray-900 border border-gray-800 rounded-xl p-5 flex flex-col">
                <div className="flex items-start justify-between mb-4">
                  <div>
                    <div className="flex items-center gap-2">
                      <TypeIcon size={18} className="text-gray-400" />
                      <span className="text-lg font-semibold text-white font-mono">{disk.name}</span>
                      <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${
                        isMdraid ? 'bg-purple-900/30 text-purple-400 border border-purple-800/50' :
                        isMmc ? 'bg-cyan-900/30 text-cyan-400 border border-cyan-800/50' :
                        isNvme ? 'bg-indigo-900/30 text-indigo-400 border border-indigo-800/50' :
                        'bg-gray-800 text-gray-400 border border-gray-700'
                      }`}>
                        {isMdraid ? 'RAID' : isMmc ? 'eMMC' : isNvme ? 'NVMe' : 'ATA'}
                      </span>
                    </div>
                    <p className="text-sm text-gray-400 mt-1">{disk.model}</p>
                  </div>
                  {isMdraid ? (
                    disk.degraded !== null && disk.degraded > 0 ? (
                      <span className="flex items-center gap-1.5 px-3 py-1 bg-red-900/30 border border-red-800/50 text-red-400 rounded-full text-xs font-medium shrink-0">
                        <AlertCircle size={14} /> DEGRADED
                      </span>
                    ) : (
                      <span className="flex items-center gap-1.5 px-3 py-1 bg-emerald-900/30 border border-emerald-800/50 text-emerald-400 rounded-full text-xs font-medium shrink-0">
                        <CheckCircle2 size={14} /> HEALTHY
                      </span>
                    )
                  ) : disk.smart_status === 'PASSED' ? (
                    <span className="flex items-center gap-1.5 px-3 py-1 bg-emerald-900/30 border border-emerald-800/50 text-emerald-400 rounded-full text-xs font-medium shrink-0">
                      <CheckCircle2 size={14} /> HEALTHY
                    </span>
                  ) : disk.smart_status === 'FAILED' || disk.smart_status === 'DEGRADED' ? (
                    <span className="flex items-center gap-1.5 px-3 py-1 bg-red-900/30 border border-red-800/50 text-red-400 rounded-full text-xs font-medium shrink-0">
                      <XCircle size={14} /> FAILING
                    </span>
                  ) : (
                    <span className="flex items-center gap-1.5 px-3 py-1 bg-gray-800 border border-gray-700 text-gray-400 rounded-full text-xs font-medium shrink-0">
                      <Info size={14} /> {disk.smart_status || 'UNKNOWN'}
                    </span>
                  )}
                </div>

                {disk.error_message ? (
                  <div className="text-sm text-amber-500 bg-amber-500/10 p-3 rounded-lg flex items-center gap-2 mt-auto">
                    <AlertCircle size={16} /> {disk.error_message}
                  </div>
                ) : isMdraid ? (
                  <>
                    <div className="grid grid-cols-2 sm:grid-cols-3 gap-4 mb-5 flex-1 bg-gray-950/50 p-4 rounded-lg border border-gray-800/50">
                      <div>
                        <p className="text-xs text-gray-500 mb-1">RAID Level</p>
                        <p className="text-sm font-medium text-white">{disk.raid_level || 'N/A'}</p>
                      </div>
                      <div>
                        <p className="text-xs text-gray-500 mb-1">Devices</p>
                        <p className="text-sm font-medium text-white">{disk.raid_disks ?? 'N/A'} {disk.degraded !== null && disk.degraded > 0 ? <span className="text-red-400">({disk.degraded} degraded)</span> : ''}</p>
                      </div>
                      <div>
                        <p className="text-xs text-gray-500 mb-1">State</p>
                        <p className="text-sm font-medium text-white capitalize">{disk.array_state || 'N/A'}</p>
                      </div>
                      <div>
                        <p className="text-xs text-gray-500 mb-1">Sync</p>
                        <p className="text-sm font-medium text-white">{disk.sync_action || 'N/A'}{disk.sync_progress !== null && disk.sync_progress > 0 ? ` (${disk.sync_progress}%)` : ''}</p>
                      </div>
                      <div>
                        <p className="text-xs text-gray-500 mb-1">Capacity</p>
                        <p className="text-sm font-medium text-white">{formatBytes(disk.capacity_bytes)}</p>
                      </div>
                      <div className="min-w-0">
                        <p className="text-xs text-gray-500 mb-1">Components</p>
                        <p className="text-sm font-medium text-white truncate" title={disk.md_components.join(', ')}>{disk.md_components.length > 0 ? disk.md_components.join(', ') : 'N/A'}</p>
                      </div>
                    </div>
                    {disk.md_components.length > 0 && disk.degraded !== null && disk.degraded > 0 && (
                      <div className="mb-4 text-xs text-red-400 bg-red-900/20 border border-red-800/30 rounded-lg p-3 flex items-center gap-2">
                        <AlertCircle size={14} className="shrink-0" />
                        {disk.degraded} of {disk.raid_disks} device{disk.degraded > 1 ? 's' : ''} in degraded state
                      </div>
                    )}
                  </>
                ) : isMmc ? (
                  <>
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 mb-5 flex-1 bg-gray-950/50 p-4 rounded-lg border border-gray-800/50">
                      <div>
                        <p className="text-xs text-gray-500 mb-1">Capacity</p>
                        <p className="text-sm font-medium text-white">{formatBytes(disk.capacity_bytes)}</p>
                      </div>
                      <div>
                        <p className="text-xs text-gray-500 mb-1">Lifetime (Typical)</p>
                        <p className="text-sm font-medium text-white">{disk.lifetime_typical || 'N/A'}</p>
                      </div>
                      <div>
                        <p className="text-xs text-gray-500 mb-1">Lifetime (Best)</p>
                        <p className="text-sm font-medium text-white">{disk.lifetime_best || 'N/A'}</p>
                      </div>
                      <div>
                        <p className="text-xs text-gray-500 mb-1">Pre EOL</p>
                        <p className={`text-sm font-medium ${disk.pre_eol_info?.toLowerCase().includes('urgent') ? 'text-red-400' : disk.pre_eol_info?.toLowerCase().includes('warning') ? 'text-amber-400' : 'text-white'}`}>
                          {disk.pre_eol_info || 'N/A'}
                        </p>
                      </div>
                    </div>
                    {disk.pre_eol_info?.toLowerCase().includes('urgent') && (
                      <div className="mb-4 text-xs text-red-400 bg-red-900/20 border border-red-800/30 rounded-lg p-3 flex items-center gap-2">
                        <AlertCircle size={14} className="shrink-0" />
                        eMMC device is nearing end of life — consider replacing
                      </div>
                    )}
                  </>
                ) : (
                  <>
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 mb-5 flex-1 bg-gray-950/50 p-4 rounded-lg border border-gray-800/50">
                      <div>
                        <p className="text-xs text-gray-500 mb-1">Capacity</p>
                        <p className="text-sm font-medium text-white">{formatBytes(disk.capacity_bytes)}</p>
                      </div>
                      <div>
                        <p className="text-xs text-gray-500 mb-1 flex items-center gap-1"><Thermometer size={12}/> Temp</p>
                        <p className="text-sm font-medium text-white">{disk.temperature_c !== null ? `${disk.temperature_c} °C` : 'N/A'}</p>
                      </div>
                      <div>
                        <p className="text-xs text-gray-500 mb-1 flex items-center gap-1"><Clock size={12}/> Power On</p>
                        <p className="text-sm font-medium text-white">{disk.power_on_hours !== null ? `${disk.power_on_hours} hrs` : 'N/A'}</p>
                      </div>
                      <div className="min-w-0">
                        <p className="text-xs text-gray-500 mb-1">Firmware</p>
                        <p className="text-sm font-medium text-white truncate" title={disk.firmware}>{disk.firmware}</p>
                      </div>
                    </div>
                    
                    <button 
                      onClick={() => setSelectedDisk(disk)}
                      disabled={disk.attributes.length === 0}
                      className="mt-auto w-full py-2.5 bg-gray-800 hover:bg-gray-700 text-sm text-white font-medium rounded-lg transition-colors flex items-center justify-center gap-2 disabled:opacity-50 disabled:cursor-not-allowed border border-gray-700/50"
                    >
                      View S.M.A.R.T. Attributes <ChevronRight size={16} />
                    </button>
                  </>
                )}
              </div>
              )
            })}
          </div>
        </div>
      )}

      {/* Existing Mounts Section */}
      <div className="space-y-4 pt-4 border-t border-gray-800/50">
        <h2 className="text-lg font-medium text-white flex items-center gap-2">
          <FolderOpen size={18} className="text-blue-400" />
          Mounted Filesystems
        </h2>
        {storage.mounts.length === 0 ? (
          <div className="bg-gray-900 border border-gray-800 rounded-xl p-8 text-center text-gray-400">
            <p>No mounted drives detected</p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {storage.mounts.map((m, i) => (
              <div key={i} className="bg-gray-900 border border-gray-800 rounded-xl p-5 hover:border-gray-700 transition-colors">
                <div className="flex items-center justify-between mb-3">
                  <div className="flex items-center gap-2">
                    <span className="text-white font-mono text-sm truncate max-w-[200px]" title={m.device}>{m.device}</span>
                  </div>
                  {m.is_usb && (
                    <span className="flex items-center gap-1 px-2 py-0.5 bg-blue-900/30 border border-blue-800/50 rounded-full text-xs text-blue-400">
                      <Usb size={10} /> USB
                    </span>
                  )}
                </div>
                <div className="text-xs text-gray-400 mb-4 flex items-center gap-2">
                  <span className="bg-gray-800 px-2 py-1 rounded font-mono text-gray-300">{m.fstype}</span>
                  <span>mounted at</span>
                  <code className="text-amber-400 truncate" title={m.mountpoint}>{m.mountpoint}</code>
                </div>
                <div className="space-y-2">
                  <div className="flex justify-between text-xs font-medium">
                    <span className="text-gray-400">Storage Used</span>
                    <span className="text-white">{formatBytes(m.used)} / {formatBytes(m.total)}</span>
                  </div>
                  <div className="w-full bg-gray-950 rounded-full h-2.5 border border-gray-800 overflow-hidden">
                    <div className={`h-full transition-all ${
                      m.percent > 90 ? 'bg-red-500' : m.percent > 75 ? 'bg-amber-500' : 'bg-blue-500'
                    }`} style={{ width: `${m.percent}%` }} />
                  </div>
                  <div className="flex justify-between text-xs">
                    <span className="text-gray-500">{m.percent.toFixed(1)}% used</span>
                    <span className="text-gray-500">{formatBytes(m.free)} free</span>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Existing USB Devices Section */}
      {storage.usb_devices.length > 0 && (
        <div className="space-y-4 pt-4 border-t border-gray-800/50">
          <h2 className="text-lg font-medium text-white flex items-center gap-2">
            <Usb size={18} className="text-blue-400" />
            USB Devices
          </h2>
          <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-800 text-gray-400 bg-gray-900/50">
                  <th className="text-left px-5 py-3 font-medium">Device</th>
                  <th className="text-left px-5 py-3 font-medium hidden sm:table-cell">Vendor</th>
                  <th className="text-left px-5 py-3 font-medium hidden md:table-cell">Product</th>
                </tr>
              </thead>
              <tbody>
                {storage.usb_devices.map((d, i) => (
                  <tr key={i} className="border-b border-gray-800/50 hover:bg-gray-800/30 transition-colors">
                    <td className="px-5 py-4 text-white font-mono text-xs">{d.name || 'Unknown'}</td>
                    <td className="px-5 py-4 text-gray-400 hidden sm:table-cell">{d.vendor}</td>
                    <td className="px-5 py-4 text-gray-400 hidden md:table-cell">{d.product}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* S.M.A.R.T Attributes Modal */}
      {selectedDisk && (
        <div className="fixed inset-0 bg-black/60 backdrop-blur-sm flex items-center justify-center z-50 p-4" onClick={() => setSelectedDisk(null)}>
          <div className="bg-gray-900 border border-gray-800 rounded-xl max-w-4xl w-full shadow-2xl overflow-hidden flex flex-col max-h-[90vh]" onClick={(e) => e.stopPropagation()}>
            <div className="p-6 border-b border-gray-800 flex items-center justify-between shrink-0 bg-gray-900">
              <div>
                <h3 className="text-xl font-bold text-white flex items-center gap-2">
                  <Activity className="text-emerald-400" size={20} />
                  S.M.A.R.T. Attributes
                </h3>
                <p className="text-sm text-gray-400 mt-1">Detailed health metrics for <span className="font-mono text-gray-300">{selectedDisk.name}</span></p>
              </div>
              <button onClick={() => setSelectedDisk(null)} className="p-2 text-gray-400 hover:text-white hover:bg-gray-800 rounded-lg transition-colors">
                <X size={20} />
              </button>
            </div>
            
            <div className="overflow-y-auto p-0 bg-gray-950">
              <table className="w-full text-sm text-left">
                <thead className="bg-gray-900 sticky top-0 border-b border-gray-800 text-gray-400 text-xs uppercase tracking-wider z-10 shadow-sm">
                  <tr>
                    <th className="px-6 py-4 font-medium">ID</th>
                    <th className="px-6 py-4 font-medium">Attribute Name</th>
                    <th className="px-6 py-4 font-medium hidden sm:table-cell">Value</th>
                    <th className="px-6 py-4 font-medium hidden md:table-cell">Worst</th>
                    <th className="px-6 py-4 font-medium hidden md:table-cell">Threshold</th>
                    <th className="px-6 py-4 font-medium">Raw Value</th>
                    <th className="px-6 py-4 font-medium">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-800/50">
                  {selectedDisk.attributes.map((attr) => (
                    <tr key={attr.id || attr.name} className={`hover:bg-gray-800/50 transition-colors ${attr.failed ? 'bg-red-900/20' : ''}`}>
                      <td className="px-6 py-3 font-mono text-gray-500 text-xs">{attr.id || '-'}</td>
                      <td className="px-6 py-3 font-medium text-gray-300 capitalize">{attr.name.replace(/_/g, ' ')}</td>
                      <td className="px-6 py-3 text-gray-400 hidden sm:table-cell">{attr.value}</td>
                      <td className="px-6 py-3 text-gray-400 hidden md:table-cell">{attr.worst}</td>
                      <td className="px-6 py-3 text-gray-400 hidden md:table-cell">{attr.thresh}</td>
                      <td className="px-6 py-3 font-mono text-amber-400/90 text-xs">{attr.raw_string}</td>
                      <td className="px-6 py-3">
                        {attr.failed ? (
                          <span className="flex items-center gap-1.5 text-xs font-bold text-red-400">
                            <AlertCircle size={14} /> FAILING
                          </span>
                        ) : (
                          <span className="text-xs font-medium text-gray-500">OK</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
