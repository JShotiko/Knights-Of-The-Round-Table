import { useSSE, type SSEHandler } from './useSSE'

interface SessionStore {
  onToken: SSEHandler
  onRoundStarted: SSEHandler
  onMemberFinished: SSEHandler
  onRoundFinished: (d: any, sid: string) => unknown
  onSynthesisToken: SSEHandler
  onSessionFinished: (d: any, sid: string) => Promise<unknown> | unknown
  onSessionFailed: SSEHandler
  onSynthesisFailed: SSEHandler
  onMemoryCandidates: SSEHandler
  onClarificationAdded: SSEHandler
  onVisionStarted: SSEHandler
  onVisionImageStarted: SSEHandler
  onVisionImageFinished: SSEHandler
  onVisionFinished: SSEHandler
  load: (sid: string) => Promise<unknown>
  session: { status: string } | null
}

interface SidebarStore {
  refresh: () => unknown
}

/** Wire the per-session SSE stream to the session store + sidebar refresh.
 *
 * Returns a `{ status, close }` handle whose `close()` is permanent (the
 * underlying useSSE stops reconnecting once close() fires). Terminal events
 * (`session_finished` / `session_failed`) call close() so the EventSource
 * doesn't dangle. */
export function useSessionStream(sid: string, store: SessionStore, sidebarStore: SidebarStore) {
  // Holder so the closure-captured handlers can call sse.close() once it
  // exists. Cleaner than a top-level `let sse` mutated mid-construction.
  const ref: { sse: ReturnType<typeof useSSE> | null } = { sse: null }

  const handlers: Record<string, SSEHandler> = {
    round_started: (d, e) => store.onRoundStarted(d, e),
    token: (d, e) => store.onToken(d, e),
    member_finished: (d, e) => store.onMemberFinished(d, e),
    round_finished: (d) => store.onRoundFinished(d, sid),
    synthesis_token: (d, e) => store.onSynthesisToken(d, e),
    // Close first: the server ends the stream right after these, and an
    // error fired during the reload would otherwise schedule a reconnect.
    session_finished: async (d) => {
      ref.sse?.close()
      sidebarStore.refresh()
      await store.onSessionFinished(d, sid)
    },
    session_failed: async (d, e) => {
      ref.sse?.close()
      sidebarStore.refresh()
      await store.load(sid)
      // After load(), which clears store.error, so the failure message sticks.
      store.onSessionFailed(d, e)
    },
    synthesis_failed: (d, e) => {
      // Surfaces in the UI via `store.synthesisError` (see SessionDetailView).
      store.onSynthesisFailed(d, e)
    },
    memory_candidates: (d, e) => store.onMemoryCandidates(d, e),
    clarification_added: (d, e) => store.onClarificationAdded(d, e),
    vision_started: (d, e) => store.onVisionStarted(d, e),
    vision_image_started: (d, e) => store.onVisionImageStarted(d, e),
    vision_image_finished: (d, e) => store.onVisionImageFinished(d, e),
    vision_finished: (d, e) => store.onVisionFinished(d, e),
  }

  // On a dropped connection, reload: if the session ended meanwhile we'd
  // never get its terminal event, so stop reconnecting and show final state.
  ref.sse = useSSE(`/api/council/${sid}/stream`, handlers, async () => {
    await store.load(sid)
    return store.session?.status === 'running'
  })
  return ref.sse
}
