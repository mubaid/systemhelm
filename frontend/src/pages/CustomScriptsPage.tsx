import { useState, useEffect, useCallback } from 'react'
import { Plus, Play, Trash2, Save, X, Loader2, Terminal, Copy, Check } from 'lucide-react'
import { getScripts, createScript, updateScript, deleteScript, executeScript } from '../lib/api'
import type { ScriptInfo, ScriptExecutionResult } from '../types/api'

export default function CustomScriptsPage() {
  const [scripts, setScripts] = useState<ScriptInfo[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const [selectedScript, setSelectedScript] = useState<ScriptInfo | null>(null)
  const [editName, setEditName] = useState('')
  const [editScript, setEditScript] = useState('')
  const [isCreating, setIsCreating] = useState(false)

  const [executing, setExecuting] = useState(false)
  const [result, setResult] = useState<ScriptExecutionResult | null>(null)

  const [copied, setCopied] = useState(false)

  const fetchScripts = useCallback(async () => {
    try {
      const data = await getScripts()
      setScripts(data)
      setError('')
    } catch {
      setError('Failed to load scripts')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { fetchScripts() }, [fetchScripts])

  const handleCreate = () => {
    setIsCreating(true)
    setSelectedScript(null)
    setEditName('')
    setEditScript('')
    setResult(null)
  }

  const handleSave = async () => {
    if (!editName.trim() || !editScript.trim()) return
    try {
      if (isCreating) {
        const created = await createScript({ name: editName.trim(), script: editScript })
        setScripts(prev => [...prev, created])
        setSelectedScript(created)
        setIsCreating(false)
      } else if (selectedScript) {
        const updated = await updateScript(selectedScript.id, { name: editName.trim(), script: editScript })
        setScripts(prev => prev.map(s => s.id === updated.id ? updated : s))
        setSelectedScript(updated)
      }
    } catch (e: unknown) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setError(detail || 'Failed to save script')
    }
  }

  const handleDelete = async (id: string) => {
    if (!confirm('Delete this script?')) return
    try {
      await deleteScript(id)
      setScripts(prev => prev.filter(s => s.id !== id))
      if (selectedScript?.id === id) {
        setSelectedScript(null)
        setIsCreating(false)
        setEditName('')
        setEditScript('')
        setResult(null)
      }
    } catch {
      setError('Failed to delete script')
    }
  }

  const [showList, setShowList] = useState(true)

  const handleSelect = (script: ScriptInfo) => {
    setSelectedScript(script)
    setIsCreating(false)
    setEditName(script.name)
    setEditScript(script.script)
    setResult(null)
    setShowList(false)
  }

  const handleRun = async () => {
    if (!selectedScript || executing) return
    if (editName !== selectedScript.name || editScript !== selectedScript.script) {
      await handleSave()
    }
    setExecuting(true)
    setResult(null)
    try {
      const scriptToRun = selectedScript
      const res = await executeScript(scriptToRun.id)
      setResult(res)
    } catch {
      setError('Failed to execute script')
    } finally {
      setExecuting(false)
    }
  }

  const handleCopyOutput = () => {
    if (!result) return
    const text = [result.stdout, result.stderr].filter(Boolean).join('\n')
    navigator.clipboard.writeText(text)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  const handleCancel = () => {
    setIsCreating(false)
    setSelectedScript(null)
    setEditName('')
    setEditScript('')
    setResult(null)
  }

  return (
    <div className="flex h-[calc(100dvh-4rem)]">
      <div className={`${showList ? 'flex' : 'hidden'} lg:flex w-full lg:w-72 bg-gray-900 border-r border-gray-800 flex-col absolute lg:relative inset-y-0 left-0 z-20`}>
        <div className="p-4 border-b border-gray-800 flex items-center justify-between">
          <h2 className="text-lg font-semibold text-white">Scripts</h2>
          <button onClick={handleCreate} className="p-1.5 text-gray-400 hover:text-white hover:bg-gray-700 rounded-lg transition-colors" title="New Script">
            <Plus size={18} />
          </button>
        </div>

        {loading ? (
          <div className="flex-1 flex items-center justify-center">
            <Loader2 size={24} className="text-gray-500 animate-spin" />
          </div>
        ) : scripts.length === 0 ? (
          <div className="flex-1 flex flex-col items-center justify-center text-gray-500 p-6 text-center">
            <Terminal size={32} className="mb-3 opacity-50" />
            <p className="text-sm">No scripts yet</p>
            <p className="text-xs mt-1">Click + to create one</p>
          </div>
        ) : (
          <div className="flex-1 overflow-y-auto">
            {scripts.map(script => (
              <div
                key={script.id}
                onClick={() => handleSelect(script)}
                className={`px-4 py-3 cursor-pointer border-b border-gray-800/50 transition-colors group ${
                  selectedScript?.id === script.id
                    ? 'bg-blue-600/20 border-l-2 border-l-blue-500'
                    : 'hover:bg-gray-800/50'
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="text-sm font-medium text-gray-200 truncate flex-1">{script.name}</span>
                  <button
                    onClick={(e) => { e.stopPropagation(); handleDelete(script.id) }}
                    className="opacity-0 group-hover:opacity-100 p-1 text-gray-500 hover:text-red-400 transition-all"
                    title="Delete script"
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
                <p className="text-xs text-gray-500 mt-1">
                  {new Date(script.updated_at).toLocaleDateString()}
                </p>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="flex-1 flex flex-col min-w-0 w-full">
        {error && (
          <div className="mx-4 mt-4 px-4 py-2 bg-red-900/50 border border-red-800 text-red-300 text-sm rounded-lg flex items-center justify-between">
            <span>{error}</span>
            <button onClick={() => setError('')} className="text-red-400 hover:text-red-200"><X size={14} /></button>
          </div>
        )}

        {!selectedScript && !isCreating ? (
          <div className="flex-1 flex flex-col items-center justify-center text-gray-500">
            <Terminal size={48} className="mb-4 opacity-30" />
            <p className="text-lg">Select a script or create a new one</p>
          </div>
        ) : (
          <>
            <div className="px-4 py-3 border-b border-gray-800 flex items-center gap-3">
              <button onClick={() => setShowList(true)} className="lg:hidden p-2 text-gray-400 hover:text-white hover:bg-gray-700 rounded-lg transition-colors" title="Show scripts">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 3v18"/></svg>
              </button>
              <input
                type="text"
                value={editName}
                onChange={(e) => setEditName(e.target.value)}
                placeholder="Script name..."
                className="flex-1 min-w-0 bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm text-white placeholder-gray-500 focus:outline-none focus:border-blue-500"
              />
              <button
                onClick={handleSave}
                disabled={!editName.trim() || !editScript.trim()}
                className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-500 disabled:bg-gray-700 disabled:text-gray-500 text-white text-sm font-medium rounded-lg transition-colors shrink-0"
              >
                <Save size={16} />
                Save
              </button>
              {(isCreating || selectedScript) && (
                <button onClick={handleCancel} className="p-2 text-gray-400 hover:text-white hover:bg-gray-700 rounded-lg transition-colors shrink-0">
                  <X size={18} />
                </button>
              )}
            </div>

            <div className="flex-1 flex flex-col min-h-0">
              <textarea
                value={editScript}
                onChange={(e) => setEditScript(e.target.value)}
                placeholder="#!/bin/bash&#10;# Write your script here..."
                spellCheck={false}
                className="flex-1 min-h-24 bg-gray-950 text-green-400 font-mono text-sm p-4 resize-none focus:outline-none placeholder-gray-600"
              />

              <div className="px-4 py-3 border-t border-gray-800 bg-gray-900 flex items-center gap-3 flex-wrap shrink-0">
                <button
                  onClick={handleRun}
                  disabled={executing || !selectedScript}
                  className="flex items-center gap-2 px-6 py-2 bg-green-600 hover:bg-green-500 disabled:bg-gray-700 disabled:text-gray-500 text-white text-sm font-medium rounded-lg transition-colors"
                >
                  {executing ? <Loader2 size={16} className="animate-spin" /> : <Play size={16} />}
                  {executing ? 'Running...' : 'Run Script'}
                </button>
                {result && (
                  <button
                    onClick={handleCopyOutput}
                    className="flex items-center gap-2 px-3 py-2 text-gray-400 hover:text-white hover:bg-gray-800 text-sm rounded-lg transition-colors"
                  >
                    {copied ? <Check size={16} className="text-green-400" /> : <Copy size={16} />}
                    {copied ? 'Copied!' : 'Copy Output'}
                  </button>
                )}
                {result && (
                  <span className="text-xs text-gray-500 ml-auto shrink-0">
                    Exit code: <span className={result.returncode === 0 ? 'text-green-400' : 'text-red-400'}>{result.returncode}</span>
                    {' · '}{result.duration_ms.toFixed(0)}ms
                  </span>
                )}
              </div>

              {result && (
                <div className="border-t border-gray-800 flex flex-col" style={{ minHeight: '12rem', maxHeight: '50vh' }}>
                  <div className="px-4 py-2 bg-gray-900 border-b border-gray-800 flex items-center gap-4">
                    <span className="text-xs font-medium text-gray-400 uppercase tracking-wider">Output</span>
                    {result.stdout && <span className="text-xs text-gray-500">stdout</span>}
                    {result.stderr && <span className="text-xs text-yellow-500">stderr</span>}
                  </div>
                  <div className="flex-1 overflow-auto bg-gray-950 p-4 font-mono text-sm">
                    {result.stdout && (
                      <pre className="text-green-400 whitespace-pre-wrap break-words">{result.stdout}</pre>
                    )}
                    {result.stderr && (
                      <pre className="text-yellow-400 whitespace-pre-wrap break-words">{result.stderr}</pre>
                    )}
                    {!result.stdout && !result.stderr && (
                      <span className="text-gray-500">No output</span>
                    )}
                  </div>
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  )
}
