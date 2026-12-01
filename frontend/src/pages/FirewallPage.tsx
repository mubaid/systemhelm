import { useState, useEffect, useCallback } from 'react'
import { api } from '../lib/api'
import type { FirewallResponse } from '../types/api'
import { PageHeader, Alert, Spinner, ConfirmModal, EmptyState, getErrorDetail } from '../components/ui'
import {
  Shield,
  ShieldCheck,
  ShieldOff,
  Plus,
  Trash2,
  AlertTriangle,
  Loader2,
  ToggleLeft,
  ToggleRight,
} from 'lucide-react'

interface FirewallForm {
  port: string
  protocol: 'any' | 'tcp' | 'udp'
  action: 'allow' | 'deny' | 'reject' | 'limit'
  from_: string
}

const actionColors: Record<string, string> = {
  allow: 'bg-emerald-900/50 text-emerald-400 border-emerald-800',
  deny: 'bg-red-900/50 text-red-400 border-red-800',
  reject: 'bg-amber-900/50 text-amber-400 border-amber-800',
  limit: 'bg-blue-900/50 text-blue-400 border-blue-800',
}

export default function FirewallPage() {
  const [data, setData] = useState<FirewallResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [actionLoading, setActionLoading] = useState(false)
  const [showForm, setShowForm] = useState(false)
  const [showDeleteConfirm, setShowDeleteConfirm] = useState<number | null>(null)
  const [showResetConfirm, setShowResetConfirm] = useState(false)
  const [form, setForm] = useState<FirewallForm>({
    port: '',
    protocol: 'any',
    action: 'allow',
    from_: 'any',
  })

  const fetchFirewall = useCallback(async () => {
    try {
      const res = await api.get<FirewallResponse>('/firewall')
      setData(res.data)
      setError(null)
    } catch {
      setError('Failed to load firewall status')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    document.title = 'SystemHelm - Firewall'
  }, [])

  useEffect(() => {
    fetchFirewall()
  }, [fetchFirewall])

  const dismissMsg = () => {
    setError(null)
    setSuccess(null)
  }

  const handleToggle = async () => {
    setActionLoading(true)
    try {
      if (data?.status.enabled) {
        await api.post('/firewall/disable')
        setSuccess('Firewall disabled')
      } else {
        await api.post('/firewall/enable')
        setSuccess('Firewall enabled')
      }
      await fetchFirewall()
    } catch (err: unknown) {
      setError(getErrorDetail(err, 'Failed to toggle firewall'))
    } finally {
      setActionLoading(false)
    }
  }

  const handleAddRule = async () => {
    if (!form.port.trim()) return
    setActionLoading(true)
    try {
      await api.post('/firewall/rules', {
        port: form.port,
        protocol: form.protocol,
        action: form.action,
        from_: form.from_,
      })
      setSuccess('Rule added')
      setShowForm(false)
      setForm({ port: '', protocol: 'any', action: 'allow', from_: 'any' })
      await fetchFirewall()
    } catch (err: unknown) {
      setError(getErrorDetail(err, 'Failed to add rule'))
    } finally {
      setActionLoading(false)
    }
  }

  const handleDeleteRule = async (number: number) => {
    setActionLoading(true)
    try {
      await api.delete(`/firewall/rules/${number}`)
      setSuccess('Rule deleted')
      setShowDeleteConfirm(null)
      await fetchFirewall()
    } catch (err: unknown) {
      setError(getErrorDetail(err, 'Failed to delete rule'))
    } finally {
      setActionLoading(false)
    }
  }

  const handleReset = async () => {
    setActionLoading(true)
    try {
      await api.post('/firewall/reset')
      setSuccess('Firewall reset to defaults')
      setShowResetConfirm(false)
      await fetchFirewall()
    } catch (err: unknown) {
      setError(getErrorDetail(err, 'Failed to reset firewall'))
    } finally {
      setActionLoading(false)
    }
  }

  if (loading) {
    return (
      <div className="p-6">
        <div className="bg-gray-900 border border-gray-800 rounded-xl">
          <Spinner label="Loading firewall status..." />
        </div>
      </div>
    )
  }

  const status = data?.status
  const rules = data?.rules || []

  return (
    <div className="p-6 space-y-4">
      <PageHeader
        icon={<Shield size={20} className="text-blue-400" />}
        title="Firewall"
        actions={
          <button
            onClick={() => setShowResetConfirm(true)}
            disabled={actionLoading || !status?.enabled}
            className="px-3 py-1.5 bg-red-900/30 hover:bg-red-900/50 text-red-400 text-sm border border-red-800 rounded-lg transition-colors disabled:opacity-50"
          >
            Reset Firewall
          </button>
        }
      />

      {error && <Alert variant="error" message={error} onDismiss={dismissMsg} />}
      {success && <Alert variant="success" message={success} onDismiss={dismissMsg} />}

      {!status?.enabled && (
        <div className="bg-amber-900/20 border border-amber-800 rounded-xl p-4 flex flex-col sm:flex-row sm:items-center gap-4">
          <div className="flex items-center gap-3">
            <AlertTriangle size={20} className="text-amber-400 shrink-0" />
            <div>
              <p className="text-amber-300 font-medium">Firewall is disabled</p>
              <p className="text-amber-400/70 text-sm">Enable it to protect your server</p>
            </div>
          </div>
          <button
            onClick={handleToggle}
            disabled={actionLoading}
            className="sm:ml-auto px-4 py-2 bg-amber-600 hover:bg-amber-700 text-white text-sm font-medium rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50"
          >
            {actionLoading && <Loader2 size={14} className="animate-spin" />}
            <ShieldCheck size={16} />
            Enable Firewall
          </button>
        </div>
      )}

      <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            {status?.enabled ? (
              <ShieldCheck size={32} className="text-emerald-400" />
            ) : (
              <ShieldOff size={32} className="text-gray-500" />
            )}
            <div>
              <p className="text-white font-medium">
                UFW {status?.enabled ? 'Enabled' : 'Disabled'}
              </p>
              <p className="text-gray-500 text-sm">Uncomplicated Firewall</p>
            </div>
          </div>
          <button
            onClick={handleToggle}
            disabled={actionLoading}
            className="flex items-center gap-2 px-4 py-2 bg-gray-800 hover:bg-gray-700 border border-gray-700 rounded-lg transition-colors disabled:opacity-50"
          >
            {status?.enabled ? (
              <ToggleRight size={20} className="text-emerald-400" />
            ) : (
              <ToggleLeft size={20} className="text-gray-500" />
            )}
            <span className="text-sm text-gray-300">
              {status?.enabled ? 'Enabled' : 'Disabled'}
            </span>
          </button>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 text-sm">
          <div className="bg-gray-800/50 rounded-lg p-3">
            <p className="text-gray-500 mb-1">Default Incoming</p>
            <p className="text-white font-medium capitalize">{status?.default_incoming || 'N/A'}</p>
          </div>
          <div className="bg-gray-800/50 rounded-lg p-3">
            <p className="text-gray-500 mb-1">Default Outgoing</p>
            <p className="text-white font-medium capitalize">{status?.default_outgoing || 'N/A'}</p>
          </div>
          <div className="bg-gray-800/50 rounded-lg p-3">
            <p className="text-gray-500 mb-1">Default Routed</p>
            <p className="text-white font-medium capitalize">{status?.default_routed || 'N/A'}</p>
          </div>
          <div className="bg-gray-800/50 rounded-lg p-3">
            <p className="text-gray-500 mb-1">Logging</p>
            <p className="text-white font-medium capitalize">{status?.logging || 'N/A'}</p>
          </div>
        </div>
      </div>

      <div className="flex items-center justify-between">
        <h2 className="text-lg font-medium text-white">Firewall Rules</h2>
        <button
          onClick={() => setShowForm(true)}
          disabled={actionLoading || !status?.enabled}
          className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-50"
        >
          <Plus size={14} />
          Add Rule
        </button>
      </div>

      {rules.length === 0 ? (
        <div className="bg-gray-900 border border-gray-800 rounded-xl">
          <EmptyState
            icon={<Shield size={48} />}
            title="No firewall rules configured"
            subtitle='Click "Add Rule" to create your first firewall rule'
          />
        </div>
      ) : (
        <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-800 text-gray-400">
                  <th className="text-left px-3 py-3 font-medium w-12">#</th>
                  <th className="text-left px-3 py-3 font-medium">Action</th>
                  <th className="text-left px-3 py-3 font-medium">To</th>
                  <th className="text-left px-3 py-3 font-medium">From</th>
                  <th className="text-left px-3 py-3 font-medium">Protocol</th>
                  <th className="text-right px-3 py-3 font-medium">Delete</th>
                </tr>
              </thead>
              <tbody>
                {rules.map((rule) => (
                  <tr
                    key={rule.number}
                    className="border-b border-gray-800/50 hover:bg-gray-800/30"
                  >
                    <td className="px-3 py-3 text-gray-500">{rule.number}</td>
                    <td className="px-3 py-3">
                      <span
                        className={`px-2 py-1 rounded text-xs font-medium border ${
                          actionColors[rule.action] || 'bg-gray-800 text-gray-400 border-gray-700'
                        }`}
                      >
                        {rule.action}
                      </span>
                    </td>
                    <td className="px-3 py-3 text-white font-mono text-xs">{rule.to}</td>
                    <td className="px-3 py-3 text-gray-400">{rule.from_}</td>
                    <td className="px-3 py-3 text-gray-400 uppercase text-xs">{rule.protocol}</td>
                    <td className="px-3 py-3 text-right">
                      <button
                        onClick={() => setShowDeleteConfirm(rule.number)}
                        disabled={actionLoading}
                        className="p-1.5 text-gray-400 hover:text-red-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50"
                        title="Delete"
                      >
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

      {showForm && (
        <div
          className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4"
          onClick={() => setShowForm(false)}
        >
          <div
            className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-lg w-full"
            onClick={(e) => e.stopPropagation()}
          >
            <h3 className="text-lg font-semibold text-white mb-4">Add Firewall Rule</h3>

            <div className="mb-3">
              <label className="block text-xs text-gray-400 mb-1">
                Port <span className="text-red-400">*</span>
              </label>
              <input
                type="text"
                value={form.port}
                onChange={(e) => setForm({ ...form, port: e.target.value })}
                placeholder="80 or 8000:8008"
                className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm font-mono placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>

            <div className="mb-3">
              <label className="block text-xs text-gray-400 mb-1">Protocol</label>
              <select
                value={form.protocol}
                onChange={(e) => setForm({ ...form, protocol: e.target.value as FirewallForm['protocol'] })}
                className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              >
                <option value="any">Any</option>
                <option value="tcp">TCP</option>
                <option value="udp">UDP</option>
              </select>
            </div>

            <div className="mb-3">
              <label className="block text-xs text-gray-400 mb-1">Action</label>
              <select
                value={form.action}
                onChange={(e) => setForm({ ...form, action: e.target.value as FirewallForm['action'] })}
                className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              >
                <option value="allow">Allow</option>
                <option value="deny">Deny</option>
                <option value="reject">Reject</option>
                <option value="limit">Limit</option>
              </select>
            </div>

            <div className="mb-4">
              <label className="block text-xs text-gray-400 mb-1">From</label>
              <input
                type="text"
                value={form.from_}
                onChange={(e) => setForm({ ...form, from_: e.target.value })}
                placeholder="any"
                className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>

            <div className="flex gap-3 justify-end">
              <button
                onClick={() => setShowForm(false)}
                className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={handleAddRule}
                disabled={actionLoading || !form.port.trim()}
                className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 text-white rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50"
              >
                {actionLoading && <Loader2 size={14} className="animate-spin" />}
                Add Rule
              </button>
            </div>
          </div>
        </div>
      )}

      <ConfirmModal
        open={showDeleteConfirm !== null}
        title="Delete Rule"
        message={`Are you sure you want to delete rule #${showDeleteConfirm}? This action cannot be undone.`}
        confirmLabel="Delete"
        danger
        loading={actionLoading}
        onConfirm={() => {
          if (showDeleteConfirm !== null) void handleDeleteRule(showDeleteConfirm)
        }}
        onCancel={() => setShowDeleteConfirm(null)}
      />

      <ConfirmModal
        open={showResetConfirm}
        title="Reset Firewall"
        message="Are you sure you want to reset the firewall to defaults? All rules will be deleted."
        confirmLabel="Reset"
        danger
        loading={actionLoading}
        onConfirm={() => void handleReset()}
        onCancel={() => setShowResetConfirm(false)}
      />
    </div>
  )
}
