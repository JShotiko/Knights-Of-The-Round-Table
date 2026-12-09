import { describe, it, expect } from 'vitest'
import { formatUsd, formatDateTime, formatShortDateTime } from './format'

describe('formatUsd', () => {
  it('shows free runs as $0 and keeps sub-cent precision otherwise', () => {
    expect(formatUsd(0)).toBe('$0')
    expect(formatUsd(null)).toBe('$0')
    expect(formatUsd(0.00342)).toBe('$0.0034')
    expect(formatUsd(1.5)).toBe('$1.5000')
  })
})


describe('formatDateTime', () => {
  it('shows a UTC timestamp in the local zone', () => {
    const iso = '2026-05-25T10:47:48.072519+00:00'
    const local = new Date(iso)
    const out = formatDateTime(iso)
    expect(out).toContain(String(local.getDate()))
    expect(out).toContain(String(local.getMinutes()).padStart(2, '0'))
  })
  it('short form drops the year', () => {
    expect(formatShortDateTime('2026-05-25T10:47:48+00:00')).not.toContain('2026')
  })
})
