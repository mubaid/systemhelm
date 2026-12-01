import { useState, useEffect, useCallback } from 'react'
import { getAppVersion, upgradeApp, getEnvConfig, updateEnvConfig } from '../lib/api'
import type { AppVersion, UpgradeInfo, EnvConfigResponse, EnvConfigField, EnvConfigUpdateResponse, EnvConfigUpdateRequest } from '../types/api'
import { Loader2, Download, AlertTriangle, CheckCircle2, Info, Save, Shield, Globe, FolderOpen, Users, Settings as SettingsIcon } from 'lucide-react'
import { MfaCard } from '../components/MfaCard'

const SECTION_GROUPS: Record<string, { label: string; icon: React.ReactNode; keys: string[] }> = {
  security: { label: 'Security & Sessions', icon: <Shield className="w-4 h-4" />, keys: ['SYSTEMHELM_JWT_SECRET', 'SYSTEMHELM_JWT_ALGORITHM', 'SYSTEMHELM_ACCESS_TOKEN_MINUTES', 'SYSTEMHELM_REFRESH_IDLE_HOURS', 'SYSTEMHELM_REFRESH_ABSOLUTE_DAYS', 'SYSTEMHELM_COOKIE_SECURE'] },
  access: { label: 'Access Control', icon: <Users className="w-4 h-4" />, keys: ['SYSTEMHELM_ADMIN_USERS'] },
  cors: { label: 'CORS / Frontend', icon: <Globe className="w-4 h-4" />, keys: ['SYSTEMHELM_ALLOWED_ORIGIN'] },
  files: { label: 'File Manager', icon: <FolderOpen className="w-4 h-4" />, keys: ['SYSTEMHELM_BROWSE_ROOT'] },
}

export default function SettingsPage() {
  const [versionInfo, setVersionInfo] = useState<AppVersion | null>(null)
  const [loading, setLoading] = useState(true)
  const [upgrading, setUpgrading] = useState(false)
  const [upgradeResult, setUpgradeResult] = useState<UpgradeInfo | null>(null)
  const [error, setError] = useState<string | null>(null)

  const [config, setConfig] = useState<EnvConfigResponse | null>(null)
  const [configLoading, setConfigLoading] = useState(true)
  const [values, setValues] = useState<Record<string, string>>({})
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveResult, setSaveResult] = useState<EnvConfigUpdateResponse | null>(null)
  const [configError, setConfigError] = useState<string | null>(null)
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})

  const fetchVersion = async () => {
    try {
      const data = await getAppVersion()
      setVersionInfo(data)
      setError(null)
    } catch {
      setError('Failed to load version info')
    } finally {
      setLoading(false)
    }
  }

  const fetchConfig = useCallback(async () => {
    try {
      const data = await getEnvConfig()
      setConfig(data)
      setValues(data.values)
      setConfigError(null)
    } catch {
      setConfigError('Failed to load configuration. Only admins can access this section.')
    } finally {
      setConfigLoading(false)
    }
  }, [])

  useEffect(() => { document.title = 'SystemHelm - Settings' }, [])
  useEffect(() => { fetchVersion(); fetchConfig() }, [fetchConfig])

  const handleUpgrade = async () => {
    if (!confirm('Are you sure you want to upgrade? The service will restart.')) return
    setUpgrading(true)
    setUpgradeResult(null)
    try {
      const result = await upgradeApp()
      setUpgradeResult(result)
      if (result.status === 'ok') {
        await fetchVersion()
      }
    } catch {
      setUpgradeResult({ status: 'error', message: 'Upgrade failed', current_version: versionInfo?.current || '', new_version: null })
    } finally {
      setUpgrading(false)
    }
  }

  const handleValueChange = (key: string, value: string) => {
    setValues(prev => ({ ...prev, [key]: value }))
    setDirty(true)
    setSaveResult(null)
    setFieldErrors(prev => {
      const next = { ...prev }
      delete next[key]
      return next
    })
  }

  const validate = (): boolean => {
    const errors: Record<string, string> = {}
    for (const field of config?.fields || []) {
      const v = values[field.key] || ''
      if (field.key === 'SYSTEMHELM_ACCESS_TOKEN_MINUTES' && v) {
        const n = parseInt(v, 10)
        if (isNaN(n) || n < 1) errors[field.key] = 'Must be a positive integer'
      }
      if (field.key === 'SYSTEMHELM_REFRESH_IDLE_HOURS' && v) {
        const n = parseInt(v, 10)
        if (isNaN(n) || n < 1 || n > 8760) errors[field.key] = 'Must be between 1 and 8760 hours'
      }
      if (field.key === 'SYSTEMHELM_REFRESH_ABSOLUTE_DAYS' && v) {
        const n = parseInt(v, 10)
        if (isNaN(n) || n < 1 || n > 365) errors[field.key] = 'Must be between 1 and 365 days'
      }
      if (field.key === 'SYSTEMHELM_ALLOWED_ORIGIN' && v && !v.startsWith('http://') && !v.startsWith('https://')) {
        errors[field.key] = 'Must start with http:// or https://'
      }
      if (field.key === 'SYSTEMHELM_BROWSE_ROOT' && v && !v.startsWith('/')) {
        errors[field.key] = 'Must be an absolute path'
      }
      if (field.key === 'SYSTEMHELM_JWT_SECRET' && v && v.length < 16) {
        errors[field.key] = 'Must be at least 16 characters'
      }
    }
    setFieldErrors(errors)
    return Object.keys(errors).length === 0
  }

  const handleSave = async () => {
    if (!validate()) return
    setSaving(true)
    setSaveResult(null)
    try {
      const body: EnvConfigUpdateRequest = {}
      for (const [key, value] of Object.entries(values)) {
        if (key === 'SYSTEMHELM_ACCESS_TOKEN_MINUTES' && value) {
          body.access_token_minutes = parseInt(value, 10)
        } else if (key === 'SYSTEMHELM_REFRESH_IDLE_HOURS' && value) {
          body.refresh_idle_hours = parseInt(value, 10)
        } else if (key === 'SYSTEMHELM_REFRESH_ABSOLUTE_DAYS' && value) {
          body.refresh_absolute_days = parseInt(value, 10)
        } else if (key === 'SYSTEMHELM_COOKIE_SECURE') {
          body.cookie_secure = value === 'true'
        } else {
          const mapping: Record<string, keyof EnvConfigUpdateRequest> = {
            SYSTEMHELM_JWT_SECRET: 'jwt_secret',
            SYSTEMHELM_JWT_ALGORITHM: 'jwt_algorithm',
            SYSTEMHELM_ALLOWED_ORIGIN: 'allowed_origin',
            SYSTEMHELM_BROWSE_ROOT: 'browse_root',
            SYSTEMHELM_ADMIN_USERS: 'admin_users',
          }
          const target = mapping[key]
          if (target) (body as Record<string, unknown>)[target] = value
        }
      }
      const result = await updateEnvConfig(body)
      setSaveResult(result)
      if (result.status === 'ok' && result.changed_keys.length > 0) {
        setDirty(false)
        await fetchConfig()
      }
    } catch (e: unknown) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setSaveResult({ status: 'error', message: detail || 'Save failed', changed_keys: [], restart_required: false, warnings: [] })
    } finally {
      setSaving(false)
    }
  }

  const renderField = (field: EnvConfigField) => {
    const value = values[field.key] || ''
    const hasError = fieldErrors[field.key]
    const inputClass = `w-full bg-gray-800 border rounded-lg px-3 py-2 text-sm text-white placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-blue-500/50 ${hasError ? 'border-red-500' : 'border-gray-700'}`

    if (field.field_type === 'boolean') {
      return (
        <select value={value} onChange={e => handleValueChange(field.key, e.target.value)} className={inputClass}>
          <option value="true">Enabled (requires HTTPS)</option>
          <option value="false">Disabled</option>
        </select>
      )
    }
    if (field.field_type === 'secret') {
      return <input type="password" value={value} onChange={e => handleValueChange(field.key, e.target.value)} placeholder={field.placeholder} className={inputClass} />
    }
    if (field.field_type === 'integer') {
      return <input type="number" min="1" value={value} onChange={e => handleValueChange(field.key, e.target.value)} placeholder={field.placeholder} className={inputClass} />
    }
    return <input type="text" value={value} onChange={e => handleValueChange(field.key, e.target.value)} placeholder={field.placeholder} className={inputClass} />
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="w-8 h-8 animate-spin text-blue-500" />
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">Settings</h1>
      </div>

      {error && (
        <div className="flex items-center gap-2 p-4 rounded-lg bg-red-500/10 border border-red-500/30 text-red-400">
          <AlertTriangle className="w-5 h-5" />
          {error}
        </div>
      )}

      {upgradeResult && (
        <div className={`flex items-center gap-2 p-4 rounded-lg border ${upgradeResult.status === 'ok' ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400' : 'bg-red-500/10 border-red-500/30 text-red-400'}`}>
          {upgradeResult.status === 'ok' ? <CheckCircle2 className="w-5 h-5" /> : <AlertTriangle className="w-5 h-5" />}
          {upgradeResult.message}
          {upgradeResult.new_version && <span className="font-mono">({upgradeResult.new_version})</span>}
        </div>
      )}

      <MfaCard />

      <div className="bg-gray-900/50 rounded-lg border border-gray-800 p-6">
        <h2 className="text-lg font-semibold mb-4 flex items-center gap-2">
          <Info className="w-5 h-5 text-blue-400" />
          Version & Upgrade
        </h2>

        <div className="space-y-4">
          <div className="flex items-center justify-between py-3 border-b border-gray-800">
            <div>
              <p className="text-gray-400 text-sm">Current Version</p>
              <p className="text-xl font-mono">{versionInfo?.current || 'Unknown'}</p>
            </div>
          </div>

          {versionInfo?.latest && (
            <div className="flex items-center justify-between py-3 border-b border-gray-800">
              <div>
                <p className="text-gray-400 text-sm">Latest Version</p>
                <p className="text-xl font-mono">{versionInfo.latest}</p>
              </div>
              {versionInfo.update_available && (
                <span className="px-3 py-1 rounded-full bg-blue-500/20 text-blue-400 text-sm border border-blue-500/30">
                  Update Available
                </span>
              )}
            </div>
          )}

          {versionInfo?.release_date && (
            <div className="py-3 border-b border-gray-800">
              <p className="text-gray-400 text-sm">Release Date</p>
              <p className="">{new Date(versionInfo.release_date).toLocaleDateString()}</p>
            </div>
          )}

          {versionInfo?.release_notes && (
            <div className="py-3">
              <p className="text-gray-400 text-sm mb-2">Release Notes</p>
              <div className="bg-gray-800/50 rounded p-3 text-sm max-h-40 overflow-y-auto">
                {versionInfo.release_notes}
              </div>
            </div>
          )}

          <div className="pt-4">
            {versionInfo?.update_available ? (
              <button
                onClick={handleUpgrade}
                disabled={upgrading}
                className="flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
              >
                {upgrading ? (
                  <>
                    <Loader2 className="w-4 h-4 animate-spin" />
                    Upgrading...
                  </>
                ) : (
                  <>
                    <Download className="w-4 h-4" />
                    Upgrade to {versionInfo.latest}
                  </>
                )}
              </button>
            ) : versionInfo?.latest ? (
              <div className="flex items-center gap-2 text-emerald-400">
                <CheckCircle2 className="w-5 h-5" />
                You are running the latest version
              </div>
            ) : (
              <div className="flex items-center gap-2 text-gray-400">
                <Info className="w-5 h-5" />
                Could not check for updates. Make sure this instance has internet access.
              </div>
            )}
          </div>
        </div>
      </div>

      {configLoading ? (
        <div className="flex items-center justify-center h-32">
          <Loader2 className="w-6 h-6 animate-spin text-blue-500" />
        </div>
      ) : configError ? (
        <div className="bg-gray-900/50 rounded-lg border border-gray-800 p-6">
          <h2 className="text-lg font-semibold mb-4 flex items-center gap-2">
            <SettingsIcon className="w-5 h-5 text-blue-400" />
            Environment Configuration
          </h2>
          <p className="text-gray-400 text-sm">{configError}</p>
        </div>
      ) : config && (
        <div className="bg-gray-900/50 rounded-lg border border-gray-800 p-6">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-lg font-semibold flex items-center gap-2">
              <SettingsIcon className="w-5 h-5 text-blue-400" />
              Environment Configuration
            </h2>
            <span className="text-xs text-gray-500 font-mono">{config.env_path}</span>
          </div>

          {saveResult && saveResult.changed_keys.length > 0 && (
            <div className={`flex items-start gap-2 p-4 rounded-lg border mb-4 ${saveResult.status === 'ok' ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400' : 'bg-red-500/10 border-red-500/30 text-red-400'}`}>
              {saveResult.status === 'ok' ? <CheckCircle2 className="w-5 h-5 mt-0.5 shrink-0" /> : <AlertTriangle className="w-5 h-5 mt-0.5 shrink-0" />}
              <div>
                <p>{saveResult.message}</p>
                {saveResult.restart_required && <p className="text-sm mt-1 opacity-80">{config.restart_required_note}</p>}
              </div>
            </div>
          )}

          {saveResult && saveResult.warnings.length > 0 && (
            <div className="flex items-start gap-2 p-4 rounded-lg border border-amber-500/30 bg-amber-500/10 text-amber-400 mb-4">
              <AlertTriangle className="w-5 h-5 mt-0.5 shrink-0" />
              <ul className="space-y-1 text-sm">
                {saveResult.warnings.map((w, i) => <li key={i}>{w}</li>)}
              </ul>
            </div>
          )}

          <div className="space-y-6">
            {Object.entries(SECTION_GROUPS).map(([groupKey, group]) => {
              const groupFields = group.keys.map(k => config.fields.find(f => f.key === k)).filter(Boolean) as EnvConfigField[]
              if (groupFields.length === 0) return null
              return (
                <div key={groupKey}>
                  <h3 className="text-sm font-medium text-gray-300 mb-3 flex items-center gap-2">
                    {group.icon}
                    {group.label}
                  </h3>
                  <div className="space-y-3 pl-6">
                    {groupFields.map(field => (
                      <div key={field.key}>
                        <label className="block text-sm text-gray-400 mb-1">
                          {field.label}
                          {field.restart_required && <span className="ml-2 text-xs text-amber-400">(restart required)</span>}
                        </label>
                        <p className="text-xs text-gray-500 mb-1.5">{field.description}</p>
                        {renderField(field)}
                        {fieldErrors[field.key] && <p className="text-xs text-red-400 mt-1">{fieldErrors[field.key]}</p>}
                        {field.validation_hint && !fieldErrors[field.key] && <p className="text-xs text-gray-500 mt-1">{field.validation_hint}</p>}
                        {field.sensitive && <p className="text-xs text-amber-400/70 mt-1">Current value is hidden. Enter a new value to rotate.</p>}
                      </div>
                    ))}
                  </div>
                </div>
              )
            })}
          </div>

          <div className="flex items-center gap-3 mt-6 pt-4 border-t border-gray-800">
            <button
              onClick={handleSave}
              disabled={saving || !dirty}
              className="flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors text-sm"
            >
              {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
              {saving ? 'Saving...' : 'Save Changes'}
            </button>
            {dirty && <span className="text-xs text-gray-500">Unsaved changes</span>}
          </div>
        </div>
      )}

      <div className="bg-gray-900/50 rounded-lg border border-gray-800 p-6">
        <h2 className="text-lg font-semibold mb-4">About</h2>
        <p className="text-gray-400 text-sm">
          SystemHelm is a modern, fast web-based server management dashboard for Debian-based systems.
        </p>
        <p className="text-gray-500 text-sm mt-2">
          License: MIT
        </p>
      </div>
    </div>
  )
}
