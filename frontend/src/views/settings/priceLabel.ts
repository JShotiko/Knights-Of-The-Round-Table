import type { PricingRow } from '../../api'
import { formatShortDate } from '../../format'

// The Source column of Settings → Pricing.
export function priceSourceLabel(row: PricingRow, lastSuccessAt: string | null): string {
  if (!row.known) return 'unknown'
  if (row.source === 'manual') return 'manual'
  if (row.source === 'local') return 'local'
  if (!row.updated_at) return 'not in price list'
  // Confirmed before the latest successful fetch: the list no longer has it.
  if (lastSuccessAt && new Date(row.updated_at) < new Date(lastSuccessAt)) {
    return `auto · last seen ${formatShortDate(row.updated_at)}`
  }
  return `auto · ${formatShortDate(row.updated_at)}`
}
