import { useCallback, useEffect, useRef, useState } from 'react'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import '@xterm/xterm/css/xterm.css'
import { RefreshCw } from 'lucide-react'
import { api } from '../lib/api'

export default function TerminalPage() {
  const containerRef = useRef<HTMLDivElement>(null)
  const termRef = useRef<Terminal | null>(null)
  const fitRef = useRef<FitAddon | null>(null)
  const wsRef = useRef<WebSocket | null>(null)
  const [status, setStatus] = useState<'connecting' | 'connected' | 'disconnected'>('connecting')
  const reconnectTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    document.title = 'SystemHelm - Terminal'
  }, [])

  const connect = useCallback(async function connectInner(retried = false) {
    if (!containerRef.current || !termRef.current) return

    const term = termRef.current
    const fitAddon = fitRef.current!

    let ticket: string
    try {
      const response = await api.get<{ ticket: string }>('/terminal/ticket')
      ticket = response.data.ticket
    } catch {
      setStatus('disconnected')
      term.writeln('\r\n\x1b[31mFailed to start terminal session. Please try reconnecting.\x1b[0m')
      return
    }

    const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const host = window.location.host
    const wsUrl = `${wsProtocol}//${host}/ws/terminal?ticket=${encodeURIComponent(ticket)}`

    setStatus('connecting')

    const ws = new WebSocket(wsUrl)
    wsRef.current = ws
    ws.binaryType = 'arraybuffer'

    ws.onopen = () => {
      setStatus('connected')
      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current)
        reconnectTimeoutRef.current = null
      }
      fitAddon.fit()
      term.focus()
    }

    ws.onmessage = (event) => {
      const data = event.data
      if (data instanceof ArrayBuffer) {
        term.write(new Uint8Array(data))
      } else {
        const parsed = JSON.parse(data)
        if (parsed.type === 'ping') {
          ws.send(JSON.stringify({ type: 'pong' }))
          return
        }
        term.write(data)
      }
    }

    ws.onclose = (event) => {
      if (event.code === 4403 && !retried) {
        term.writeln('\r\n\x1b[33mSession ticket rejected — retrying…\x1b[0m')
        void connectInner(true)
        return
      }
      setStatus('disconnected')
      if (event.code === 4001) {
        term.writeln('\r\n\x1b[31mAuthentication failed. Please log in again.\x1b[0m')
      } else if (event.code === 4002) {
        term.writeln('\r\n\x1b[33mAnother terminal session is already active.\x1b[0m')
      } else if (event.code === 4003) {
        term.writeln('\r\n\x1b[31mUser not found on this system.\x1b[0m')
      } else {
        term.writeln('\r\n\x1b[33mTerminal session disconnected.\x1b[0m')
      }
    }

    ws.onerror = () => {
      setStatus('disconnected')
      term.writeln('\r\n\x1b[31mConnection error.\x1b[0m')
    }
  }, [])

  const disconnect = useCallback(() => {
    if (wsRef.current) {
      wsRef.current.close()
      wsRef.current = null
    }
  }, [])

  useEffect(() => {
    if (!containerRef.current) return

    const term = new Terminal({
      cursorBlink: true,
      fontSize: 14,
      fontFamily: '"JetBrains Mono", "Fira Code", "Cascadia Code", Menlo, monospace',
      theme: {
        background: '#0a0a0a',
        foreground: '#e5e5e5',
        cursor: '#e5e5e5',
        selectionBackground: '#3b82f640',
        black: '#0a0a0a',
        brightBlack: '#555555',
        red: '#ef4444',
        brightRed: '#f87171',
        green: '#22c55e',
        brightGreen: '#4ade80',
        yellow: '#eab308',
        brightYellow: '#facc15',
        blue: '#3b82f6',
        brightBlue: '#60a5fa',
        magenta: '#a855f7',
        brightMagenta: '#c084fc',
        cyan: '#06b6d4',
        brightCyan: '#22d3ee',
        white: '#e5e5e5',
        brightWhite: '#ffffff',
      },
      allowProposedApi: true,
    })

    const fitAddon = new FitAddon()
    term.loadAddon(fitAddon)
    term.open(containerRef.current)
    fitAddon.fit()

    termRef.current = term
    fitRef.current = fitAddon

    term.writeln('\r\n\x1b[33mInitializing terminal...\x1b[0m')

    void connect()

    const onData = (data: string) => {
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(data)
      }
    }
    const onDataDispose = term.onData(onData)

    const onResize = () => {
      if (!containerRef.current?.offsetWidth) return
      fitAddon.fit()
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: 'resize', cols: term.cols, rows: term.rows }))
      }
    }
    const resizeObserver = new ResizeObserver(onResize)
    resizeObserver.observe(containerRef.current)
    window.addEventListener('resize', onResize)

    return () => {
      resizeObserver.disconnect()
      window.removeEventListener('resize', onResize)
      onDataDispose.dispose()
      disconnect()
      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current)
      }
      term.dispose()
    }
  }, [connect, disconnect])

  return (
    <div className="flex flex-col h-[calc(100vh-4rem)] bg-[#0a0a0a]">
      <div className="flex items-center justify-between px-4 py-2 bg-gray-900 border-b border-gray-800">
        <div className="flex items-center gap-2">
          <div className={`w-2 h-2 rounded-full ${
            status === 'connected' ? 'bg-emerald-400' : status === 'connecting' ? 'bg-amber-400 animate-pulse' : 'bg-red-400'
          }`} />
          <span className="text-xs text-gray-400 font-mono">
            {status === 'connected' ? 'Connected' : status === 'connecting' ? 'Connecting...' : 'Disconnected'}
          </span>
        </div>
        {status === 'disconnected' && (
          <button onClick={() => void connect()}
            className="flex items-center gap-1.5 px-3 py-1 text-xs bg-blue-600 hover:bg-blue-700 text-white rounded transition-colors">
            <RefreshCw size={12} />
            Reconnect
          </button>
        )}
      </div>
      <div ref={containerRef} className="flex-1" />
    </div>
  )
}