import { ref, onBeforeUnmount, getCurrentInstance, type Ref } from 'vue'

export type SSEStatus = 'idle' | 'open' | 'closed' | 'error' | 'reconnecting'
export type SSEHandler = (data: unknown, e: MessageEvent) => void

const MAX_RETRIES = 10

/** Wrap an EventSource in a composable, with exponential-backoff reconnect.
 *
 * `shouldReconnect` runs after each error, before the retry is scheduled;
 * resolving false closes the stream for good (e.g. the session finished
 * while we were disconnected). After MAX_RETRIES consecutive failures the
 * stream gives up with status 'error'. */
export function useSSE(
  url: string,
  handlers: Record<string, SSEHandler>,
  shouldReconnect?: () => Promise<boolean>,
): {
  status: Ref<SSEStatus>
  close: () => void
} {
  const status = ref<SSEStatus>('idle')
  let es: EventSource | null = null
  let stopped = false
  let attempts = 0
  let retryTimer: ReturnType<typeof setTimeout> | null = null

  // Backoff: 500ms, 1s, 2s, 4s, capped at 8s.
  function backoffMs(): number {
    const ms = Math.min(500 * 2 ** attempts, 8000)
    attempts += 1
    return ms
  }

  function open(): void {
    if (stopped || es) return
    es = new EventSource(url)
    status.value = 'open'
    for (const [evt, fn] of Object.entries(handlers || {})) {
      es.addEventListener(evt, (e: Event) => {
        const me = e as MessageEvent
        let data: unknown = null
        try { data = JSON.parse(me.data) } catch { data = me.data }
        fn(data, me)
      })
    }
    es.addEventListener('open', () => {
      status.value = 'open'
      attempts = 0
    })
    es.addEventListener('error', async () => {
      // The browser's EventSource auto-reconnects, but only on connection loss
      // (not on a server-emitted close). We close it ourselves and schedule a
      // reconnect with exponential backoff so we control the pacing.
      if (stopped) return
      if (es) { es.close(); es = null }
      if (attempts >= MAX_RETRIES) {
        close()
        status.value = 'error'
        return
      }
      status.value = 'reconnecting'
      // A failing check counts as "keep trying" — the retry cap still bounds it.
      if (shouldReconnect && !(await shouldReconnect().catch(() => true))) {
        close()
        return
      }
      if (stopped) return // close() was called while the check was in flight
      retryTimer = setTimeout(open, backoffMs())
    })
  }

  function close(): void {
    stopped = true
    if (retryTimer) { clearTimeout(retryTimer); retryTimer = null }
    if (es) { es.close(); es = null }
    status.value = 'closed'
  }

  // Skip when called outside synchronous setup (e.g. after an await); the
  // caller owns close() then, and Vue would warn about a missing instance.
  if (getCurrentInstance()) onBeforeUnmount(close)

  open()
  return { status, close }
}
