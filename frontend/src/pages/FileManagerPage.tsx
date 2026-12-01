import { useState, useEffect, useCallback, useMemo, useRef } from 'react'
import {
  getFiles, getFileContent, saveFileContent, saveFileContentAsRoot, createFileOrDir, renameFile,
  deleteFile, changePermissions, uploadFile, createArchive, downloadFile,
  checkZipDownload, downloadFilesZip
} from '../lib/api'
import type { FileInfo, FileContent as FileContentType } from '../types/api'
import { ResizableModal } from '../components/ResizableModal'
import { FileViewerModal, detectViewerKind, isEditableKind } from '../components/FileViewerModal'
import {
  FolderOpen, File, Download, Edit2, Eye, Trash2, Tag, Shield,
  Upload, ChevronRight, ArrowUp, ArrowDown, ArrowUpDown, FolderPlus, FilePlus, X,
  CheckCircle2, AlertCircle, Loader2, Archive, Lock, Search, FileArchive as FileArchiveIcon,
  Image as ImageIcon, Film, Music, FileText, FileSpreadsheet, FileCode
} from 'lucide-react'

function formatSize(bytes: number): string {
  if (bytes === 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  const i = Math.floor(Math.log(bytes) / Math.log(1024))
  return `${(bytes / Math.pow(1024, i)).toFixed(i > 0 ? 1 : 0)} ${units[i]}`
}

function formatRelativeTime(timestamp: number): string {
  if (!timestamp) return '—'
  const now = Date.now() / 1000
  const diff = now - timestamp
  if (diff < 60) return 'Just now'
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`
  if (diff < 86400) return `${Math.floor(diff / 3600)} hours ago`
  if (diff < 604800) return `${Math.floor(diff / 86400)} days ago`
  return new Date(timestamp * 1000).toLocaleDateString()
}

const FILE_MANAGER_PATH_KEY = 'systemhelm_last_path'
const FILE_MANAGER_SORT_KEY = 'systemhelm_files_sort_key'
const FILE_MANAGER_SORT_DIR_KEY = 'systemhelm_files_sort_dir'

// Must match MAX_ZIP_SIZE in backend/app/services/file_manager.py. The backend
// is the authority (it re-checks while building the archive); this copy only
// lets the button warn before the round trip.
const MAX_ZIP_BYTES = 50 * 1024 * 1024

type SortKey = 'name' | 'size' | 'octal' | 'owner' | 'modified'
type SortDir = 'asc' | 'desc'

const SORT_KEYS: SortKey[] = ['name', 'size', 'octal', 'owner', 'modified']

function getInitialSortKey(): SortKey {
  try {
    const v = localStorage.getItem(FILE_MANAGER_SORT_KEY)
    if (v && (SORT_KEYS as string[]).includes(v)) return v as SortKey
  } catch {
    // ignore — fall through to default
  }
  return 'name'
}

function getInitialSortDir(): SortDir {
  try {
    if (localStorage.getItem(FILE_MANAGER_SORT_DIR_KEY) === 'desc') return 'desc'
  } catch {
    // ignore — fall through to default
  }
  return 'asc'
}

function getLastPath(): string {
  try {
    return localStorage.getItem(FILE_MANAGER_PATH_KEY) || '/'
  } catch {
    return '/'
  }
}

function normalizePath(p: string): string {
  let t = p.trim() || '/'
  if (!t.startsWith('/')) t = '/' + t
  t = t.replace(/\/+/g, '/')
  if (t.length > 1 && t.endsWith('/')) t = t.slice(0, -1)
  return t
}

export default function FileManagerPage() {
  const [currentPath, setCurrentPath] = useState(getLastPath)
  const [pathInput, setPathInput] = useState(getLastPath)

  const [files, setFiles] = useState<FileInfo[]>([])
  const [loading, setLoading] = useState(true)
  const [navLoading, setNavLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [actionLoading, setActionLoading] = useState(false)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [sortKey, setSortKey] = useState<SortKey>(getInitialSortKey)
  const [sortDir, setSortDir] = useState<SortDir>(getInitialSortDir)
  const [nameFilter, setNameFilter] = useState('')

  const [viewerFile, setViewerFile] = useState<FileInfo | null>(null)
  const [showEditor, setShowEditor] = useState(false)
  const [editorFile, setEditorFile] = useState<FileInfo | null>(null)
  const [editorContent, setEditorContent] = useState<FileContentType | null>(null)
  const [editorText, setEditorText] = useState('')
  const [editorSaving, setEditorSaving] = useState(false)

  const [showCreateModal, setShowCreateModal] = useState(false)
  const [createIsDir, setCreateIsDir] = useState(false)
  const [createName, setCreateName] = useState('')

  const [showRenameModal, setShowRenameModal] = useState(false)
  const [renameTarget, setRenameTarget] = useState<FileInfo | null>(null)
  const [renameName, setRenameName] = useState('')

  const [showPermsModal, setShowPermsModal] = useState(false)
  const [permsTarget, setPermsTarget] = useState<FileInfo | null>(null)
  const [permsValue, setPermsValue] = useState('')

  const [showArchiveModal, setShowArchiveModal] = useState(false)
  const [archiveFormat, setArchiveFormat] = useState('zip')

  const [showDeleteModal, setShowDeleteModal] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<FileInfo | null>(null)

  const [showRootSaveConfirm, setShowRootSaveConfirm] = useState(false)

  const fileInputRef = useRef<HTMLInputElement>(null)

  useEffect(() => { document.title = 'SystemHelm - Files' }, [])

  const fetchFiles = useCallback(async (pathOverride?: string) => {
    setNavLoading(true)
    try {
      const data = await getFiles(pathOverride ?? currentPath)
      setFiles(data)
      setSelected(new Set())
      setError(null)
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status
      const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setError(status === 403 ? `Permission denied${msg ? ` — ${msg}` : ''}` : (msg || 'Failed to load directory'))
    } finally {
      setLoading(false)
      setNavLoading(false)
    }
  }, [currentPath])

  useEffect(() => { fetchFiles() }, [fetchFiles])

  const dismissMsg = () => { setError(null); setSuccess(null) }

  const navigateTo = (path: string) => {
    setCurrentPath(path)
    setPathInput(path)
    setSuccess(null)
    setNameFilter('')
    try {
      localStorage.setItem(FILE_MANAGER_PATH_KEY, path)
    } catch {
      // localStorage may be unavailable (private mode) — path just won't persist.
    }
  }

  const navigateUp = () => {
    if (currentPath === '/') return
    const parts = currentPath.split('/').filter(Boolean)
    parts.pop()
    navigateTo('/' + parts.join('/'))
  }

  const handlePathGo = () => {
    const target = normalizePath(pathInput)
    if (target === currentPath) {
      // Same path — just re-fetch the table contents in place
      void fetchFiles(target)
    } else {
      navigateTo(target)
    }
  }

  const breadcrumbs = () => {
    if (currentPath === '/') return [{ name: '/', path: '/' }]
    const parts = currentPath.split('/').filter(Boolean)
    const crumbs = [{ name: '/', path: '/' }]
    let acc = ''
    for (const p of parts) {
      acc += '/' + p
      crumbs.push({ name: p, path: acc })
    }
    return crumbs
  }

  const openCreateFile = () => { setCreateIsDir(false); setCreateName(''); setShowCreateModal(true) }
  const openCreateDir = () => { setCreateIsDir(true); setCreateName(''); setShowCreateModal(true) }
  const openRename = (file: FileInfo) => { setRenameTarget(file); setRenameName(file.name); setShowRenameModal(true) }
  const openPermissions = (file: FileInfo) => { setPermsTarget(file); setPermsValue(file.octal); setShowPermsModal(true) }
  const openDelete = (file: FileInfo) => { setDeleteTarget(file); setShowDeleteModal(true) }
  const openArchiveSelected = () => { if (selected.size > 0) setShowArchiveModal(true) }

  const handleCreate = async () => {
    if (!createName.trim()) return
    const fullPath = currentPath === '/' ? `/${createName}` : `${currentPath}/${createName}`
    setActionLoading(true)
    try {
      await createFileOrDir({ path: fullPath, is_dir: createIsDir })
      setSuccess(createIsDir ? 'Folder created' : 'File created')
      setShowCreateModal(false)
      setCreateName('')
      await fetchFiles()
    } catch (e: unknown) {
      setError(e instanceof Error && (e as { response?: { data?: { detail?: string } } }).response?.data?.detail || `Failed to create ${createIsDir ? 'folder' : 'file'}`)
    } finally {
      setActionLoading(false)
    }
  }

  const handleRename = async () => {
    if (!renameTarget || !renameName.trim()) return
    setActionLoading(true)
    try {
      await renameFile({ old_path: renameTarget.path, new_name: renameName })
      setSuccess(`Renamed to: ${renameName}`)
      setShowRenameModal(false)
      await fetchFiles()
    } catch (e: unknown) {
      setError(e instanceof Error && (e as { response?: { data?: { detail?: string } } }).response?.data?.detail || 'Failed to rename')
    } finally {
      setActionLoading(false)
    }
  }

  const handleDelete = async () => {
    if (!deleteTarget) return
    setActionLoading(true)
    try {
      await deleteFile(deleteTarget.path)
      setSuccess(`Deleted: ${deleteTarget.name}`)
      setShowDeleteModal(false)
      await fetchFiles()
    } catch (e: unknown) {
      setError(e instanceof Error && (e as { response?: { data?: { detail?: string } } }).response?.data?.detail || 'Failed to delete')
    } finally {
      setActionLoading(false)
    }
  }

  const handleDeleteSelected = async () => {
    setActionLoading(true)
    let count = 0
    for (const p of selected) {
      try {
        await deleteFile(p)
        count++
      } catch {
        // Best-effort bulk delete: skip files that fail and report the count deleted.
      }
    }
    setSuccess(`Deleted ${count} item(s)`)
    setSelected(new Set())
    setShowDeleteModal(false)
    await fetchFiles()
    setActionLoading(false)
  }

  const handlePerms = async () => {
    if (!permsTarget || !permsValue.trim()) return
    setActionLoading(true)
    try {
      await changePermissions({ path: permsTarget.path, mode: permsValue })
      setSuccess('Permissions updated')
      setShowPermsModal(false)
      await fetchFiles()
    } catch (e: unknown) {
      setError(e instanceof Error && (e as { response?: { data?: { detail?: string } } }).response?.data?.detail || 'Failed to change permissions')
    } finally {
      setActionLoading(false)
    }
  }

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setActionLoading(true)
    try {
      const fullPath = currentPath === '/' ? `/${file.name}` : `${currentPath}/${file.name}`
      await uploadFile(fullPath, file)
      setSuccess(`Uploaded: ${file.name}`)
      await fetchFiles()
    } catch (err: unknown) {
      setError(err instanceof Error && (err as { response?: { data?: { detail?: string } } }).response?.data?.detail || 'Upload failed')
    } finally {
      setActionLoading(false)
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }

  const openViewer = (file: FileInfo) => {
    if (file.is_dir) {
      navigateTo(file.path)
      return
    }
    setViewerFile(file)
  }

  const openEditor = async (file: FileInfo, preloaded?: FileContentType) => {
    if (file.is_dir) {
      navigateTo(file.path)
      return
    }
    setViewerFile(null)
    setEditorFile(file)
    if (preloaded) {
      setEditorContent(preloaded)
      setEditorText(preloaded.is_binary ? '[Binary file]' : preloaded.content)
      setShowEditor(true)
      return
    }
    setActionLoading(true)
    try {
      const data = await getFileContent(file.path)
      setEditorContent(data)
      setEditorText(data.is_binary ? '[Binary file]' : data.content)
      setShowEditor(true)
    } catch {
      setError('Failed to read file')
    } finally {
      setActionLoading(false)
    }
  }

  const renderFileIcon = (f: FileInfo) => {
    if (f.is_dir) return <FolderOpen size={16} className="text-amber-400 shrink-0" />
    const kind = detectViewerKind(f.name)
    if (kind === 'image') return <ImageIcon size={16} className="text-emerald-400 shrink-0" />
    if (kind === 'video') return <Film size={16} className="text-purple-400 shrink-0" />
    if (kind === 'audio') return <Music size={16} className="text-pink-400 shrink-0" />
    if (kind === 'pdf') return <FileText size={16} className="text-red-400 shrink-0" />
    if (kind === 'markdown') return <FileText size={16} className="text-sky-400 shrink-0" />
    if (kind === 'csv') return <FileSpreadsheet size={16} className="text-teal-400 shrink-0" />
    if (kind === 'json') return <FileCode size={16} className="text-amber-300 shrink-0" />
    if (kind === 'binary') return <FileArchiveIcon size={16} className="text-gray-400 shrink-0" />
    return <File size={16} className="text-blue-400 shrink-0" />
  }

  const saveEditor = async () => {
    if (!editorContent) return
    setEditorSaving(true)
    try {
      await saveFileContent({ path: editorContent.path, content: editorText, encoding: editorContent.encoding, is_binary: false })
      setSuccess('File saved')
      setShowEditor(false)
      setEditorContent(null)
      setShowRootSaveConfirm(false)
      await fetchFiles()
    } catch (e: unknown) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      if (detail?.includes('Permission denied')) {
        setShowRootSaveConfirm(true)
      } else {
        setError(detail || 'Failed to save file')
      }
    } finally {
      setEditorSaving(false)
    }
  }

  const saveEditorAsRoot = async () => {
    if (!editorContent) return
    setEditorSaving(true)
    try {
      await saveFileContentAsRoot({ path: editorContent.path, content: editorText, encoding: editorContent.encoding, is_binary: false })
      setSuccess('File saved (as root)')
      setShowEditor(false)
      setEditorContent(null)
      setShowRootSaveConfirm(false)
      await fetchFiles()
    } catch (e: unknown) {
      setError((e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || 'Failed to save file')
      setShowRootSaveConfirm(false)
    } finally {
      setEditorSaving(false)
    }
  }

  const handleArchive = async () => {
    if (selected.size === 0) return
    setActionLoading(true)
    const paths = Array.from(selected)
    const archivePath = currentPath === '/' ? `/archive.${archiveFormat}` : `${currentPath}/archive.${archiveFormat}`
    try {
      await createArchive({ paths, archive_path: archivePath, format: archiveFormat })
      setSuccess('Archive created')
      setShowArchiveModal(false)
      setSelected(new Set())
      await fetchFiles()
    } catch (e: unknown) {
      setError(e instanceof Error && (e as { response?: { data?: { detail?: string } } }).response?.data?.detail || 'Failed to create archive')
    } finally {
      setActionLoading(false)
    }
  }

  const toggleSelect = (path: string) => {
    const newSelected = new Set(selected)
    if (newSelected.has(path)) {
      newSelected.delete(path)
    } else {
      newSelected.add(path)
    }
    setSelected(newSelected)
  }

  const handleSort = (key: SortKey) => {
    if (key === sortKey) {
      const next: SortDir = sortDir === 'asc' ? 'desc' : 'asc'
      setSortDir(next)
      try {
        localStorage.setItem(FILE_MANAGER_SORT_DIR_KEY, next)
      } catch {
        // ignore persistence errors
      }
    } else {
      // New column: newest-first for Modified, A–Z / smallest-first otherwise
      const next: SortDir = key === 'modified' ? 'desc' : 'asc'
      setSortKey(key)
      setSortDir(next)
      try {
        localStorage.setItem(FILE_MANAGER_SORT_KEY, key)
        localStorage.setItem(FILE_MANAGER_SORT_DIR_KEY, next)
      } catch {
        // ignore persistence errors
      }
    }
  }

  const sortedFiles = useMemo(() => {
    const dirMult = sortDir === 'asc' ? 1 : -1
    return [...files].sort((a, b) => {
      // Directories always group first, files group second
      if (a.is_dir && !b.is_dir) return -1
      if (!a.is_dir && b.is_dir) return 1
      switch (sortKey) {
        case 'size':
          return (a.size - b.size) * dirMult || a.name.localeCompare(b.name)
        case 'octal':
          return a.octal.localeCompare(b.octal) * dirMult || a.name.localeCompare(b.name)
        case 'owner':
          return `${a.owner}:${a.group}`.localeCompare(`${b.owner}:${b.group}`) * dirMult
            || a.name.localeCompare(b.name)
        case 'modified':
          return (a.modified - b.modified) * dirMult || a.name.localeCompare(b.name)
        case 'name':
        default:
          return a.name.localeCompare(b.name) * dirMult
      }
    })
  }, [files, sortKey, sortDir])

  const renderSortIcon = (key: SortKey) => {
    if (key !== sortKey) return <ArrowUpDown size={12} className="opacity-50" />
    return sortDir === 'asc' ? <ArrowUp size={12} /> : <ArrowDown size={12} />
  }

  const filteredFiles = useMemo(() => {
    const q = nameFilter.trim().toLowerCase().replace(/^\*/, '')
    if (!q) return sortedFiles
    return sortedFiles.filter(f => f.name.toLowerCase().includes(q))
  }, [sortedFiles, nameFilter])

  const toggleSelectAll = () => {
    const visible = filteredFiles.map(f => f.path)
    const allVisibleSelected = visible.length > 0 && visible.every(p => selected.has(p))
    if (allVisibleSelected) {
      setSelected(prev => {
        const next = new Set(prev)
        visible.forEach(p => next.delete(p))
        return next
      })
    } else {
      setSelected(prev => new Set([...prev, ...visible]))
    }
  }

  const allVisibleSelected = filteredFiles.length > 0 && filteredFiles.every(f => selected.has(f.path))

  const handleDownload = (file: FileInfo) => {
    window.location.href = downloadFile(file.path)
  }

  // Size the selection from what the listing already knows. Directories are
  // unknown here (their contents are not listed), so the real total comes back
  // from the backend pre-check below. Keyed off `files`, not the filtered
  // view, so a name filter cannot make a selected row "disappear".
  const selectedFiles = useMemo(
    () => files.filter(f => selected.has(f.path)),
    [files, selected]
  )
  const selectedSize = useMemo(
    () => selectedFiles.reduce((sum, f) => sum + (f.is_file ? f.size : 0), 0),
    [selectedFiles]
  )
  const hasSelectedDir = selectedFiles.some(f => f.is_dir)
  const selectionTooBig = selectedSize > MAX_ZIP_BYTES

  const handleDownloadSelected = async () => {
    const paths = Array.from(selected)
    if (paths.length === 0) return
    // A single plain file needs no archive: stream it as-is.
    if (paths.length === 1 && selectedFiles.length === 1 && selectedFiles[0].is_file) {
      handleDownload(selectedFiles[0])
      return
    }
    setActionLoading(true)
    try {
      // Stat-only pre-check: turns an over-limit selection (or a folder bigger
      // than the listing suggests) into a readable error instead of a browser
      // download that fails with a raw 413 page.
      const check = await checkZipDownload(paths)
      setSuccess(
        `Preparing ${check.file_count} file(s)` +
        `${check.dir_count ? ` in ${check.dir_count} folder(s)` : ''} · ${formatSize(check.total_size)}`
      )
      window.location.href = downloadFilesZip(paths)
      setSelected(new Set())
    } catch (e: unknown) {
      setError((e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || 'Failed to prepare the ZIP download')
    } finally {
      setActionLoading(false)
    }
  }

  if (loading) return <div className="p-6"><div className="animate-pulse h-96 bg-gray-800 rounded-xl" /></div>

  return (
    <div className="p-6 space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <h1 className="text-xl font-semibold text-white">File Manager</h1>
        <div className="flex items-center gap-2 flex-wrap">
          <button onClick={navigateUp} disabled={currentPath === '/'}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-gray-800 hover:bg-gray-700 text-gray-300 text-sm rounded-lg transition-colors disabled:opacity-50" title="Parent directory">
            <ArrowUp size={14} /> Up
          </button>
          <button onClick={openCreateFile}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-gray-800 hover:bg-gray-700 text-gray-300 text-sm rounded-lg transition-colors">
            <FilePlus size={14} /> New File
          </button>
          <button onClick={openCreateDir}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-gray-800 hover:bg-gray-700 text-gray-300 text-sm rounded-lg transition-colors">
            <FolderPlus size={14} /> New Folder
          </button>
          <button onClick={() => fileInputRef.current?.click()} disabled={actionLoading}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-gray-800 hover:bg-gray-700 text-gray-300 text-sm rounded-lg transition-colors disabled:opacity-50">
            <Upload size={14} /> Upload
          </button>
          <input ref={fileInputRef} type="file" className="hidden" onChange={handleUpload} />
        </div>
      </div>

      <div className="flex items-center gap-1 text-sm text-gray-400 flex-wrap">
        {breadcrumbs().map((c, i, arr) => (
          <span key={c.path} className="flex items-center gap-1">
            {i > 0 && <ChevronRight size={12} />}
            <button onClick={() => navigateTo(c.path)}
              className={`hover:text-blue-400 transition-colors ${i === arr.length - 1 ? 'text-white font-medium' : ''}`}>
              {c.name}
            </button>
          </span>
        ))}
      </div>
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); handlePathGo() }}>
        <input type="text" value={pathInput} onChange={(e) => setPathInput(e.target.value)}
          className="flex-1 px-3 py-1.5 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm font-mono focus:outline-none focus:ring-2 focus:ring-blue-500"
          placeholder="/path/to/directory" aria-label="Directory path" />
        <button type="submit" disabled={navLoading}
          className="px-4 py-1.5 bg-blue-600 hover:bg-blue-700 text-white text-sm rounded-lg transition-colors flex items-center gap-1.5 disabled:opacity-50">
          {navLoading && <Loader2 size={14} className="animate-spin" />} Go
        </button>
      </form>

      {selected.size > 0 && (
        <div className="flex flex-wrap items-center gap-2 px-3 py-2 bg-blue-900/30 border border-blue-800 rounded-xl text-blue-300 text-sm">
          <span>{selected.size} selected</span>
          {!hasSelectedDir && <span className="text-blue-400/80">· {formatSize(selectedSize)}</span>}
          {selectionTooBig && (
            <span className="flex items-center gap-1 text-amber-400">
              <AlertCircle size={13} />
              {formatSize(selectedSize)} exceeds the {formatSize(MAX_ZIP_BYTES)} ZIP limit
            </span>
          )}
          <button onClick={() => setSelected(new Set())} className="text-blue-400 hover:text-blue-300" title="Clear selection"><X size={14} /></button>
          <div className="flex-1" />
          <button onClick={handleDownloadSelected} disabled={actionLoading || selectionTooBig}
            className="flex items-center gap-1 px-2 py-1 bg-blue-600 hover:bg-blue-700 text-white text-xs rounded transition-colors disabled:opacity-50"
            title={`Download the selection as one ZIP (max ${formatSize(MAX_ZIP_BYTES)} combined)`}>
            {actionLoading ? <Loader2 size={12} className="animate-spin" /> : <FileArchiveIcon size={12} />} Download ZIP
          </button>
          <button onClick={openArchiveSelected} disabled={actionLoading}
            className="flex items-center gap-1 px-2 py-1 bg-blue-600 hover:bg-blue-700 text-white text-xs rounded transition-colors disabled:opacity-50">
            <Archive size={12} /> Archive
          </button>
          <button onClick={() => setShowDeleteModal(true)} disabled={actionLoading}
            className="flex items-center gap-1 px-2 py-1 bg-red-600 hover:bg-red-700 text-white text-xs rounded transition-colors disabled:opacity-50">
            <Trash2 size={12} /> Delete
          </button>
        </div>
      )}

      {error && <div className="bg-red-900/30 border border-red-800 rounded-xl p-3 text-red-400 text-sm flex items-center gap-2"><AlertCircle size={14} className="shrink-0" /><span>{error}</span><button onClick={dismissMsg} className="ml-auto text-red-400 hover:text-red-300"><X size={14} /></button></div>}
      {success && <div className="bg-emerald-900/30 border border-emerald-800 rounded-xl p-3 text-emerald-400 text-sm flex items-center gap-2"><CheckCircle2 size={14} className="shrink-0" /><span>{success}</span><button onClick={dismissMsg} className="ml-auto text-emerald-400 hover:text-emerald-300"><X size={14} /></button></div>}

      <div className="flex items-center gap-2">
        <div className="relative flex-1">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-500 pointer-events-none" />
          <input type="text" value={nameFilter} onChange={(e) => setNameFilter(e.target.value)}
            className="w-full pl-9 pr-8 py-1.5 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 placeholder-gray-500"
            placeholder='Filter by name or extension (e.g. "report" or ".log")' aria-label="Filter files by name" />
          {nameFilter && (
            <button onClick={() => setNameFilter('')} className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-500 hover:text-gray-300" title="Clear filter">
              <X size={14} />
            </button>
          )}
        </div>
        {nameFilter.trim() && (
          <span className="text-xs text-gray-400 whitespace-nowrap">{filteredFiles.length} of {files.length} shown</span>
        )}
      </div>

      <div className={`bg-gray-900 border border-gray-800 rounded-xl overflow-hidden transition-opacity ${navLoading ? 'opacity-60' : ''}`}>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-gray-800 text-gray-400">
                <th className="text-left px-3 py-3 w-8">
                  <input type="checkbox" checked={allVisibleSelected} onChange={toggleSelectAll}
                    className="rounded border-gray-600 bg-gray-800 text-blue-500 focus:ring-blue-500" />
                </th>
                <th className="text-left px-3 py-3 font-medium" aria-sort={sortKey === 'name' ? (sortDir === 'asc' ? 'ascending' : 'descending') : 'none'}>
                  <button onClick={() => handleSort('name')}
                    className={`inline-flex items-center gap-1.5 hover:text-white transition-colors ${sortKey === 'name' ? 'text-white' : ''}`}
                    title="Sort by name">
                    Name {renderSortIcon('name')}
                  </button>
                </th>
                <th className="text-left px-3 py-3 font-medium w-24 hidden md:table-cell" aria-sort={sortKey === 'size' ? (sortDir === 'asc' ? 'ascending' : 'descending') : 'none'}>
                  <button onClick={() => handleSort('size')}
                    className={`inline-flex items-center gap-1.5 hover:text-white transition-colors ${sortKey === 'size' ? 'text-white' : ''}`}
                    title="Sort by size">
                    Size {renderSortIcon('size')}
                  </button>
                </th>
                <th className="text-left px-3 py-3 font-medium w-28 hidden lg:table-cell" aria-sort={sortKey === 'octal' ? (sortDir === 'asc' ? 'ascending' : 'descending') : 'none'}>
                  <button onClick={() => handleSort('octal')}
                    className={`inline-flex items-center gap-1.5 hover:text-white transition-colors ${sortKey === 'octal' ? 'text-white' : ''}`}
                    title="Sort by permissions">
                    Permissions {renderSortIcon('octal')}
                  </button>
                </th>
                <th className="text-left px-3 py-3 font-medium w-20 hidden lg:table-cell" aria-sort={sortKey === 'owner' ? (sortDir === 'asc' ? 'ascending' : 'descending') : 'none'}>
                  <button onClick={() => handleSort('owner')}
                    className={`inline-flex items-center gap-1.5 hover:text-white transition-colors ${sortKey === 'owner' ? 'text-white' : ''}`}
                    title="Sort by owner">
                    Owner {renderSortIcon('owner')}
                  </button>
                </th>
                <th className="text-left px-3 py-3 font-medium w-28 hidden md:table-cell" aria-sort={sortKey === 'modified' ? (sortDir === 'asc' ? 'ascending' : 'descending') : 'none'}>
                  <button onClick={() => handleSort('modified')}
                    className={`inline-flex items-center gap-1.5 hover:text-white transition-colors ${sortKey === 'modified' ? 'text-white' : ''}`}
                    title="Sort by modified date">
                    Modified {renderSortIcon('modified')}
                  </button>
                </th>
                <th className="text-right px-3 py-3 font-medium w-40">Actions</th>
              </tr>
            </thead>
            <tbody>
              {filteredFiles.length === 0 ? (
                <tr><td colSpan={7} className="px-6 py-12 text-center text-gray-500">
                  {files.length === 0 ? (
                    'Empty directory'
                  ) : (
                    <span>No files match <span className="text-white font-mono">"{nameFilter.trim()}"</span>
                      <button onClick={() => setNameFilter('')} className="text-blue-400 hover:text-blue-300 ml-2">Clear filter</button>
                    </span>
                  )}
                </td></tr>
              ) : filteredFiles.map((f) => (
                <tr key={f.path} className={`border-b border-gray-800/50 ${selected.has(f.path) ? 'bg-blue-900/20' : 'hover:bg-gray-800/30'}`}>
                  <td className="px-3 py-2">
                    <input type="checkbox" checked={selected.has(f.path)} onChange={() => toggleSelect(f.path)}
                      className="rounded border-gray-600 bg-gray-800 text-blue-500 focus:ring-blue-500" />
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex items-center gap-2">
                      {renderFileIcon(f)}
                      {f.is_dir ? (
                        <button onClick={() => navigateTo(f.path)} className="text-blue-400 hover:text-blue-300 truncate text-left font-medium">
                          {f.name}
                        </button>
                      ) : (
                        <button onClick={() => openViewer(f)} className="text-gray-300 hover:text-white truncate text-left">
                          {f.name}
                        </button>
                      )}
                      {f.is_link && <span className="text-xs text-purple-400">→</span>}
                    </div>
                  </td>
                  <td className="px-3 py-2 text-gray-400 hidden md:table-cell">{f.is_dir ? '—' : formatSize(f.size)}</td>
                  <td className="px-3 py-2 hidden lg:table-cell">
                    <code className="text-xs bg-gray-800 px-1.5 py-0.5 rounded text-amber-300 font-mono">{f.octal}</code>
                  </td>
                  <td className="px-3 py-2 text-gray-500 hidden lg:table-cell">{f.owner}:{f.group}</td>
                  <td className="px-3 py-2 text-gray-400 hidden md:table-cell">{formatRelativeTime(f.modified)}</td>
                  <td className="px-3 py-2 text-right">
                    <div className="flex items-center justify-end gap-0.5">
                      {f.is_file && (
                        <button onClick={() => openViewer(f)} disabled={actionLoading}
                          className="p-1.5 text-gray-400 hover:text-sky-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="View">
                          <Eye size={14} />
                        </button>
                      )}
                      {f.is_file && isEditableKind(detectViewerKind(f.name), f.name) && (
                        <button onClick={() => openEditor(f)} disabled={actionLoading}
                          className="p-1.5 text-gray-400 hover:text-blue-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Edit">
                          <Edit2 size={14} />
                        </button>
                      )}
                      {f.is_file && (
                        <button onClick={() => handleDownload(f)}
                          className="p-1.5 text-gray-400 hover:text-emerald-400 hover:bg-gray-800 rounded transition-colors" title="Download">
                          <Download size={14} />
                        </button>
                      )}
                      <button onClick={() => openRename(f)} disabled={actionLoading}
                        className="p-1.5 text-gray-400 hover:text-purple-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Rename">
                        <Tag size={14} />
                      </button>
                      <button onClick={() => openPermissions(f)} disabled={actionLoading}
                        className="p-1.5 text-gray-400 hover:text-amber-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Permissions">
                        <Shield size={14} />
                      </button>
                      <button onClick={() => openDelete(f)} disabled={actionLoading}
                        className="p-1.5 text-gray-400 hover:text-red-400 hover:bg-gray-800 rounded transition-colors disabled:opacity-50" title="Delete">
                        <Trash2 size={14} />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Multi-type file viewer modal (Markdown, Images, Video, Audio, PDF, JSON, CSV, Code/Text) */}
      <FileViewerModal
        file={viewerFile}
        onClose={() => setViewerFile(null)}
        onEdit={(f, loaded) => openEditor(f, loaded)}
      />

      {/* Editor modal — ResizableModal: drag the header to move, any edge or
          corner to resize, or hit Maximize. It opens at most of the viewport
          and can be stretched to fill the screen. */}
      <ResizableModal
        open={showEditor && editorContent !== null}
        onClose={() => { setShowEditor(false); setEditorContent(null); setEditorFile(null) }}
        title={editorContent?.path ?? ''}
        subtitle={editorContent?.is_binary ? 'Binary file — read only' : undefined}
        headerActions={editorContent && !editorContent.is_binary ? (
          <div className="flex items-center gap-1.5">
            {editorFile && (
              <button
                onClick={() => {
                  const target = editorFile
                  setShowEditor(false)
                  setEditorContent(null)
                  setEditorFile(null)
                  setViewerFile(target)
                }}
                className="px-2.5 py-1.5 text-xs bg-gray-800 hover:bg-gray-700 border border-gray-700 text-gray-200 rounded-lg transition-colors flex items-center gap-1"
                title="Switch to read-only viewer"
              >
                <Eye size={12} /> View
              </button>
            )}
            <button onClick={saveEditor} disabled={editorSaving}
              className="px-3 py-1.5 text-xs bg-blue-600 hover:bg-blue-700 text-white rounded-lg transition-colors flex items-center gap-1.5 disabled:opacity-50">
              {editorSaving && <Loader2 size={12} className="animate-spin" />} Save
            </button>
          </div>
        ) : null}
      >
        <textarea value={editorText} onChange={(e) => setEditorText(e.target.value)} readOnly={editorContent?.is_binary}
          className="flex-1 min-h-0 w-full p-4 bg-[#0a0a0a] text-gray-300 font-mono text-sm resize-none focus:outline-none"
          spellCheck={false} />
      </ResizableModal>

      {/* Create file/dir modal */}
      {showCreateModal && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowCreateModal(false)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-sm w-full" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-semibold text-white mb-4">New {createIsDir ? 'Folder' : 'File'}</h3>
            <input type="text" value={createName} onChange={(e) => setCreateName(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleCreate()} autoFocus
              className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm font-mono focus:outline-none focus:ring-2 focus:ring-blue-500 mb-4"
              placeholder={createIsDir ? 'folder-name' : 'filename.txt'} />
            <div className="flex gap-3 justify-end">
              <button onClick={() => setShowCreateModal(false)} className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">Cancel</button>
              <button onClick={handleCreate} disabled={actionLoading || !createName.trim()}
                className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 text-white rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50">
                {actionLoading && <Loader2 size={14} className="animate-spin" />} Create
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Rename modal */}
      {showRenameModal && renameTarget && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowRenameModal(false)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-sm w-full" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-semibold text-white mb-4">Rename</h3>
            <input type="text" value={renameName} onChange={(e) => setRenameName(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleRename()} autoFocus
              className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm font-mono focus:outline-none focus:ring-2 focus:ring-blue-500 mb-4" />
            <div className="flex gap-3 justify-end">
              <button onClick={() => setShowRenameModal(false)} className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">Cancel</button>
              <button onClick={handleRename} disabled={actionLoading || !renameName.trim()}
                className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 text-white rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50">
                {actionLoading && <Loader2 size={14} className="animate-spin" />} Rename
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Permissions modal */}
      {showPermsModal && permsTarget && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowPermsModal(false)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-sm w-full" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-semibold text-white mb-2 flex items-center gap-2"><Lock size={18} /> Permissions</h3>
            <p className="text-xs text-gray-400 mb-4 font-mono break-all">{permsTarget.path}</p>
            <div className="mb-4">
              <label className="block text-xs text-gray-400 mb-1">Octal mode</label>
              <input type="text" value={permsValue} onChange={(e) => setPermsValue(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handlePerms()} autoFocus
                className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm font-mono focus:outline-none focus:ring-2 focus:ring-blue-500"
                placeholder="755" />
            </div>
            <div className="flex gap-3 justify-end">
              <button onClick={() => setShowPermsModal(false)} className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">Cancel</button>
              <button onClick={handlePerms} disabled={actionLoading || !permsValue.trim()}
                className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 text-white rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50">
                {actionLoading && <Loader2 size={14} className="animate-spin" />} Apply
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Delete confirm */}
      {showDeleteModal && deleteTarget && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowDeleteModal(false)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-sm w-full" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-semibold text-white mb-2">Delete</h3>
            <p className="text-sm text-gray-400 mb-4">Delete <span className="text-white font-mono">{deleteTarget.name}</span>?</p>
            <div className="flex gap-3 justify-end">
              <button onClick={() => setShowDeleteModal(false)} className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">Cancel</button>
              <button onClick={handleDelete} disabled={actionLoading}
                className="px-4 py-2 text-sm bg-red-600 hover:bg-red-700 text-white rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50">
                {actionLoading && <Loader2 size={14} className="animate-spin" />} Delete
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Delete multiple confirm */}
      {showDeleteModal && !deleteTarget && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowDeleteModal(false)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-sm w-full" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-semibold text-white mb-2">Delete {selected.size} items?</h3>
            <p className="text-sm text-gray-400 mb-4">This action cannot be undone.</p>
            <div className="flex gap-3 justify-end">
              <button onClick={() => setShowDeleteModal(false)} className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">Cancel</button>
              <button onClick={handleDeleteSelected} disabled={actionLoading}
                className="px-4 py-2 text-sm bg-red-600 hover:bg-red-700 text-white rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50">
                {actionLoading && <Loader2 size={14} className="animate-spin" />} Delete
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Archive modal */}
      {showArchiveModal && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowArchiveModal(false)}>
          <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-sm w-full" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-semibold text-white mb-4 flex items-center gap-2"><Archive size={18} /> Create Archive</h3>
            <div className="mb-4">
              <label className="block text-xs text-gray-400 mb-1">Format</label>
              <select value={archiveFormat} onChange={(e) => setArchiveFormat(e.target.value)}
                className="w-full px-3 py-2 bg-gray-800 border border-gray-700 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500">
                <option value="zip">ZIP</option>
                <option value="gztar">tar.gz</option>
                <option value="tar">tar</option>
              </select>
            </div>
            <p className="text-xs text-gray-500 mb-4">{selected.size} file(s) → archive.{archiveFormat}</p>
            <div className="flex gap-3 justify-end">
              <button onClick={() => setShowArchiveModal(false)} className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">Cancel</button>
              <button onClick={handleArchive} disabled={actionLoading}
                className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 text-white rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50">
                {actionLoading && <Loader2 size={14} className="animate-spin" />} Create
              </button>
            </div>
          </div>
        </div>
      )}

      {showRootSaveConfirm && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowRootSaveConfirm(false)}>
          <div className="bg-gray-900 border border-amber-700 rounded-xl p-6 max-w-sm w-full" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-semibold text-white mb-2 flex items-center gap-2"><Shield size={18} className="text-amber-400" /> Permission Denied</h3>
            <p className="text-sm text-gray-400 mb-1">This file is not writable by your user.</p>
            <p className="text-sm text-amber-300 mb-4 font-mono text-xs break-all">{editorContent?.path}</p>
            <p className="text-sm text-gray-400 mb-4">Save as root? This will change file ownership to <span className="text-white font-mono">root:root</span>.</p>
            <div className="flex gap-3 justify-end">
              <button onClick={() => setShowRootSaveConfirm(false)} className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors">Cancel</button>
              <button onClick={saveEditorAsRoot} disabled={editorSaving}
                className="px-4 py-2 text-sm bg-amber-600 hover:bg-amber-700 text-white rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50">
                {editorSaving && <Loader2 size={14} className="animate-spin" />} Save as root
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
