import { useState, useEffect, useCallback, useRef } from 'react'
import { getAptUpdates, runAptUpdate, getAptUpgradeStatus, checkAptLock, streamAptUpgrade, streamAptUpgradeSelected } from '../lib/api'
import type { AptUpdateStatus, AptUpgradeEvent, AptUpgradeStatus, AptLockStatus } from '../types/api'
import { RefreshCw, Download, ArrowUpCircle, AlertTriangle, Terminal, CheckSquare, Square } from 'lucide-react'

export default function AptPage() {
  const [updates, setUpdates] = useState<AptUpdateStatus | null>(null)
  const [loading, setLoading] = useState(true)
  const [actionLoading, setActionLoading] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [showUpgradeConfirm, setShowUpgradeConfirm] = useState(false)
  const [upgradeOutput, setUpgradeOutput] = useState<string[]>([])
  const [upgradeProgress, setUpgradeProgress] = useState({ current: 0, total: 0 })
  const [selectedPackages, setSelectedPackages] = useState<Set<string>>(new Set())
  const [aptLock, setAptLock] = useState<AptLockStatus | null>(null)
  const [isUpgradeRunning, setIsUpgradeRunning] = useState(false)
  const [upgradeScope, setUpgradeScope] = useState<'all' | 'selected' | null>(null)
  const outputRef = useRef<HTMLDivElement>(null)
  const evtSourceRef = useRef<EventSource | null>(null)
  // Latest upgradeProgress.total for the SSE completion handler below. Read via
  // ref so the effect doesn't resubscribe (and restart the stream) on every
  // progress tick.
  const upgradeProgressTotalRef = useRef(upgradeProgress.total)
  upgradeProgressTotalRef.current = upgradeProgress.total

  const fetchUpdates = useCallback(async () => {
    try {
      const data = await getAptUpdates()
      setUpdates(data)
      setError(null)
    } catch {
      setError('Failed to check for updates')
    } finally {
      setLoading(false)
    }
  }, [])

  const getUpgradeStatus = useCallback(async () => {
    try {
      const status: AptUpgradeStatus = await getAptUpgradeStatus()
      if (status.running) {
        setIsUpgradeRunning(true)
        setActionLoading('upgrade')
      }
    } catch {
      // Non-critical: page remains usable, user can retry via refresh
    }
  }, [])

  const getLockStatus = useCallback(async () => {
    try {
      const lock: AptLockStatus = await checkAptLock()
      setAptLock(lock)
    } catch {
      // Non-critical: apt lock guard will default to safe state
    }
  }, [])

  useEffect(() => { document.title = 'SystemHelm - Updates' }, [])

  useEffect(() => {
    Promise.all([fetchUpdates(), getUpgradeStatus(), getLockStatus()])
  }, [fetchUpdates, getUpgradeStatus, getLockStatus])

  useEffect(() => {
    if (outputRef.current) {
      outputRef.current.scrollTop = outputRef.current.scrollHeight
    }
  }, [upgradeOutput])

  useEffect(() => {
    if (isUpgradeRunning && upgradeScope) {
      let cancelled = false
      const scope = upgradeScope
      const pkgs = Array.from(selectedPackages)
      const connect = scope === 'selected'
        ? streamAptUpgradeSelected(pkgs)
        : streamAptUpgrade()
      connect.then((evtSource) => {
        if (cancelled) {
          evtSource.close()
          return
        }
        evtSourceRef.current = evtSource

        evtSource.onmessage = (event) => {
          const data: AptUpgradeEvent = JSON.parse(event.data)
          if (data.line) {
            setUpgradeOutput((prev) => [...prev, data.line!])
          }
          if (data.current !== undefined && data.total !== undefined) {
            setUpgradeProgress({ current: data.current, total: data.total })
          }
          if (data.done) {
            evtSource.close()
            evtSourceRef.current = null
            setIsUpgradeRunning(false)
            setUpgradeScope(null)
            setActionLoading(null)
            if (data.returncode === 0) {
              setSuccess(`${data.total || upgradeProgressTotalRef.current} package(s) upgraded successfully`)
              if (scope === 'selected') setSelectedPackages(new Set())
              fetchUpdates()
            } else {
              setError(data.error || 'Upgrade failed with errors')
            }
          }
        }

        evtSource.onerror = () => {
          evtSource.close()
          evtSourceRef.current = null
          setIsUpgradeRunning(false)
          setUpgradeScope(null)
          setActionLoading(null)
          setError('Upgrade connection lost — check server logs for details')
        }
      }).catch(() => {
        if (!cancelled) {
          setIsUpgradeRunning(false)
          setUpgradeScope(null)
          setActionLoading(null)
          setError('Session expired — please log in again to upgrade')
        }
      })

      return () => {
        cancelled = true
        evtSourceRef.current?.close()
        evtSourceRef.current = null
      }
    }
  }, [isUpgradeRunning, upgradeScope, selectedPackages, fetchUpdates])

  const handleRefresh = async () => {
    setLoading(true)
    await Promise.all([fetchUpdates(), getUpgradeStatus(), getLockStatus()])
  }

  const handleUpdate = async () => {
    if (aptLock?.locked) {
      setError('Another apt/dpkg process is running. Please wait for it to finish.')
      return
    }
    setActionLoading('update')
    setUpgradeOutput([])
    setUpgradeProgress({ current: 0, total: 0 })
    setError(null)
    setSuccess(null)
    try {
      await runAptUpdate()
      setSuccess('Package lists updated')
      await fetchUpdates()
    } catch {
      setError('Failed to update package lists')
    } finally {
      setActionLoading(null)
    }
  }

  const handleUpgrade = async () => {
    setShowUpgradeConfirm(false)
    setUpgradeOutput([])
    setUpgradeProgress({ current: 0, total: 0 })
    setError(null)
    setSuccess(null)
    setActionLoading('upgrade')
    setUpgradeScope('all')
    setIsUpgradeRunning(true)
  }

  const handleUpgradeSelected = async () => {
    if (selectedPackages.size === 0 || aptLock?.locked) return
    setShowUpgradeConfirm(false)
    setUpgradeOutput([])
    setUpgradeProgress({ current: 0, total: 0 })
    setError(null)
    setSuccess(null)
    setActionLoading('upgrade')
    setUpgradeScope('selected')
    setIsUpgradeRunning(true)
  }

  const toggleSelectAll = () => {
    if (!updates) return
    if (selectedPackages.size === updates.packages.length) {
      setSelectedPackages(new Set())
    } else {
      setSelectedPackages(new Set(updates.packages.map((p) => p.name)))
    }
  }

  const togglePackage = (name: string) => {
    setSelectedPackages((prev) => {
      const next = new Set(prev)
      if (next.has(name)) {
        next.delete(name)
      } else {
        next.add(name)
      }
      return next
    })
  }

  const allSelected = updates && updates.packages.length > 0 && selectedPackages.size === updates.packages.length
  const isUpgradeInProgress = actionLoading === 'upgrade'
  const isDisabled = actionLoading != null

  if (loading && !updates) return <div className="p-6"><div className="animate-pulse h-96 bg-gray-800 rounded-xl" /></div>

  return (
    <div className="p-6 space-y-4">
      <h1 className="text-xl font-semibold text-white">Package Updates</h1>

      {aptLock?.locked && (
        <div className="bg-amber-900/30 border border-amber-800 rounded-xl p-3 flex items-start gap-2">
          <AlertTriangle size={16} className="text-amber-400 mt-0.5 shrink-0" />
          <div>
            <p className="text-amber-400 text-sm font-medium">Another apt/dpkg process is running</p>
            <p className="text-amber-500/80 text-xs mt-1">
              {aptLock.processes.map((p) => `PID ${p.pid}: ${p.command}`).join(', ')}
            </p>
            <p className="text-amber-500/60 text-xs mt-1">Please wait for it to finish before updating or upgrading.</p>
          </div>
        </div>
      )}

      {isUpgradeRunning && !upgradeOutput.length && (
        <div className="bg-blue-900/30 border border-blue-800 rounded-xl p-3 flex items-center gap-2">
          <Terminal size={16} className="text-blue-400 shrink-0" />
          <p className="text-blue-400 text-sm">Upgrade in progress — {upgradeProgress.current} / {upgradeProgress.total || '?'} packages processed</p>
        </div>
      )}

      {error && <div className="bg-red-900/30 border border-red-800 rounded-xl p-3 text-red-400 text-sm">{error}</div>}
      {success && <div className="bg-emerald-900/30 border border-emerald-800 rounded-xl p-3 text-emerald-400 text-sm">{success}</div>}

      <div className="bg-gray-900 border border-gray-800 rounded-xl p-6">
        <div className="flex items-center justify-between mb-4">
          <div>
            <h2 className="text-lg font-medium text-white">
              {updates!.update_available > 0 ? `${updates!.update_available} packages can be upgraded` : 'All packages up to date'}
            </h2>
          </div>
          <button onClick={handleRefresh} disabled={isDisabled}
            className="p-2 text-gray-400 hover:text-white hover:bg-gray-800 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed" title="Check for updates">
            <RefreshCw size={18} className={isDisabled ? '' : (loading ? 'animate-spin' : '')} />
          </button>
        </div>

        <div className="flex flex-wrap gap-3 mb-6">
          <button onClick={handleUpdate} disabled={isDisabled || aptLock?.locked}
            className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 disabled:bg-blue-800 disabled:cursor-not-allowed text-white text-sm font-medium rounded-lg transition-colors">
            <Download size={16} />{actionLoading === 'update' ? 'Updating...' : 'Update Package Lists'}
          </button>
          {selectedPackages.size > 0 && (
            <button onClick={handleUpgradeSelected} disabled={isUpgradeInProgress || aptLock?.locked || selectedPackages.size === 0}
              className="flex items-center gap-2 px-4 py-2 bg-emerald-600 hover:bg-emerald-700 disabled:bg-emerald-800 disabled:cursor-not-allowed text-white text-sm font-medium rounded-lg transition-colors">
              <ArrowUpCircle size={16} />{isUpgradeInProgress ? 'Upgrading...' : `Upgrade Selected (${selectedPackages.size})`}
            </button>
          )}
          <button onClick={() => setShowUpgradeConfirm(true)} disabled={isUpgradeInProgress || updates!.update_available === 0 || aptLock?.locked}
            className="flex items-center gap-2 px-4 py-2 bg-amber-600 hover:bg-amber-700 disabled:bg-amber-800 disabled:cursor-not-allowed text-white text-sm font-medium rounded-lg transition-colors">
            <ArrowUpCircle size={16} />{isUpgradeInProgress ? 'Upgrading...' : 'Upgrade All'}
          </button>
        </div>

        {isUpgradeInProgress && upgradeProgress.total > 0 && (
          <div className="mb-4">
            <div className="flex items-center justify-between text-sm text-gray-400 mb-1">
              <span>{upgradeProgress.current} / {upgradeProgress.total} packages</span>
              <span>{upgradeProgress.total > 0 ? Math.round((upgradeProgress.current / upgradeProgress.total) * 100) : 0}%</span>
            </div>
            <div className="w-full bg-gray-800 rounded-full h-2 overflow-hidden">
              <div className="bg-amber-600 h-full rounded-full transition-all duration-300"
                style={{ width: `${upgradeProgress.total > 0 ? (upgradeProgress.current / upgradeProgress.total) * 100 : 0}%` }} />
            </div>
          </div>
        )}

        {upgradeOutput.length > 0 && (
          <div className="mb-4 border border-gray-800 rounded-lg overflow-hidden">
            <div className="flex items-center gap-2 px-3 py-2 bg-gray-800/50 text-gray-400 text-xs">
              <Terminal size={14} />
              <span>Upgrade Output</span>
            </div>
            <div ref={outputRef} className="max-h-64 overflow-y-auto p-3 bg-black/40 font-mono text-xs text-gray-300 leading-relaxed">
              {upgradeOutput.map((line, i) => (
                <div key={i} className="whitespace-pre-wrap">{line}</div>
              ))}
            </div>
          </div>
        )}

        {updates!.packages.length > 0 && (
          <div className="border border-gray-800 rounded-lg overflow-hidden">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-800 text-gray-400">
                  <th className="text-left px-2 py-2.5 font-medium w-8">
                    <button onClick={toggleSelectAll} disabled={isUpgradeInProgress}
                      className="text-gray-400 hover:text-white disabled:opacity-50 disabled:cursor-not-allowed">
                      {allSelected ? <CheckSquare size={16} /> : <Square size={16} />}
                    </button>
                  </th>
                  <th className="text-left px-4 py-2.5 font-medium">Package</th>
                  <th className="text-left px-4 py-2.5 font-medium hidden sm:table-cell">Current</th>
                  <th className="text-left px-4 py-2.5 font-medium">Candidate</th>
                </tr>
              </thead>
              <tbody>
                {updates!.packages.map((pkg) => (
                  <tr key={pkg.name} className="border-b border-gray-800/50 hover:bg-gray-800/30">
                    <td className="px-2 py-2">
                      <button onClick={() => togglePackage(pkg.name)} disabled={isUpgradeInProgress}
                        className="text-gray-400 hover:text-white disabled:opacity-50 disabled:cursor-not-allowed">
                        {selectedPackages.has(pkg.name) ? <CheckSquare size={16} /> : <Square size={16} />}
                      </button>
                    </td>
                    <td className="px-4 py-2 text-white font-mono text-xs">{pkg.name}</td>
                    <td className="px-4 py-2 text-gray-500 font-mono text-xs hidden sm:table-cell">{pkg.current_version}</td>
                    <td className="px-4 py-2 text-emerald-400 font-mono text-xs">{pkg.candidate_version}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {showUpgradeConfirm && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowUpgradeConfirm(false)}>
          <div className="bg-gray-900 border border-amber-700/50 rounded-xl p-6 max-w-sm w-full" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center gap-2 mb-3">
              <AlertTriangle size={20} className="text-amber-400" />
              <h3 className="text-lg font-semibold text-white">Upgrade All Packages</h3>
            </div>
            <p className="text-gray-400 text-sm mb-4">This will upgrade {updates!.update_available} package(s). This action cannot be undone.</p>
            <div className="flex gap-3 justify-end">
              <button onClick={() => setShowUpgradeConfirm(false)} className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">Cancel</button>
              <button onClick={handleUpgrade}
                className="px-4 py-2 text-sm bg-amber-600 hover:bg-amber-700 text-white rounded-lg transition-colors">Upgrade All</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
