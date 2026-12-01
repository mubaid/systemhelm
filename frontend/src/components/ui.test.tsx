import { describe, expect, it } from 'vitest'
import { getErrorDetail } from './ui'

// axios.isAxiosError narrows on the `isAxiosError: true` marker, so plain
// object shapes are enough to exercise the axios branch — no need to
// construct real AxiosError instances.
const axiosErrorWithDetail = (detail: unknown) => ({
  isAxiosError: true,
  message: 'Request failed with status code 403',
  response: { data: { detail } },
})

describe('getErrorDetail', () => {
  it('prefers the backend detail field on axios errors', () => {
    expect(getErrorDetail(axiosErrorWithDetail('Key already exists'), 'fallback')).toBe(
      'Key already exists',
    )
  })

  it('falls back to the axios message when detail is missing', () => {
    expect(getErrorDetail(axiosErrorWithDetail(undefined), 'fallback')).toBe(
      'Request failed with status code 403',
    )
  })

  it('returns Error messages and raw strings as-is', () => {
    expect(getErrorDetail(new Error('plain failure'), 'fallback')).toBe('plain failure')
    expect(getErrorDetail('string failure', 'fallback')).toBe('string failure')
  })

  it('returns the fallback for unknown shapes', () => {
    expect(getErrorDetail(undefined, 'fallback')).toBe('fallback')
    expect(getErrorDetail(null, 'fallback')).toBe('fallback')
    expect(getErrorDetail({ weird: true }, 'fallback')).toBe('fallback')
    expect(getErrorDetail(42, 'fallback')).toBe('fallback')
  })
})
