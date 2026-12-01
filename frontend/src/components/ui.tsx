// Shared UI kit (Gate 6c, PLAN.md A2): PageHeader, Alert, Spinner,
// ConfirmModal (+ promise-based confirmDialog()), EmptyState, getErrorDetail.
//
// Incremental migration note: only SSHKeysPage, SecurityPage and
// FirewallPage use this kit so far. The remaining pages keep their local
// markup untouched and can adopt these components one page at a time —
// no page is required to migrate in the same change as a bugfix.
//
// This file intentionally mixes components with two small helpers
// (getErrorDetail, confirmDialog) so pages have a single import point.
// react-refresh/only-export-components is disabled for that reason.
/* eslint-disable react-refresh/only-export-components */

import type { ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import axios from 'axios'
import {
  AlertCircle,
  CheckCircle2,
  Info,
  Loader2,
  X,
} from 'lucide-react'

// ---------------------------------------------------------------------------
// getErrorDetail: unknown-safe extraction of a human-readable API error.
// Prefers the backend `detail` field, then the axios message, then Error
// message / raw string, then the caller-supplied fallback.
// ---------------------------------------------------------------------------
export function getErrorDetail(err: unknown, fallback = 'Request failed'): string {
  if (axios.isAxiosError(err)) {
    const data: unknown = err.response?.data
    if (typeof data === 'object' && data !== null && 'detail' in data) {
      const detail = (data as { detail?: unknown }).detail
      if (typeof detail === 'string' && detail) return detail
    }
    if (typeof err.message === 'string' && err.message) return err.message
    return fallback
  }
  if (err instanceof Error && err.message) return err.message
  if (typeof err === 'string' && err) return err
  return fallback
}

// ---------------------------------------------------------------------------
// PageHeader: standard page title row (icon + title + subtitle + actions).
// ---------------------------------------------------------------------------
export interface PageHeaderProps {
  icon: ReactNode
  title: string
  subtitle?: string
  actions?: ReactNode
}

export function PageHeader({ icon, title, subtitle, actions }: PageHeaderProps) {
  return (
    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
      <div>
        <h1 className="text-2xl font-bold text-white flex items-center gap-2">
          {icon}
          {title}
        </h1>
        {subtitle && <p className="text-gray-400 mt-1">{subtitle}</p>}
      </div>
      {actions && <div className="flex items-center gap-3">{actions}</div>}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Alert: dismissible error / success / info banner.
// ---------------------------------------------------------------------------
export type AlertVariant = 'error' | 'success' | 'info'

const ALERT_STYLES: Record<AlertVariant, { box: string; text: string; icon: typeof Info }> = {
  error: {
    box: 'bg-red-500/10 border-red-500/20',
    text: 'text-red-400',
    icon: AlertCircle,
  },
  success: {
    box: 'bg-emerald-500/10 border-emerald-500/20',
    text: 'text-emerald-400',
    icon: CheckCircle2,
  },
  info: {
    box: 'bg-blue-500/10 border-blue-500/20',
    text: 'text-blue-400',
    icon: Info,
  },
}

export interface AlertProps {
  variant: AlertVariant
  message: string
  onDismiss?: () => void
}

export function Alert({ variant, message, onDismiss }: AlertProps) {
  const style = ALERT_STYLES[variant]
  const Icon = style.icon
  return (
    <div className={`p-4 border rounded-lg flex items-start gap-3 ${style.box} ${style.text}`}>
      <Icon size={20} className="shrink-0 mt-0.5" />
      <p className="flex-1">{message}</p>
      {onDismiss && (
        <button
          onClick={onDismiss}
          className="shrink-0 opacity-70 hover:opacity-100 transition-opacity"
          aria-label="Dismiss"
        >
          <X size={16} />
        </button>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Spinner: centered loading indicator with optional label.
// ---------------------------------------------------------------------------
export function Spinner({ label }: { label?: string }) {
  return (
    <div className="p-12 text-center text-gray-500 flex flex-col items-center">
      <Loader2 size={32} className="animate-spin mb-4" />
      {label && <p>{label}</p>}
    </div>
  )
}

// ---------------------------------------------------------------------------
// ConfirmModal: controlled confirm dialog. Prefer confirmDialog() below for
// promise-based usage; use this component directly when the open state
// already lives in the page (e.g. forms that need loading spinners).
// ---------------------------------------------------------------------------
export interface ConfirmModalProps {
  open: boolean
  title: string
  message: string
  confirmLabel?: string
  cancelLabel?: string
  danger?: boolean
  loading?: boolean
  onConfirm: () => void
  onCancel: () => void
}

export function ConfirmModal({
  open,
  title,
  message,
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  danger = false,
  loading = false,
  onConfirm,
  onCancel,
}: ConfirmModalProps) {
  if (!open) return null
  return (
    <div
      className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4"
      onClick={onCancel}
    >
      <div
        className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-md w-full"
        onClick={(e) => e.stopPropagation()}
        role="alertdialog"
        aria-modal="true"
        aria-label={title}
      >
        <h3 className="text-lg font-semibold text-white mb-2">{title}</h3>
        <p className="text-gray-400 text-sm mb-4">{message}</p>
        <div className="flex gap-3 justify-end">
          <button
            onClick={onCancel}
            className="px-4 py-2 text-sm text-gray-300 hover:text-white transition-colors"
          >
            {cancelLabel}
          </button>
          <button
            onClick={onConfirm}
            disabled={loading}
            className={`px-4 py-2 text-sm text-white rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50 ${
              danger ? 'bg-red-600 hover:bg-red-700' : 'bg-blue-600 hover:bg-blue-700'
            }`}
          >
            {loading && <Loader2 size={14} className="animate-spin" />}
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  )
}

// Promise-based confirm: mounts a one-off ConfirmModal and resolves true on
// confirm, false on cancel/dismiss. Replaces window.confirm so tests and
// styling stay under app control.
export interface ConfirmDialogOptions {
  title?: string
  confirmLabel?: string
  danger?: boolean
}

export function confirmDialog(message: string, opts: ConfirmDialogOptions = {}): Promise<boolean> {
  const { title = 'Please confirm', confirmLabel = 'Confirm', danger = true } = opts
  return new Promise((resolve) => {
    const container = document.createElement('div')
    document.body.appendChild(container)
    const root = createRoot(container)
    const done = (value: boolean) => {
      root.unmount()
      container.remove()
      resolve(value)
    }
    root.render(
      <ConfirmModal
        open
        title={title}
        message={message}
        confirmLabel={confirmLabel}
        danger={danger}
        onConfirm={() => done(true)}
        onCancel={() => done(false)}
      />,
    )
  })
}

// ---------------------------------------------------------------------------
// EmptyState: centered "nothing here" panel for empty lists.
// ---------------------------------------------------------------------------
export interface EmptyStateProps {
  icon: ReactNode
  title: string
  subtitle?: string
  action?: ReactNode
}

export function EmptyState({ icon, title, subtitle, action }: EmptyStateProps) {
  return (
    <div className="p-12 text-center text-gray-500">
      <div className="mx-auto mb-4 opacity-20 flex justify-center">{icon}</div>
      <p>{title}</p>
      {subtitle && <p className="text-sm mt-2">{subtitle}</p>}
      {action && <div className="mt-4 flex justify-center">{action}</div>}
    </div>
  )
}
