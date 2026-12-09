// Money as the UI shows it: "$0" for free (local) runs instead of "$0.0000",
// otherwise 4 decimals because single API calls cost fractions of a cent.
export function formatUsd(n: number | null | undefined): string {
  const v = n || 0
  return v === 0 ? '$0' : `$${v.toFixed(4)}`
}
