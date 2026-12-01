// ResizableModal: a draggable + resizable dialog, used by the file editor.
//
// Why a component and not markup in the page: a fixed `max-w-*` + `max-h-[85vh]`
// box is the right default for confirm dialogs, but the editor is the one modal
// you actually want to grow — on a 27" monitor the fixed box wastes most of the
// viewport and the textarea stays cramped. This keeps a sane default (centred,
// most of the viewport) and hands the user the box.
//
// Behaviour:
//   - drag the header to move, drag any edge or the corner to resize
//   - the box is clamped to the viewport while dragging, on window resize and
//     after a maximize toggle, so it can never end up off-screen
//   - Maximize/restore button, Escape to close, arrow keys on the corner handle
//     (Shift = bigger steps) for keyboard-only resizing
//   - pointer events, so mouse and touch share one code path
import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Maximize2, Minimize2, X } from 'lucide-react'

export type ResizeHandle = 'n' | 's' | 'e' | 'w' | 'ne' | 'nw' | 'se' | 'sw'

export interface ResizableModalProps {
  open: boolean
  onClose: () => void
  title: ReactNode
  subtitle?: ReactNode
  headerActions?: ReactNode
  footer?: ReactNode
  children: ReactNode
  /**
   * Default size in px. Omit both to get most of the viewport (clamped to
   * minWidth/minHeight and to the window), which is what you want on a big
   * monitor; pass them to pin an exact size.
   */
  initialWidth?: number
  initialHeight?: number
  minWidth?: number
  minHeight?: number
  closeLabel?: string
}

interface Box {
  x: number
  y: number
  w: number
  h: number
}

type DragState = { handle: ResizeHandle | 'move'; startX: number; startY: number; orig: Box }

const EDGE_MARGIN = 8

const HANDLE_CLASS: Record<ResizeHandle, string> = {
  n: 'left-3 right-3 -top-1 h-2 cursor-ns-resize',
  s: 'left-3 right-3 -bottom-1 h-2 cursor-ns-resize',
  e: 'top-3 bottom-3 -right-1 w-2 cursor-ew-resize',
  w: 'top-3 bottom-3 -left-1 w-2 cursor-ew-resize',
  ne: '-top-1 -right-1 h-4 w-4 cursor-nesw-resize',
  nw: '-top-1 -left-1 h-4 w-4 cursor-nwse-resize',
  se: '-bottom-1 -right-1 h-4 w-4 cursor-nwse-resize',
  sw: '-bottom-1 -left-1 h-4 w-4 cursor-nesw-resize',
}

function clamp(value: number, min: number, max: number): number {
  if (max < min) return min
  return Math.min(Math.max(value, min), max)
}

function viewport(): { vw: number; vh: number } {
  return { vw: window.innerWidth, vh: window.innerHeight }
}

/** Viewport-relative default, overridable per call site. */
const DEFAULT_WIDTH_RATIO = 0.9
const DEFAULT_HEIGHT_RATIO = 0.85
const DEFAULT_MAX_WIDTH = 1600
const DEFAULT_MAX_HEIGHT = 1000

export function ResizableModal({
  open,
  onClose,
  title,
  subtitle,
  headerActions,
  footer,
  children,
  initialWidth,
  initialHeight,
  minWidth = 480,
  minHeight = 320,
  closeLabel = 'Close',
}: ResizableModalProps) {
  const [box, setBox] = useState<Box>({ x: 0, y: 0, w: 0, h: 0 })
  const [maximized, setMaximized] = useState(false)
  const [dragging, setDragging] = useState(false)
  // Geometry to return to when the maximize toggle is switched off.
  const [restoreBox, setRestoreBox] = useState<Box | null>(null)
  // Live drag state, in a ref: pointermove must not re-render to read it.
  const drag = useRef<DragState | null>(null)

  const maxSize = useCallback(() => {
    const { vw, vh } = viewport()
    return {
      maxW: Math.max(minWidth, vw - EDGE_MARGIN * 2),
      maxH: Math.max(minHeight, vh - EDGE_MARGIN * 2),
    }
  }, [minWidth, minHeight])

  const fit = useCallback((next: Box): Box => {
    const { vw, vh } = viewport()
    const { maxW, maxH } = maxSize()
    const w = clamp(next.w, Math.min(minWidth, maxW), maxW)
    const h = clamp(next.h, Math.min(minHeight, maxH), maxH)
    return {
      w,
      h,
      x: clamp(next.x, 0, Math.max(0, vw - w)),
      y: clamp(next.y, 0, Math.max(0, vh - h)),
    }
  }, [maxSize, minWidth, minHeight])

  const defaultBox = useCallback((): Box => {
    const { vw, vh } = viewport()
    const { maxW, maxH } = maxSize()
    const w = clamp(
      initialWidth ?? Math.min(DEFAULT_MAX_WIDTH, Math.round(vw * DEFAULT_WIDTH_RATIO)),
      minWidth, maxW
    )
    const h = clamp(
      initialHeight ?? Math.min(DEFAULT_MAX_HEIGHT, Math.round(vh * DEFAULT_HEIGHT_RATIO)),
      minHeight, maxH
    )
    return { w, h, x: Math.round((vw - w) / 2), y: Math.round((vh - h) / 2) }
  }, [maxSize, initialWidth, initialHeight, minWidth, minHeight])

  // Reset geometry when the dialog opens, during render rather than in an
  // effect (React's "adjust state when a prop changes" pattern): an effect
  // would first paint a stale, off-centre box.
  const [lastOpen, setLastOpen] = useState(open)
  const [sized, setSized] = useState(false)
  if (open && !sized) {
    // Mounted already open (no open transition to catch): size it now.
    setSized(true)
    setBox(defaultBox())
  }
  if (open !== lastOpen) {
    setLastOpen(open)
    if (open) {
      setBox(defaultBox())
      setSized(true)
      setMaximized(false)
      setDragging(false)
      setRestoreBox(null)
    }
  }

  // Keep the box inside the viewport when the window itself changes.
  useEffect(() => {
    if (!open) return
    const onResize = () => setBox((b) => fit(b))
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [open, fit])

  // Escape closes; the page behind must not scroll under the overlay.
  useEffect(() => {
    if (!open) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        onClose()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', onKeyDown)
      document.body.style.overflow = previousOverflow
    }
  }, [open, onClose])

  // One window-level listener pair for the whole drag, whatever element the
  // pointerdown landed on (header or handle).
  useEffect(() => {
    if (!open) return
    const onPointerMove = (e: PointerEvent) => {
      const d = drag.current
      if (!d) return
      const dx = e.clientX - d.startX
      const dy = e.clientY - d.startY
      const o = d.orig
      if (d.handle === 'move') {
        setBox(fit({ x: o.x + dx, y: o.y + dy, w: o.w, h: o.h }))
        return
      }
      const growsX = d.handle.includes('e')
      const shrinksX = d.handle.includes('w')
      const growsY = d.handle.includes('s')
      const shrinksY = d.handle.includes('n')
      setBox(fit({
        x: shrinksX ? o.x + dx : o.x,
        y: shrinksY ? o.y + dy : o.y,
        w: shrinksX ? o.w - dx : growsX ? o.w + dx : o.w,
        h: shrinksY ? o.h - dy : growsY ? o.h + dy : o.h,
      }))
    }
    const endDrag = () => {
      if (!drag.current) return
      drag.current = null
      setDragging(false)
    }
    window.addEventListener('pointermove', onPointerMove)
    window.addEventListener('pointerup', endDrag)
    window.addEventListener('pointercancel', endDrag)
    return () => {
      window.removeEventListener('pointermove', onPointerMove)
      window.removeEventListener('pointerup', endDrag)
      window.removeEventListener('pointercancel', endDrag)
    }
  }, [open, fit])

  const startDrag = (e: React.PointerEvent, handle: ResizeHandle | 'move', current: Box) => {
    // Header buttons (save, maximize, close) must keep working.
    if (handle === 'move' && (e.target as HTMLElement).closest('button, a, input, select, textarea')) return
    e.preventDefault()
    drag.current = { handle, startX: e.clientX, startY: e.clientY, orig: current }
    setDragging(true)
    if (maximized) {
      setMaximized(false)
      setRestoreBox(null)
    }
  }

  const toggleMaximize = () => {
    if (maximized) {
      setBox(restoreBox ? fit(restoreBox) : defaultBox())
      setRestoreBox(null)
      setMaximized(false)
      return
    }
    const { maxW, maxH } = maxSize()
    setRestoreBox(box)
    setBox({ x: EDGE_MARGIN, y: EDGE_MARGIN, w: maxW, h: maxH })
    setMaximized(true)
  }

  // Keyboard resizing from the corner handle: arrows grow/shrink, Shift = 64px
  // steps, Escape closes. Keeps the dialog operable without a pointer.
  const nudge = (e: React.KeyboardEvent) => {
    const step = e.shiftKey ? 64 : 24
    let dw = 0
    let dh = 0
    switch (e.key) {
      case 'ArrowRight': dw = step; break
      case 'ArrowLeft': dw = -step; break
      case 'ArrowDown': dh = step; break
      case 'ArrowUp': dh = -step; break
      case 'Escape': onClose(); return
      default: return
    }
    e.preventDefault()
    setBox((b) => fit({ x: b.x, y: b.y, w: b.w + dw, h: b.h + dh }))
  }

  if (!open) return null

  return (
    <div className="fixed inset-0 z-50 bg-black/60" onClick={onClose}>
      <div
        onClick={(e) => e.stopPropagation()}
        onPointerDown={(e) => startDrag(e, 'move', box)}
        role="dialog"
        aria-modal="true"
        aria-label={typeof title === 'string' ? title : closeLabel}
        className={`absolute flex flex-col overflow-hidden rounded-xl border border-gray-700 bg-gray-900 shadow-2xl ${dragging ? 'select-none' : ''}`}
        style={{ left: box.x, top: box.y, width: box.w, height: box.h }}
      >
        <div className="flex cursor-move items-start justify-between gap-3 border-b border-gray-700 px-4 py-3">
          <div className="min-w-0">
            <div
              className="truncate font-mono text-sm font-semibold text-white"
              title={typeof title === 'string' ? title : undefined}
            >
              {title}
            </div>
            {subtitle && <div className="mt-0.5 text-xs text-amber-400">{subtitle}</div>}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {headerActions}
            <button
              onClick={toggleMaximize}
              className="rounded-lg p-1.5 text-gray-400 transition-colors hover:bg-gray-800 hover:text-white"
              title={maximized ? 'Restore size' : 'Maximize'}
              aria-label={maximized ? 'Restore size' : 'Maximize'}
            >
              {maximized ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
            </button>
            <button
              onClick={onClose}
              className="rounded-lg p-1.5 text-gray-400 transition-colors hover:bg-gray-800 hover:text-white"
              title={closeLabel}
              aria-label={closeLabel}
            >
              <X size={16} />
            </button>
          </div>
        </div>

        <div className="flex min-h-0 flex-1 flex-col">{children}</div>

        {footer && <div className="border-t border-gray-700 px-4 py-3">{footer}</div>}

        {/* Resize handles: 4 edges + the bottom-right corner. The corner is a
            separate element because it doubles as the keyboard control, and
            two stacked elements there would fight over the pointer events.
            `touch-action: none` keeps a touch drag from scrolling the page. */}
        {(Object.keys(HANDLE_CLASS) as ResizeHandle[])
          .filter((handle) => handle !== 'se')
          .map((handle) => (
            <div
              key={handle}
              onPointerDown={(e) => { e.stopPropagation(); startDrag(e, handle, box) }}
              className={`absolute z-10 ${HANDLE_CLASS[handle]}`}
              style={{ touchAction: 'none' }}
            />
          ))}
        <div
          onPointerDown={(e) => { e.stopPropagation(); startDrag(e, 'se', box) }}
          onKeyDown={nudge}
          role="separator"
          aria-label="Resize dialog: arrow keys change the size, Shift for larger steps"
          tabIndex={0}
          className="absolute -bottom-1 -right-1 z-20 h-4 w-4 cursor-nwse-resize"
          style={{ touchAction: 'none' }}
        />
      </div>
    </div>
  )
}

export default ResizableModal
