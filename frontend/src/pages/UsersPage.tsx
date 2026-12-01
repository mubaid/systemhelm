import { useState, useEffect, useCallback } from 'react'
import { getUsersAndGroups, createUser, deleteUser, addSudo, removeSudo, createGroup, deleteGroup } from '../lib/api'
import type { UsersAndGroups, UserInfo } from '../types/api'
import { Users, Shield, UserPlus, UserMinus, Trash2, X, Loader2, CheckCircle2, AlertCircle } from 'lucide-react'

type Tab = 'users' | 'groups'

export default function UsersPage() {
  const [data, setData] = useState<UsersAndGroups | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [actionLoading, setActionLoading] = useState(false)
  const [tab, setTab] = useState<Tab>('users')
  const [showAddUser, setShowAddUser] = useState(false)
  const [showAddGroup, setShowAddGroup] = useState(false)
  const [newUser, setNewUser] = useState({ username: '', password: '', shell: '/bin/bash', groups: [] as string[] })
  const [newGroup, setNewGroup] = useState({ name: '' })

  const fetchData = useCallback(async () => {
    try {
      const d = await getUsersAndGroups()
      setData(d)
      setError(null)
    } catch {
      setError('Failed to load users and groups')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { document.title = 'SystemHelm - Users' }, [])
  useEffect(() => { fetchData() }, [fetchData])

  const dismissMsg = () => { setError(null); setSuccess(null) }

  const handleCreateUser = async () => {
    if (!newUser.username || !newUser.password) return
    setActionLoading(true)
    try {
      await createUser(newUser)
      setSuccess(`User ${newUser.username} created`)
      setShowAddUser(false)
      setNewUser({ username: '', password: '', shell: '/bin/bash', groups: [] })
      await fetchData()
    } catch (e: unknown) {
      setError((e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || 'Failed to create user')
    } finally {
      setActionLoading(false)
    }
  }

  const handleDeleteUser = async (username: string, removeHome: boolean) => {
    setActionLoading(true)
    try {
      await deleteUser(username, removeHome)
      setSuccess(`User ${username} deleted`)
      await fetchData()
    } catch (e: unknown) {
      setError((e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || `Failed to delete ${username}`)
    } finally {
      setActionLoading(false)
    }
  }

  const handleToggleSudo = async (user: UserInfo) => {
    setActionLoading(true)
    try {
      if (user.is_sudo) {
        await removeSudo(user.username)
      } else {
        await addSudo(user.username)
      }
      await fetchData()
    } catch (e: unknown) {
      setError((e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || 'Failed to toggle sudo')
    } finally {
      setActionLoading(false)
    }
  }

  const handleCreateGroup = async () => {
    if (!newGroup.name) return
    setActionLoading(true)
    try {
      await createGroup(newGroup)
      setSuccess(`Group ${newGroup.name} created`)
      setShowAddGroup(false)
      setNewGroup({ name: '' })
      await fetchData()
    } catch (e: unknown) {
      setError((e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || 'Failed to create group')
    } finally {
      setActionLoading(false)
    }
  }

  const handleDeleteGroup = async (name: string) => {
    setActionLoading(true)
    try {
      await deleteGroup(name)
      setSuccess(`Group ${name} deleted`)
      await fetchData()
    } catch (e: unknown) {
      setError((e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || `Failed to delete ${name}`)
    } finally {
      setActionLoading(false)
    }
  }

  if (loading) return <div className="p-6"><div className="animate-pulse h-96 bg-gray-800 rounded-xl" /></div>

  return (
    <div className="p-6 space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div className="flex items-center gap-2">
          <h1 className="text-xl font-semibold text-white">Users &amp; Groups</h1>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex bg-gray-800 rounded-lg p-1">
            <button onClick={() => setTab('users')} className={`px-3 py-1.5 text-sm rounded-md transition-colors ${tab === 'users' ? 'bg-blue-600 text-white' : 'text-gray-400 hover:text-white'}`}>
              Users
            </button>
            <button onClick={() => setTab('groups')} className={`px-3 py-1.5 text-sm rounded-md transition-colors ${tab === 'groups' ? 'bg-blue-600 text-white' : 'text-gray-400 hover:text-white'}`}>
              Groups
            </button>
          </div>
          {tab === 'users' ? (
            <button onClick={() => setShowAddUser(true)} disabled={actionLoading}
              className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-50">
              <UserPlus size={14} /> Add User
            </button>
          ) : (
            <button onClick={() => setShowAddGroup(true)} disabled={actionLoading}
              className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-50">
              <UserPlus size={14} /> Add Group
            </button>
          )}
        </div>
      </div>

      {error && <div className="bg-red-900/30 border border-red-800 rounded-xl p-3 text-red-400 text-sm flex items-center gap-2"><AlertCircle size={14} className="shrink-0" /><span>{error}</span><button onClick={dismissMsg} className="ml-auto text-red-400 hover:text-red-300"><X size={14} /></button></div>}
      {success && <div className="bg-emerald-900/30 border border-emerald-800 rounded-xl p-3 text-emerald-400 text-sm flex items-center gap-2"><CheckCircle2 size={14} className="shrink-0" /><span>{success}</span><button onClick={dismissMsg} className="ml-auto text-emerald-400 hover:text-emerald-300"><X size={14} /></button></div>}

      {tab === 'users' && data && (
        <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-800 text-gray-400">
                  <th className="text-left px-4 py-3 font-medium">User</th>
                  <th className="text-left px-4 py-3 font-medium hidden md:table-cell">UID</th>
                  <th className="text-left px-4 py-3 font-medium hidden lg:table-cell">Shell</th>
                  <th className="text-left px-4 py-3 font-medium hidden lg:table-cell">Home</th>
                  <th className="text-left px-4 py-3 font-medium hidden xl:table-cell">Groups</th>
                  <th className="text-right px-4 py-3 font-medium">Actions</th>
                </tr>
              </thead>
              <tbody>
                {data.users.map((u) => (
                  <tr key={u.username} className="border-b border-gray-800/50 hover:bg-gray-800/30">
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        <Users size={14} className="text-gray-500 shrink-0" />
                        <span className="text-white font-mono text-xs">{u.username}</span>
                        {u.is_sudo && <Shield size={12} className="text-amber-400" />}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-gray-400 text-xs hidden md:table-cell">{u.uid}</td>
                    <td className="px-4 py-3 text-gray-400 font-mono text-xs hidden lg:table-cell">{u.shell}</td>
                    <td className="px-4 py-3 text-gray-400 font-mono text-xs hidden lg:table-cell">{u.home}</td>
                    <td className="px-4 py-3 hidden xl:table-cell">
                      <div className="flex flex-wrap gap-1">
                        {u.groups.slice(0, 3).map((g) => (
                          <span key={g} className="px-1.5 py-0.5 bg-gray-800 rounded text-xs text-gray-300">{g}</span>
                        ))}
                        {u.groups.length > 3 && <span className="text-xs text-gray-500">+{u.groups.length - 3}</span>}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex items-center justify-end gap-1">
                        <button onClick={() => handleToggleSudo(u)} disabled={actionLoading}
                          className={`p-1.5 rounded transition-colors disabled:opacity-50 ${u.is_sudo ? 'text-amber-400 hover:text-amber-300 hover:bg-gray-800' : 'text-gray-500 hover:text-amber-400 hover:bg-gray-800'}`}
                          title={u.is_sudo ? 'Remove sudo' : 'Add sudo'}>
                          <Shield size={14} />
                        </button>
{u.uid >= 1000 && (
                           <button onClick={() => handleDeleteUser(u.username, false)} disabled={actionLoading}
                             className="p-1.5 text-gray-400 hover:text-red-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Delete">
                             <UserMinus size={14} />
                           </button>
                         )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === 'groups' && data && (
        <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-800 text-gray-400">
                  <th className="text-left px-4 py-3 font-medium">Group</th>
                  <th className="text-left px-4 py-3 font-medium hidden md:table-cell">GID</th>
                  <th className="text-left px-4 py-3 font-medium">Members</th>
                  <th className="text-right px-4 py-3 font-medium">Actions</th>
                </tr>
              </thead>
              <tbody>
                {data.groups.map((g) => (
                  <tr key={g.name} className="border-b border-gray-800/50 hover:bg-gray-800/30">
                    <td className="px-4 py-3 text-white font-mono text-xs">{g.name}</td>
                    <td className="px-4 py-3 text-gray-400 text-xs hidden md:table-cell">{g.gid}</td>
                    <td className="px-4 py-3">
                      <div className="flex flex-wrap gap-1">
                        {g.members.length > 0 ? g.members.slice(0, 5).map((m) => (
                          <span key={m} className="px-1.5 py-0.5 bg-gray-800 rounded text-xs text-gray-300">{m}</span>
                        )) : <span className="text-gray-600 text-xs">no members</span>}
                        {g.members.length > 5 && <span className="text-xs text-gray-500">+{g.members.length - 5}</span>}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-right">
                      {g.gid >= 1000 && (
                        <button onClick={() => handleDeleteGroup(g.name)} disabled={actionLoading}
                          className="p-1.5 text-gray-400 hover:text-red-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Delete">
                          <Trash2 size={14} />
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {showAddUser && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowAddUser(false)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-md w-full" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-semibold text-white mb-4">Add User</h3>
            <div className="space-y-3">
              <div>
                <label className="block text-xs text-gray-400 mb-1">Username</label>
                <input type="text" value={newUser.username} onChange={(e) => setNewUser({ ...newUser, username: e.target.value })}
                  className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
              </div>
              <div>
                <label className="block text-xs text-gray-400 mb-1">Password</label>
                <input type="password" value={newUser.password} onChange={(e) => setNewUser({ ...newUser, password: e.target.value })}
                  className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
              </div>
              <div>
                <label className="block text-xs text-gray-400 mb-1">Shell</label>
                <select value={newUser.shell} onChange={(e) => setNewUser({ ...newUser, shell: e.target.value })}
                  className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500">
                  <option value="/bin/bash">/bin/bash</option>
                  <option value="/bin/sh">/bin/sh</option>
                  <option value="/usr/sbin/nologin">/usr/sbin/nologin</option>
                  <option value="/bin/false">/bin/false</option>
                </select>
              </div>
            </div>
            <div className="flex gap-3 justify-end mt-4">
              <button onClick={() => setShowAddUser(false)} className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">Cancel</button>
              <button onClick={handleCreateUser} disabled={actionLoading || !newUser.username || !newUser.password}
                className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 text-white rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50">
                {actionLoading && <Loader2 size={14} className="animate-spin" />}
                Create
              </button>
            </div>
          </div>
        </div>
      )}

      {showAddGroup && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowAddGroup(false)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-sm w-full" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-semibold text-white mb-4">Add Group</h3>
            <div>
              <label className="block text-xs text-gray-400 mb-1">Group Name</label>
              <input type="text" value={newGroup.name} onChange={(e) => setNewGroup({ name: e.target.value })}
                className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
            </div>
            <div className="flex gap-3 justify-end mt-4">
              <button onClick={() => setShowAddGroup(false)} className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">Cancel</button>
              <button onClick={handleCreateGroup} disabled={actionLoading || !newGroup.name}
                className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 text-white rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50">
                {actionLoading && <Loader2 size={14} className="animate-spin" />}
                Create
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
