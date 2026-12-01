import { useState, useEffect } from 'react'
import { installDebFromUrl, installDebFromFile, checkDebLock } from '../lib/api'
import type { DebInstallResponse, AptLockStatus } from '../types/api'
import { Package, Link, Upload, AlertTriangle, CheckCircle, ExternalLink } from 'lucide-react'

export default function DebInstallerPage() {
  const [url, setUrl] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [aptLock, setAptLock] = useState<AptLockStatus | null>(null)

  useEffect(() => { document.title = 'SystemHelm - .deb Installer' }, [])

  useEffect(() => {
    checkDebLock().then(setAptLock).catch(() => setAptLock(null))
  }, [])

  const handleUrlInstall = async () => {
    if (!url.trim()) return
    setLoading(true)
    setError(null)
    setSuccess(null)
    try {
      const result: DebInstallResponse = await installDebFromUrl(url.trim())
      if (result.status === 'ok') {
        setSuccess(result.message)
        setUrl('')
      } else {
        setError(result.message)
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Installation failed')
    } finally {
      setLoading(false)
      checkDebLock().then(setAptLock)
    }
  }

  const handleFileInstall = async () => {
    if (!file) return
    setLoading(true)
    setError(null)
    setSuccess(null)
    try {
      const result: DebInstallResponse = await installDebFromFile(file)
      if (result.status === 'ok') {
        setSuccess(result.message)
        setFile(null)
      } else {
        setError(result.message)
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Installation failed')
    } finally {
      setLoading(false)
      checkDebLock().then(setAptLock)
    }
  }

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files?.[0]
    if (selected && selected.name.endsWith('.deb')) {
      setFile(selected)
      setError(null)
    } else {
      setError('Please select a valid .deb file')
      setFile(null)
    }
  }

  if (aptLock?.locked) {
    return (
      <div className="p-6">
        <div className="bg-amber-900/30 border border-amber-800 rounded-xl p-6">
          <div className="flex items-center gap-3 mb-3">
            <AlertTriangle className="text-amber-400" size={24} />
            <h2 className="text-lg font-semibold text-white">Package Manager Busy</h2>
          </div>
          <p className="text-amber-300 mb-3">
            Another apt/dpkg process is running. Please wait for it to finish before installing packages.
          </p>
          {aptLock.processes && aptLock.processes.length > 0 && (
            <p className="text-amber-500 text-sm">
              {aptLock.processes.map((p) => `PID ${p.pid}: ${p.command}`).join(', ')}
            </p>
          )}
        </div>
      </div>
    )
  }

  return (
    <div className="p-6 space-y-6 max-w-2xl">
      <h1 className="text-xl font-semibold text-white">Install .deb Package</h1>

      {error && (
        <div className="bg-red-900/30 border border-red-800 rounded-xl p-4 text-red-400">
          {error}
        </div>
      )}
      {success && (
        <div className="bg-emerald-900/30 border border-emerald-800 rounded-xl p-4 flex items-start gap-2">
          <CheckCircle size={18} className="text-emerald-400 mt-0.5 shrink-0" />
          <span className="text-emerald-400">{success}</span>
        </div>
      )}

      {/* URL Install */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl p-6">
        <h2 className="text-lg font-medium text-white mb-4 flex items-center gap-2">
          <Link size={18} />
          Install from URL
        </h2>
        <div className="space-y-4">
          <div>
            <label className="block text-sm text-gray-400 mb-2">Direct link to .deb file</label>
            <input
              type="url"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="https://example.com/package.deb"
              disabled={loading}
              className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white placeholder-gray-500 focus:outline-none focus:border-blue-500 disabled:opacity-50"
            />
          </div>
          <button
            onClick={handleUrlInstall}
            disabled={loading || !url.trim()}
            className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 disabled:bg-blue-800 disabled:cursor-not-allowed text-white rounded-lg transition-colors"
          >
            <ExternalLink size={16} />
            {loading ? 'Installing...' : 'Install from URL'}
          </button>
        </div>
      </div>

      {/* File Upload */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl p-6">
        <h2 className="text-lg font-medium text-white mb-4 flex items-center gap-2">
          <Upload size={18} />
          Upload .deb File
        </h2>
        <div className="space-y-4">
          <div>
            <label className="block text-sm text-gray-400 mb-2">Select a .deb package file</label>
            <input
              type="file"
              accept=".deb"
              onChange={handleFileChange}
              disabled={loading}
              className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white file:mr-3 file:px-3 file:py-1 file:bg-blue-600 file:text-white file:rounded file:border-0 file:hover:bg-blue-700 disabled:opacity-50"
            />
          </div>
          {file && (
            <div className="text-sm text-gray-400">
              Selected: <span className="text-white font-mono">{file.name}</span>
            </div>
          )}
          <button
            onClick={handleFileInstall}
            disabled={loading || !file}
            className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 disabled:bg-blue-800 disabled:cursor-not-allowed text-white rounded-lg transition-colors"
          >
            <Package size={16} />
            {loading ? 'Installing...' : 'Install Package'}
          </button>
        </div>
      </div>
    </div>
  )
}
