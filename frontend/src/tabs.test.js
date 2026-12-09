import { describe, it, expect } from 'vitest'
import { nextTabId } from './tabs'

describe('nextTabId', () => {
  const ids = ['m1', 'm2', 'm3']
  it('moves right and left, wrapping at the ends', () => {
    expect(nextTabId('ArrowRight', ids, 'm1')).toBe('m2')
    expect(nextTabId('ArrowRight', ids, 'm3')).toBe('m1')
    expect(nextTabId('ArrowLeft', ids, 'm1')).toBe('m3')
  })
  it('jumps with Home and End', () => {
    expect(nextTabId('Home', ids, 'm2')).toBe('m1')
    expect(nextTabId('End', ids, 'm1')).toBe('m3')
  })
  it('ignores other keys and empty lists', () => {
    expect(nextTabId('Enter', ids, 'm1')).toBeNull()
    expect(nextTabId('ArrowRight', [], null)).toBeNull()
  })
})
