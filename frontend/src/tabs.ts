import { nextTick } from 'vue'

// Next tab id for an arrow / Home / End key, wrapping at the ends; null for
// any other key. Pure, so it is unit-tested.
export function nextTabId(key: string, ids: string[], current: string | null): string | null {
  if (ids.length === 0) return null
  const i = Math.max(0, ids.indexOf(current ?? ''))
  const step: Record<string, number> = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: ids.length - 1 }
  if (!(key in step)) return null
  return ids[(step[key] + ids.length) % ids.length]
}

// Keydown handler for a role="tablist": select the next tab and move focus to it.
export function onTablistKeydown(
  e: KeyboardEvent, ids: string[], current: string | null, select: (id: string) => void,
): void {
  const id = nextTabId(e.key, ids, current)
  if (id === null) return
  e.preventDefault()
  const list = e.currentTarget as HTMLElement
  select(id)
  nextTick(() => list.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]')?.focus())
}
