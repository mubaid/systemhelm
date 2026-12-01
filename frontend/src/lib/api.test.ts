import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  api, getMe, shouldAttemptRefresh, streamAptUpgrade,
  streamAptUpgradeSelected, streamDockerLogs, streamLogs, streamSystemStats,
  streamWithAuth, __resetTokenExpiryForTests,
} from './api'

// Regression tests for the "logged out every morning" bug.
//
// AuthContext bootstraps the session with GET /auth/me on every page load.
// That request MUST attempt a token refresh (proactively, and once on 401):
// after a browser restart the in-memory access-token expiry is gone and the
// short-lived access cookie may be expired while the long-lived refresh cookie
// is still valid. Only /auth/login (no session yet) and /auth/refresh
// (would recurse) may bypass the refresh logic.
describe('shouldAttemptRefresh', () => {
  it('attempts refresh for the session bootstrap request GET /auth/me', () => {
    expect(shouldAttemptRefresh('/auth/me')).toBe(true)
  })

  it('attempts refresh for regular API requests', () => {
    expect(shouldAttemptRefresh('/system/stats')).toBe(true)
    expect(shouldAttemptRefresh('/services')).toBe(true)
    expect(shouldAttemptRefresh('/auth/logout')).toBe(true)
  })

  it('never attempts refresh for login (no session exists yet)', () => {
    expect(shouldAttemptRefresh('/auth/login')).toBe(false)
  })

  it('never attempts refresh for the refresh endpoint itself (would recurse)', () => {
    expect(shouldAttemptRefresh('/auth/refresh')).toBe(false)
  })

  it('handles empty or undefined urls safely by attempting refresh', () => {
    expect(shouldAttemptRefresh(undefined)).toBe(true)
    expect(shouldAttemptRefresh('')).toBe(true)
  })
})

// Regression tests for the /login redirect loop.
//
// AuthContext calls GET /auth/me on every mount — including on /login itself.
// That bootstrap request must NOT attempt a refresh while on the login page:
// the refresh would 401 (no session) and the interceptor's redirect to
// /login would reload the page into the same bootstrap forever.
describe('login page bootstrap', () => {
  const realAdapter = api.defaults.adapter
  const okRefresh = () =>
    new Response(JSON.stringify({ expires_in: 1800 }), { status: 200 })

  beforeEach(() => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => okRefresh()),
    )
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    api.defaults.adapter = realAdapter
    window.history.pushState({}, '', '/')
  })

  it('does not attempt a token refresh for the session check on /login', async () => {
    window.history.pushState({}, '', '/login')
    api.defaults.adapter = async (config) =>
      Promise.reject({ response: { status: 401 }, config })

    await expect(getMe()).rejects.toBeDefined()
    // No refresh attempt means no failed-refresh redirect driver: no reload loop.
    expect(vi.mocked(fetch)).not.toHaveBeenCalled()
  })

  it('still recovers an expired access token via refresh outside /login', async () => {
    window.history.pushState({}, '', '/dashboard')
    let calls = 0
    api.defaults.adapter = async (config) => {
      calls += 1
      if (calls === 1) {
        return Promise.reject({ response: { status: 401 }, config })
      }
      return Promise.resolve({
        data: { username: 'morninguser' },
        status: 200,
        statusText: 'OK',
        headers: {},
        config,
      })
    }

    const me = await getMe()
    expect(me.username).toBe('morninguser')
    expect(vi.mocked(fetch)).toHaveBeenCalled()
  })
})

// Gate 6a B19: every SSE/data stream must rotate the access token BEFORE
// connecting (EventSource cannot run axios interceptors, so the refresh
// would otherwise never happen and the stream would 401 immediately).
//
// 401 path, documented: a mid-stream 401 cannot refresh-then-retry —
// EventSource auto-retries the raw URL with no hook. Recovery comes from the
// next ensureFreshToken() rotation (any axios activity), after which the
// stream's own retry succeeds. These tests pin the pre-connect refresh.
describe('streamWithAuth', () => {
  const okRefresh = () =>
    new Response(JSON.stringify({ expires_in: 1800 }), { status: 200 })

  let eventSources: Array<{ url: string; closed: boolean; close(): void }>

  beforeEach(() => {
    eventSources = []
    // Force the page-load path (unknown expiry → exactly one rotation).
    __resetTokenExpiryForTests()
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => okRefresh()),
    )
    // EventSource is constructed with `new`, so the stub must be a class.
    vi.stubGlobal(
      'EventSource',
      class {
        url: string
        closed = false
        constructor(url: string) {
          this.url = url
          eventSources.push(this)
        }
        close() {
          this.closed = true
        }
      },
    )
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('refreshes before connecting the raw stream', async () => {
    await streamWithAuth('/api/logs/stream?lines=50')
    expect(vi.mocked(fetch)).toHaveBeenCalledWith(
      '/api/auth/refresh',
      expect.objectContaining({ method: 'POST' }),
    )
    expect(eventSources).toHaveLength(1)
    expect(eventSources[0].url).toBe('/api/logs/stream?lines=50')
  })

  it('routes the apt upgrade streams through the refresh', async () => {
    await streamAptUpgrade()
    await streamAptUpgradeSelected(['curl', 'vim'])
    expect(eventSources).toHaveLength(2)
    expect(eventSources[0].url).toBe('/api/apt/upgrade/stream')
    expect(eventSources[1].url).toBe('/api/apt/upgrade/selected/stream?packages=curl%2Cvim')
    // One rotation per page load, then cached: 2 connects, 1 refresh.
    expect(vi.mocked(fetch)).toHaveBeenCalledTimes(1)
  })

  it('routes logs, docker and system streams through the refresh', async () => {
    await streamLogs(new URLSearchParams({ lines: '100' }))
    await streamDockerLogs('my-container', new URLSearchParams({ lines: '200' }))
    await streamSystemStats()
    expect(eventSources.map((es) => es.url)).toEqual([
      '/api/logs/stream?lines=100',
      '/api/docker/containers/my-container/logs/stream?lines=200',
      '/api/system/stream',
    ])
    expect(vi.mocked(fetch)).toHaveBeenCalled()
  })
})
