// Money as the UI shows it: "$0" for free (local) runs instead of "$0.0000",
// otherwise 4 decimals because single API calls cost fractions of a cent.
export function formatUsd(n: number | null | undefined): string {
  const v = n || 0
  return v === 0 ? '$0' : `$${v.toFixed(4)}`
}

// Stored timestamps are UTC ISO strings; show them in the viewer's own zone.
const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const shortDateTime = new Intl.DateTimeFormat(undefined, {
  day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
})

export function formatDateTime(iso: string): string {
  return dateTime.format(new Date(iso))
}

// Compact form for lists: "25 May, 14:47". The time tells same-day reruns apart.
export function formatShortDateTime(iso: string): string {
  return shortDateTime.format(new Date(iso))
}

// Token counts: "11,196", not "11196".
export function formatCount(n: number | null | undefined): string {
  return (n || 0).toLocaleString()
}

const shortDate = new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short' })

// "9 Dec": when a price was last confirmed.
export function formatShortDate(iso: string): string {
  return shortDate.format(new Date(iso))
}
