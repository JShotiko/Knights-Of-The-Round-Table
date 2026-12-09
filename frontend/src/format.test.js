import { describe, it, expect } from 'vitest'
import { formatUsd } from './format'

describe('formatUsd', () => {
  it('shows free runs as $0 and keeps sub-cent precision otherwise', () => {
    expect(formatUsd(0)).toBe('$0')
    expect(formatUsd(null)).toBe('$0')
    expect(formatUsd(0.00342)).toBe('$0.0034')
    expect(formatUsd(1.5)).toBe('$1.5000')
  })
})
