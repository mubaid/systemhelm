import { useEffect, useMemo, useState } from 'react'
import {
  Check,
  Code2,
  Copy,
  Download,
  Edit2,
  ExternalLink,
  Eye,
  File as FileIcon,
  Loader2,
  Music,
  RotateCw,
  Table2,
  WrapText,
  ZoomIn,
  ZoomOut,
} from 'lucide-react'
import { ResizableModal } from './ResizableModal'
import { MarkdownRenderer } from '../lib/markdown'
import { downloadFile, getFileContent, previewFile } from '../lib/api'
import type { FileContent, FileInfo } from '../types/api'

export type ViewerKind =
  | 'markdown'
  | 'image'
  | 'video'
  | 'audio'
  | 'pdf'
  | 'json'
  | 'csv'
  | 'text'
  | 'binary'

const MARKDOWN_EXTS = new Set(['.md', '.markdown', '.mdx'])
const IMAGE_EXTS = new Set(['.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.ico', '.avif', '.svg'])
const VIDEO_EXTS = new Set(['.mp4', '.m4v', '.webm', '.ogv', '.mov'])
const AUDIO_EXTS = new Set(['.mp3', '.wav', '.ogg', '.flac', '.aac', '.m4a', '.opus'])
const PDF_EXTS = new Set(['.pdf'])
const JSON_EXTS = new Set(['.json'])
const CSV_EXTS = new Set(['.csv', '.tsv'])
const NON_PREVIEW_BINARY_EXTS = new Set([
  '.zip', '.tar', '.gz', '.tgz', '.bz2', '.xz', '.rar', '.7z',
  '.pyc', '.pyo', '.so', '.o', '.a', '.exe', '.dll', '.bin', '.elf',
  '.db', '.sqlite', '.sqlite3', '.woff', '.woff2', '.ttf', '.eot',
])

export function detectViewerKind(filename: string): ViewerKind {
  const lower = filename.toLowerCase()
  const dot = lower.lastIndexOf('.')
  const ext = dot >= 0 ? lower.slice(dot) : ''
  if (MARKDOWN_EXTS.has(ext)) return 'markdown'
  if (IMAGE_EXTS.has(ext)) return 'image'
  if (VIDEO_EXTS.has(ext)) return 'video'
  if (AUDIO_EXTS.has(ext)) return 'audio'
  if (PDF_EXTS.has(ext)) return 'pdf'
  if (JSON_EXTS.has(ext)) return 'json'
  if (CSV_EXTS.has(ext)) return 'csv'
  if (NON_PREVIEW_BINARY_EXTS.has(ext)) return 'binary'
  return 'text'
}

export function isEditableKind(kind: ViewerKind, filename: string): boolean {
  if (kind === 'markdown' || kind === 'json' || kind === 'csv' || kind === 'text') return true
  if (kind === 'image' && filename.toLowerCase().endsWith('.svg')) return true
  return false
}

function formatSize(bytes: number): string {
  if (bytes === 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  const i = Math.floor(Math.log(bytes) / Math.log(1024))
  return `${(bytes / Math.pow(1024, i)).toFixed(i > 0 ? 1 : 0)} ${units[i]}`
}

function parseDelimited(text: string, delimiter: string): string[][] {
  const rows: string[][] = []
  let row: string[] = []
  let field = ''
  let inQuotes = false
  const src = text.replace(/\r\n/g, '\n')

  for (let i = 0; i < src.length; i++) {
    const ch = src[i]
    if (inQuotes) {
      if (ch === '"' && src[i + 1] === '"') {
        field += '"'
        i++
      } else if (ch === '"') {
        inQuotes = false
      } else {
        field += ch
      }
    } else if (ch === '"') {
      inQuotes = true
    } else if (ch === delimiter) {
      row.push(field)
      field = ''
    } else if (ch === '\n') {
      row.push(field)
      rows.push(row)
      row = []
      field = ''
    } else {
      field += ch
    }
  }
  if (field.length > 0 || row.length > 0) {
    row.push(field)
    rows.push(row)
  }
  return rows.filter((r) => !(r.length === 1 && r[0] === ''))
}

interface FileViewerModalProps {
  file: FileInfo | null
  onClose: () => void
  onEdit: (file: FileInfo, loadedContent?: FileContent) => void
}

export function FileViewerModal({ file, onClose, onEdit }: FileViewerModalProps) {
  const kind = useMemo(() => (file ? detectViewerKind(file.name) : 'binary'), [file])
  const needsTextFetch =
    kind === 'markdown' || kind === 'json' || kind === 'csv' || kind === 'text'

  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [content, setContent] = useState<FileContent | null>(null)
  const [viewMode, setViewMode] = useState<'rendered' | 'raw'>('rendered')
  const [wrapLines, setWrapLines] = useState(false)
  const [copied, setCopied] = useState(false)

  // Image viewer controls
  const [zoom, setZoom] = useState(1)
  const [rotation, setRotation] = useState(0)
  const [imgDims, setImgDims] = useState<{ w: number; h: number } | null>(null)

  useEffect(() => {
    if (!file) {
      setContent(null)
      setError(null)
      setLoading(false)
      return
    }
    setViewMode('rendered')
    setZoom(1)
    setRotation(0)
    setImgDims(null)
    setCopied(false)
    setError(null)

    if (!needsTextFetch) {
      setContent(null)
      setLoading(false)
      return
    }

    let cancelled = false
    setLoading(true)
    getFileContent(file.path)
      .then((data) => {
        if (!cancelled) setContent(data)
      })
      .catch((e: unknown) => {
        if (!cancelled) {
          const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
          setError(detail || 'Failed to load file content')
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [file, needsTextFetch])

  const formattedJson = useMemo(() => {
    if (kind !== 'json' || !content || content.is_binary) return null
    try {
      return JSON.stringify(JSON.parse(content.content), null, 2)
    } catch {
      return null
    }
  }, [kind, content])

  const csvRows = useMemo(() => {
    if (kind !== 'csv' || !content || content.is_binary || !file) return null
    const delim = file.name.toLowerCase().endsWith('.tsv') ? '\t' : ','
    return parseDelimited(content.content, delim)
  }, [kind, content, file])

  if (!file) return null

  const effectiveKind: ViewerKind = content?.is_binary ? 'binary' : kind
  const previewUrl = previewFile(file.path)
  const downloadUrl = downloadFile(file.path)
  const canEdit = isEditableKind(effectiveKind, file.name)

  const handleCopy = async () => {
    if (!content || content.is_binary) return
    try {
      await navigator.clipboard.writeText(content.content)
      setCopied(true)
      setTimeout(() => setCopied(false), 1800)
    } catch {
      // clipboard unavailable
    }
  }

  const subtitleParts = [formatSize(file.size)]
  if (effectiveKind === 'image' && imgDims) subtitleParts.push(`${imgDims.w} × ${imgDims.h}px`)
  if (effectiveKind !== 'binary') subtitleParts.push(effectiveKind.toUpperCase())

  const headerActions = (
    <div className="flex items-center gap-1.5">
      {(effectiveKind === 'markdown' || effectiveKind === 'csv' || (effectiveKind === 'json' && formattedJson)) && (
        <div className="flex overflow-hidden rounded-lg border border-gray-700 bg-gray-800 text-xs">
          <button
            onClick={() => setViewMode('rendered')}
            className={`flex items-center gap-1 px-2.5 py-1 transition-colors ${
              viewMode === 'rendered' ? 'bg-blue-600 text-white' : 'text-gray-300 hover:text-white'
            }`}
          >
            {effectiveKind === 'csv' ? <Table2 size={12} /> : <Eye size={12} />}
            {effectiveKind === 'csv' ? 'Table' : effectiveKind === 'json' ? 'Formatted' : 'Preview'}
          </button>
          <button
            onClick={() => setViewMode('raw')}
            className={`flex items-center gap-1 px-2.5 py-1 transition-colors ${
              viewMode === 'raw' ? 'bg-blue-600 text-white' : 'text-gray-300 hover:text-white'
            }`}
          >
            <Code2 size={12} /> Raw
          </button>
        </div>
      )}

      {(effectiveKind === 'text' || viewMode === 'raw' || (effectiveKind === 'json' && viewMode === 'rendered')) && content && !content.is_binary && (
        <button
          onClick={() => setWrapLines((w) => !w)}
          className={`rounded-lg border px-2 py-1 text-xs transition-colors flex items-center gap-1 ${
            wrapLines
              ? 'border-blue-500 bg-blue-600/20 text-blue-300'
              : 'border-gray-700 bg-gray-800 text-gray-300 hover:text-white'
          }`}
          title="Toggle word wrap"
        >
          <WrapText size={13} /> Wrap
        </button>
      )}

      {effectiveKind === 'image' && (
        <div className="flex items-center gap-1 rounded-lg border border-gray-700 bg-gray-800 px-1.5 py-0.5 text-xs text-gray-300">
          <button
            onClick={() => setZoom((z) => Math.max(0.25, +(z - 0.25).toFixed(2)))}
            className="rounded p-1 hover:bg-gray-700 hover:text-white"
            title="Zoom out"
            aria-label="Zoom out"
          >
            <ZoomOut size={13} />
          </button>
          <button
            onClick={() => setZoom(1)}
            className="px-1 font-mono text-[11px] hover:text-white"
            title="Reset zoom"
          >
            {Math.round(zoom * 100)}%
          </button>
          <button
            onClick={() => setZoom((z) => Math.min(4, +(z + 0.25).toFixed(2)))}
            className="rounded p-1 hover:bg-gray-700 hover:text-white"
            title="Zoom in"
            aria-label="Zoom in"
          >
            <ZoomIn size={13} />
          </button>
          <button
            onClick={() => setRotation((r) => (r + 90) % 360)}
            className="rounded p-1 hover:bg-gray-700 hover:text-white"
            title="Rotate 90°"
            aria-label="Rotate 90 degrees"
          >
            <RotateCw size={13} />
          </button>
        </div>
      )}

      {effectiveKind === 'pdf' && (
        <a
          href={previewUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="flex items-center gap-1 rounded-lg border border-gray-700 bg-gray-800 px-2.5 py-1 text-xs text-gray-300 hover:bg-gray-700 hover:text-white"
        >
          <ExternalLink size={12} /> Open Tab
        </a>
      )}

      {content && !content.is_binary && (
        <button
          onClick={handleCopy}
          className="flex items-center gap-1 rounded-lg border border-gray-700 bg-gray-800 px-2.5 py-1 text-xs text-gray-300 hover:bg-gray-700 hover:text-white"
          title="Copy content"
        >
          {copied ? <Check size={12} className="text-emerald-400" /> : <Copy size={12} />}
          {copied ? 'Copied' : 'Copy'}
        </button>
      )}

      {canEdit && (
        <button
          onClick={() => onEdit(file, content ?? undefined)}
          className="flex items-center gap-1 rounded-lg bg-blue-600 px-2.5 py-1 text-xs text-white transition-colors hover:bg-blue-700"
        >
          <Edit2 size={12} /> Edit
        </button>
      )}

      <a
        href={downloadUrl}
        className="flex items-center gap-1 rounded-lg border border-gray-700 bg-gray-800 px-2.5 py-1 text-xs text-gray-300 hover:bg-gray-700 hover:text-white"
        title="Download file"
      >
        <Download size={12} /> Download
      </a>
    </div>
  )

  const renderCodeLines = (text: string) => {
    const lines = text.replace(/\r\n/g, '\n').split('\n')
    return (
      <div className="flex-1 overflow-auto bg-[#0a0a0a] p-4 font-mono text-xs leading-relaxed text-gray-200">
        <table className="w-full border-collapse">
          <tbody>
            {lines.map((ln, idx) => (
              <tr key={idx} className="hover:bg-gray-900/60">
                <td className="w-12 select-none pr-4 text-right align-top text-gray-600">
                  {idx + 1}
                </td>
                <td className={wrapLines ? 'whitespace-pre-wrap break-all' : 'whitespace-pre'}>
                  {ln || ' '}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )
  }

  return (
    <ResizableModal
      open={file !== null}
      onClose={onClose}
      title={file.path}
      subtitle={subtitleParts.join(' · ')}
      headerActions={headerActions}
    >
      {loading ? (
        <div className="flex flex-1 items-center justify-center gap-2 text-sm text-gray-400">
          <Loader2 size={18} className="animate-spin" /> Loading preview...
        </div>
      ) : error ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-center">
          <p className="text-sm text-red-400">{error}</p>
          <a
            href={downloadUrl}
            className="flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs text-white hover:bg-blue-700"
          >
            <Download size={14} /> Download instead
          </a>
        </div>
      ) : effectiveKind === 'markdown' && content ? (
        viewMode === 'rendered' ? (
          <div className="flex-1 overflow-auto bg-gray-950 p-6">
            <MarkdownRenderer content={content.content} />
          </div>
        ) : (
          renderCodeLines(content.content)
        )
      ) : effectiveKind === 'image' ? (
        <div
          className="flex flex-1 items-center justify-center overflow-auto p-6"
          style={{
            backgroundImage:
              'linear-gradient(45deg, #111827 25%, transparent 25%), linear-gradient(-45deg, #111827 25%, transparent 25%), linear-gradient(45deg, transparent 75%, #111827 75%), linear-gradient(-45deg, transparent 75%, #111827 75%)',
            backgroundSize: '20px 20px',
            backgroundPosition: '0 0, 0 10px, 10px -10px, -10px 0',
            backgroundColor: '#090d16',
          }}
        >
          <img
            src={previewUrl}
            alt={file.name}
            onLoad={(e) => {
              const el = e.currentTarget
              setImgDims({ w: el.naturalWidth, h: el.naturalHeight })
            }}
            style={{
              transform: `scale(${zoom}) rotate(${rotation}deg)`,
              transition: 'transform 150ms ease',
            }}
            className="max-h-full max-w-full object-contain shadow-2xl"
          />
        </div>
      ) : effectiveKind === 'video' ? (
        <div className="flex flex-1 items-center justify-center bg-black p-4">
          <video
            key={previewUrl}
            src={previewUrl}
            controls
            playsInline
            preload="metadata"
            className="max-h-full max-w-full rounded-lg"
          />
        </div>
      ) : effectiveKind === 'audio' ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-5 bg-gray-950 p-8">
          <div className="flex h-20 w-20 items-center justify-center rounded-2xl border border-gray-800 bg-gray-900 text-blue-400">
            <Music size={36} />
          </div>
          <div className="text-center">
            <div className="font-mono text-sm font-medium text-white">{file.name}</div>
            <div className="mt-1 text-xs text-gray-400">{formatSize(file.size)}</div>
          </div>
          <audio key={previewUrl} src={previewUrl} controls preload="metadata" className="w-full max-w-md" />
        </div>
      ) : effectiveKind === 'pdf' ? (
        <iframe
          src={previewUrl}
          title={file.name}
          className="h-full w-full flex-1 border-0 bg-gray-950"
        />
      ) : effectiveKind === 'csv' && content && csvRows && viewMode === 'rendered' ? (
        <div className="flex-1 overflow-auto bg-gray-950 p-4">
          <table className="w-full border-collapse text-left text-xs">
            {csvRows.length > 0 && (
              <thead>
                <tr className="sticky top-0 border-b border-gray-700 bg-gray-900">
                  {csvRows[0].map((cell, ci) => (
                    <th key={ci} className="whitespace-nowrap px-3 py-2 font-semibold text-white">
                      {cell}
                    </th>
                  ))}
                </tr>
              </thead>
            )}
            <tbody>
              {csvRows.slice(1).map((row, ri) => (
                <tr key={ri} className="border-b border-gray-800/60 hover:bg-gray-900/50">
                  {csvRows[0].map((_, ci) => (
                    <td key={ci} className="whitespace-nowrap px-3 py-1.5 text-gray-300">
                      {row[ci] ?? ''}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : effectiveKind === 'json' && content ? (
        renderCodeLines(viewMode === 'rendered' && formattedJson ? formattedJson : content.content)
      ) : effectiveKind === 'text' && content ? (
        renderCodeLines(content.content)
      ) : (
        <div className="flex flex-1 flex-col items-center justify-center gap-4 bg-gray-950 p-8 text-center">
          <div className="flex h-16 w-16 items-center justify-center rounded-2xl border border-gray-800 bg-gray-900 text-gray-400">
            <FileIcon size={32} />
          </div>
          <div>
            <div className="font-mono text-sm font-medium text-white">{file.name}</div>
            <div className="mt-1 text-xs text-gray-400">
              Binary file · {formatSize(file.size)} · {file.octal} · {file.owner}:{file.group}
            </div>
            <p className="mt-2 text-xs text-gray-500">
              Inline preview is not available for this file type.
            </p>
          </div>
          <a
            href={downloadUrl}
            className="flex items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-xs font-medium text-white hover:bg-blue-700"
          >
            <Download size={14} /> Download File
          </a>
        </div>
      )}
    </ResizableModal>
  )
}

export default FileViewerModal
