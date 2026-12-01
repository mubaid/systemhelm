import { useState, useEffect } from 'react'
import { Key, Plus, Trash2, RefreshCw, KeyRound, Loader2 } from 'lucide-react'
import { getSSHKeys, addSSHKey, deleteSSHKey, generateSSHKeyPair } from '../lib/api'
import type { SSHKey } from '../types/api'
import { PageHeader, Alert, Spinner, EmptyState, confirmDialog, getErrorDetail } from '../components/ui'

export default function SSHKeysPage() {
  const [keys, setKeys] = useState<SSHKey[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [isAddModalOpen, setIsAddModalOpen] = useState(false)
  const [newKey, setNewKey] = useState('')
  const [adding, setAdding] = useState(false)
  const [generating, setGenerating] = useState(false)

  const fetchKeys = async () => {
    setLoading(true)
    try {
      const data = await getSSHKeys()
      setKeys(data)
      setError('')
    } catch (err: unknown) {
      setError(getErrorDetail(err, 'Failed to load SSH keys'))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchKeys()
  }, [])

  const handleAddKey = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!newKey.trim()) return
    setAdding(true)
    try {
      await addSSHKey({ public_key: newKey.trim() })
      setNewKey('')
      setIsAddModalOpen(false)
      setError('')
      setSuccess('SSH key added successfully.')
      fetchKeys()
    } catch (err: unknown) {
      setError(getErrorDetail(err, 'Failed to add key'))
    } finally {
      setAdding(false)
    }
  }

  const handleDelete = async (keyString: string) => {
    const confirmed = await confirmDialog(
      'Are you sure you want to remove this SSH key? You may lose access if this is your only key.',
      { title: 'Remove SSH Key', confirmLabel: 'Remove' },
    )
    if (!confirmed) return
    try {
      await deleteSSHKey({ key_string: keyString })
      setError('')
      setSuccess('SSH key removed.')
      fetchKeys()
    } catch (err: unknown) {
      setError(getErrorDetail(err, 'Failed to delete key'))
    }
  }

  const handleGenerate = async () => {
    const confirmed = await confirmDialog(
      'This will generate a new ED25519 key pair, add the public key to authorized_keys, and download the private key. Continue?',
      { title: 'Generate Key Pair', confirmLabel: 'Generate' },
    )
    if (!confirmed) return

    setGenerating(true)
    try {
      const result = await generateSSHKeyPair()

      // trigger download of private key
      const blob = new Blob([result.private_key], { type: 'text/plain' })
      const url = window.URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = 'id_ed25519'
      document.body.appendChild(a)
      a.click()
      window.URL.revokeObjectURL(url)
      document.body.removeChild(a)

      setError('')
      setSuccess('Key pair generated successfully! The private key has been downloaded. Keep it safe!')
      fetchKeys()
    } catch (err: unknown) {
      setError(getErrorDetail(err, 'Failed to generate key pair'))
    } finally {
      setGenerating(false)
    }
  }

  const formatKeyPreview = (key: string) => {
    if (key.length <= 60) return key
    return `${key.substring(0, 30)}...${key.substring(key.length - 30)}`
  }

  const dismissMsg = () => {
    setError('')
    setSuccess('')
  }

  return (
    <div className="p-6 max-w-5xl mx-auto space-y-6">
      <PageHeader
        icon={<Key className="text-blue-500" />}
        title="SSH Keys"
        subtitle="Manage authorized SSH keys for the current user."
        actions={
          <>
            <button
              onClick={fetchKeys}
              className="p-2 text-gray-400 hover:text-white hover:bg-gray-800 rounded-lg transition-colors"
              title="Refresh"
            >
              <RefreshCw size={20} className={loading ? "animate-spin" : ""} />
            </button>
            <button
              onClick={handleGenerate}
              disabled={generating}
              className="flex items-center gap-2 px-4 py-2 bg-gray-800 text-white rounded-lg hover:bg-gray-700 transition-colors disabled:opacity-50"
            >
              {generating ? <Loader2 size={18} className="animate-spin" /> : <KeyRound size={18} />}
              Generate Pair
            </button>
            <button
              onClick={() => setIsAddModalOpen(true)}
              className="flex items-center gap-2 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-500 transition-colors"
            >
              <Plus size={18} />
              Add Key
            </button>
          </>
        }
      />

      {error && <Alert variant="error" message={error} onDismiss={dismissMsg} />}
      {success && <Alert variant="success" message={success} onDismiss={dismissMsg} />}

      <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
        {loading && keys.length === 0 ? (
          <Spinner label="Loading authorized keys..." />
        ) : keys.length === 0 ? (
          <EmptyState
            icon={<Key size={48} />}
            title="No authorized SSH keys found."
            subtitle="Add an existing public key or generate a new key pair."
          />
        ) : (
          <div className="divide-y divide-gray-800">
            {keys.map((k, i) => (
              <div key={i} className="p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center gap-4 hover:bg-gray-800/50 transition-colors">
                <div className="p-3 bg-gray-800 rounded-full shrink-0 self-start sm:self-center">
                  <Key size={20} className="text-gray-400" />
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 mb-1">
                    <span className="font-mono text-xs px-2 py-0.5 bg-gray-800 text-blue-400 rounded">
                      {k.type}
                    </span>
                    {k.comment && (
                      <span className="text-sm font-medium text-gray-200 truncate" title={k.comment}>
                        {k.comment}
                      </span>
                    )}
                  </div>
                  <p className="font-mono text-xs text-gray-500 break-all" title={k.key}>
                    {formatKeyPreview(k.key)}
                  </p>
                </div>
                <div className="flex shrink-0 border-t border-gray-800 sm:border-0 pt-4 sm:pt-0 mt-2 sm:mt-0">
                  <button
                    onClick={() => handleDelete(k.full_string)}
                    className="p-2 text-gray-500 hover:text-red-400 hover:bg-red-400/10 rounded-lg transition-colors ml-auto sm:ml-0"
                    title="Remove key"
                  >
                    <Trash2 size={18} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {isAddModalOpen && (
        <div className="fixed inset-0 bg-black/60 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="bg-gray-900 border border-gray-800 rounded-xl max-w-lg w-full shadow-2xl overflow-hidden flex flex-col max-h-[90vh]">
            <div className="p-4 sm:p-6 border-b border-gray-800 shrink-0">
              <h2 className="text-xl font-bold text-white">Add SSH Public Key</h2>
              <p className="text-sm text-gray-400 mt-1">Paste your public key (e.g., id_ed25519.pub or id_rsa.pub)</p>
            </div>

            <form onSubmit={handleAddKey} className="flex flex-col min-h-0">
              <div className="p-4 sm:p-6 overflow-y-auto">
                <textarea
                  value={newKey}
                  onChange={(e) => setNewKey(e.target.value)}
                  placeholder="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI... user@host"
                  className="w-full h-48 bg-gray-950 border border-gray-800 rounded-lg p-3 text-gray-300 font-mono text-sm focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500 resize-none"
                  required
                />
              </div>

              <div className="p-4 sm:p-6 border-t border-gray-800 bg-gray-900/50 flex justify-end gap-3 shrink-0">
                <button
                  type="button"
                  onClick={() => setIsAddModalOpen(false)}
                  className="px-4 py-2 text-gray-400 hover:text-white transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={adding || !newKey.trim()}
                  className="flex items-center gap-2 px-6 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-500 transition-colors disabled:opacity-50"
                >
                  {adding ? <Loader2 size={18} className="animate-spin" /> : <Plus size={18} />}
                  Add Key
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
