import { describe, it, expect } from 'vitest'
import { priceSourceLabel } from './priceLabel'
import { formatShortDate } from '../../format'

describe('priceSourceLabel', () => {
  const ok = '2026-12-09T10:00:00+00:00'
  const old = '2026-12-02T10:00:00+00:00'

  it('names manual, local and unknown prices', () => {
    expect(priceSourceLabel({ known: false }, ok)).toBe('unknown')
    expect(priceSourceLabel({ known: true, source: 'manual' }, ok)).toBe('manual')
    expect(priceSourceLabel({ known: true, source: 'local' }, ok)).toBe('local')
  })

  it('dates automatic prices and flags ones the list no longer has', () => {
    expect(priceSourceLabel({ known: true, source: 'litellm', updated_at: null }, ok)).toBe('not in price list')
    expect(priceSourceLabel({ known: true, source: 'litellm', updated_at: ok }, ok)).toBe(`auto · ${formatShortDate(ok)}`)
    expect(priceSourceLabel({ known: true, source: 'litellm', updated_at: old }, ok))
      .toBe(`auto · last seen ${formatShortDate(old)}`)
  })

  it('treats a dated automatic price as current before any successful fetch', () => {
    expect(priceSourceLabel({ known: true, source: 'litellm', updated_at: old }, null))
      .toBe(`auto · ${formatShortDate(old)}`)
  })
})
