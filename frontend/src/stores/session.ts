// Per-session reactive state. Loaded via /api/v1/sessions/{id}; SSE events
// from /api/council/{id}/stream mutate it incrementally.
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import {
  api,
  type SessionDetailSession,
  type FirstOpinion,
  type Round,
  type Contribution,
  type Synthesis,
  type SessionFile,
  type PerMember,
  type MemoryCandidate,
  type Clarification,
  type VisionSummary,
} from '../api'

interface TokenEvent { member_id: string; round?: number; text: string }
interface SynthesisTokenEvent { text: string }
interface SessionFailedEvent { message: string }
interface MemoryCandidatesEvent { candidates?: MemoryCandidate[] }
interface RoundStartedEvent { round: number }
interface MemberFinishedEvent { member_id: string; round: number; error?: string }

export const useSessionStore = defineStore('session', () => {
  const session = ref<SessionDetailSession | null>(null)
  const firstOpinions = ref<FirstOpinion[]>([])
  const rounds = ref<Round[]>([])
  const synthesis = ref<Synthesis | null>(null)
  const sessionFiles = ref<SessionFile[]>([])
  const memberIdToModel = ref<Record<string, string>>({})
  // Display name for each member: raw model name, plus the role in parens
  // when it differs from "default". This is what the UI should show wherever
  // two members might share the same underlying model — without the suffix,
  // duplicates are indistinguishable.
  const memberIdToDisplay = computed<Record<string, string>>(() => {
    const out: Record<string, string> = {}
    const roles = session.value?.roles || {}
    for (const [mid, model] of Object.entries(memberIdToModel.value)) {
      const role = roles[mid]
      out[mid] = role && role !== 'default' ? `${model} (${role})` : model
    }
    return out
  })
  const perMember = ref<PerMember[]>([])
  const totalTokensIn = ref(0)
  const totalTokensOut = ref(0)
  const memoryCandidates = ref<(MemoryCandidate & { status: string })[]>([])
  const synthesisStream = ref('')
  const synthesisError = ref<string | null>(null)
  const clarifications = ref<Clarification[]>([])
  // Vision pre-pass state. While running: visionRunning=true,
  // visionModel/visionImageSources set from `vision_started`, and individual
  // sources accumulate in visionFinishedSources / visionLiveSummaries as
  // images get described. After completion, visionSummaries holds the
  // persisted rows from the API.
  const visionRunning = ref(false)
  const visionModel = ref<string | null>(null)
  const visionImageSources = ref<string[]>([])
  const visionFinishedSources = ref<Set<string>>(new Set())
  const visionLiveSummaries = ref<Record<string, string>>({})
  const visionSummaries = ref<VisionSummary[]>([])

  // Per-member streaming buffers, keyed by `${member_id}::${round}`.
  const liveBuffers = ref<Record<string, string>>({})

  // Live progress tracking. Set to the current round index while it streams
  // (round 0 for first opinions, round >= 1 for debate). Null between rounds
  // and when the session is finished.
  const inFlightRound = ref<number | null>(null)
  const finishedMembersThisRound = ref<Set<string>>(new Set())
  const memberErrorsThisRound = ref<Record<string, string>>({})

  const loading = ref(false)
  const error = ref<string | null>(null)

  function liveBufferKey(memberId: string, round: number) {
    return `${memberId}::${round}`
  }

  // Bumped by every load() and reset(): a response whose seq is stale (user
  // switched sessions, or a newer reload started) is dropped.
  let loadSeq = 0

  async function load(sessionId: string) {
    const seq = ++loadSeq
    loading.value = true
    error.value = null
    try {
      const data = await api.getSession(sessionId)
      if (seq !== loadSeq) return
      session.value = data.session
      firstOpinions.value = data.first_opinions
      rounds.value = data.rounds
      synthesis.value = data.synthesis
      sessionFiles.value = data.session_files
      memberIdToModel.value = data.member_id_to_model
      perMember.value = data.per_member
      totalTokensIn.value = data.total_tokens_in
      totalTokensOut.value = data.total_tokens_out
      clarifications.value = data.clarifications || []
      visionSummaries.value = data.vision_summaries || []
      liveBuffers.value = {}
      synthesisStream.value = ''
      // Hydrate synthesisError from the persisted column so re-opening a
      // failed session shows the banner (not just the live SSE event).
      // If the column is empty we leave the existing ref untouched so a
      // live synthesis_failed event that just arrived isn't wiped.
      if (data.session.synthesis_error) {
        synthesisError.value = data.session.synthesis_error
      }
    } catch (e) {
      if (seq === loadSeq) error.value = (e as Error).message
    } finally {
      if (seq === loadSeq) loading.value = false
    }
  }

  // ---- SSE event handlers ----

  function onToken(d: unknown) {
    const { member_id, round, text } = d as TokenEvent
    const r = round === undefined ? 0 : round
    const key = liveBufferKey(member_id, r)
    liveBuffers.value[key] = (liveBuffers.value[key] || '') + text
  }

  function onRoundStarted(d: unknown) {
    const { round } = d as RoundStartedEvent
    inFlightRound.value = round
    finishedMembersThisRound.value = new Set()
    memberErrorsThisRound.value = {}
  }

  function onMemberFinished(d: unknown) {
    const { member_id, error: err } = d as MemberFinishedEvent
    // Vue can track Set mutations but it's clearer to assign a new Set so
    // any computed depending on identity re-runs reliably.
    const next = new Set(finishedMembersThisRound.value)
    next.add(member_id)
    finishedMembersThisRound.value = next
    if (err) {
      memberErrorsThisRound.value = { ...memberErrorsThisRound.value, [member_id]: err }
    }
  }

  function onSynthesisToken(d: unknown) {
    const { text } = d as SynthesisTokenEvent
    synthesisStream.value += text
  }

  async function onRoundFinished(d: unknown, sessionId: string) {
    // Drop the round's live buffers: the persisted contributions render
    // those tokens now, so keeping them around leaks memory.
    const payload = d as {
      round?: number
      label_map?: Record<string, string>
      contributions?: Contribution[]
      first_opinions?: FirstOpinion[]
    } | null
    const round = payload?.round
    if (round !== undefined) {
      const next: Record<string, string> = {}
      for (const [k, v] of Object.entries(liveBuffers.value)) {
        if (!k.endsWith(`::${round}`)) next[k] = v
      }
      liveBuffers.value = next
      // Clear live-progress state once the round is persisted. The persisted
      // Round card replaces the in-flight panel.
      if (inFlightRound.value === round) {
        inFlightRound.value = null
        finishedMembersThisRound.value = new Set()
        memberErrorsThisRound.value = {}
      }
    }
    // Round 0 fast path: SSE carries the persisted first_opinions, so we can
    // populate the round-zero tabs without refetching the whole SessionDetail.
    if (round === 0 && payload?.first_opinions !== undefined) {
      firstOpinions.value = payload.first_opinions
      // Update perMember rows / total tokens from the same payload so the
      // cost footer reflects round-0 spend immediately. perMember is keyed
      // by member_id, so we update by member_id and leave non-round-0 rows.
      const byId: Record<string, FirstOpinion> = {}
      for (const o of payload.first_opinions) byId[o.member_id] = o
      perMember.value = Object.entries(memberIdToModel.value).map(([mid, model]) => {
        const op = byId[mid]
        return {
          member_id: mid,
          model,
          tokens_in: op?.tokens_in ?? 0,
          tokens_out: op?.tokens_out ?? 0,
          cost_usd: op?.cost_usd ?? 0,
        }
      })
      totalTokensIn.value = perMember.value.reduce((s, p) => s + p.tokens_in, 0)
      totalTokensOut.value = perMember.value.reduce((s, p) => s + p.tokens_out, 0)
      return
    }
    // Round N fast path: SSE carries the full round shape — append it
    // directly. Saves ~50 KB per round on a 5-member 10-round session.
    if (
      payload?.round !== undefined &&
      payload.contributions !== undefined &&
      payload.label_map !== undefined
    ) {
      const p: any = payload
      const newRound: Round = {
        index: payload.round,
        label_map: payload.label_map,
        contributions: payload.contributions,
        majority_position: p.majority_position ?? null,
        majority_count: p.majority_count ?? 0,
        majority_total: p.majority_total ?? payload.contributions.length,
        majority_clear: p.majority_clear ?? false,
      }
      const existingIdx = rounds.value.findIndex((r) => r.index === newRound.index)
      const isFirstSeen = existingIdx < 0
      if (existingIdx >= 0) rounds.value.splice(existingIdx, 1, newRound)
      else rounds.value = [...rounds.value, newRound]
      // Accumulate this round's per-member tokens/cost into perMember +
      // running totals so the cost footer updates live instead of freezing
      // at round-0 numbers until session_finished refetches. Gated behind
      // isFirstSeen so a duplicate round_finished event (SSE replay,
      // reconnect quirk) doesn't double-count.
      if (isFirstSeen) {
        const byId: Record<string, { tokens_in: number; tokens_out: number; cost_usd: number }> = {}
        for (const c of payload.contributions) {
          byId[c.member_id] = {
            tokens_in: c.tokens_in, tokens_out: c.tokens_out, cost_usd: c.cost_usd,
          }
        }
        perMember.value = perMember.value.map((p) => {
          const add = byId[p.member_id]
          if (!add) return p
          return {
            ...p,
            tokens_in: p.tokens_in + add.tokens_in,
            tokens_out: p.tokens_out + add.tokens_out,
            cost_usd: p.cost_usd + add.cost_usd,
          }
        })
        totalTokensIn.value = perMember.value.reduce((s, p) => s + p.tokens_in, 0)
        totalTokensOut.value = perMember.value.reduce((s, p) => s + p.tokens_out, 0)
        // Also bump session.total_cost_usd so the footer's "$X.XXXX total"
        // reflects the new round's cost. session_finished will overwrite this
        // with the authoritative DB value.
        if (session.value) {
          const roundTotal = payload.contributions.reduce((s, c) => s + c.cost_usd, 0)
          session.value.total_cost_usd = (session.value.total_cost_usd || 0) + roundTotal
        }
      }
      return
    }
    // Fallback for legacy/short payloads: refetch.
    await load(sessionId)
  }

  async function onSessionFinished(_payload: unknown, sessionId: string) {
    await load(sessionId)
  }

  function onSessionFailed(d: unknown) {
    const { message } = d as SessionFailedEvent
    if (session.value) session.value.status = 'failed'
    error.value = message
  }

  function onMemoryCandidates(d: unknown) {
    const { candidates } = d as MemoryCandidatesEvent
    if (!candidates) return
    memoryCandidates.value = [
      ...memoryCandidates.value,
      ...candidates.map((c) => ({ ...c, status: 'pending' })),
    ]
  }

  function dismissCandidate(id: number, status: string) {
    memoryCandidates.value = memoryCandidates.value
      .map((c) => (c.id === id ? { ...c, status } : c))
      .filter((c) => c.status === 'pending' || c.status === 'saved' || c.status === 'discarded')
    setTimeout(() => {
      memoryCandidates.value = memoryCandidates.value.filter((c) => c.id !== id)
    }, 2000)
  }

  function reset() {
    loadSeq++
    loading.value = false
    session.value = null
    firstOpinions.value = []
    rounds.value = []
    synthesis.value = null
    sessionFiles.value = []
    memberIdToModel.value = {}
    perMember.value = []
    totalTokensIn.value = 0
    totalTokensOut.value = 0
    memoryCandidates.value = []
    synthesisStream.value = ''
    synthesisError.value = null
    clarifications.value = []
    visionRunning.value = false
    visionModel.value = null
    visionImageSources.value = []
    visionFinishedSources.value = new Set()
    visionLiveSummaries.value = {}
    visionSummaries.value = []
    liveBuffers.value = {}
    inFlightRound.value = null
    finishedMembersThisRound.value = new Set()
    memberErrorsThisRound.value = {}
    error.value = null
  }

  function onSynthesisFailed(d: unknown) {
    const msg = (d as { message?: string } | null)?.message
    synthesisError.value = msg || 'Synthesis failed'
  }

  function onVisionStarted(d: unknown) {
    const { model, sources } = d as { model: string; image_count: number; sources: string[] }
    visionRunning.value = true
    visionModel.value = model
    visionImageSources.value = sources || []
    visionFinishedSources.value = new Set()
    visionLiveSummaries.value = {}
  }

  function onVisionImageStarted(_d: unknown) {
    // Currently a no-op on the store side — the UI shows "thinking" for any
    // source that's neither in visionFinishedSources nor errored. We keep
    // the event in the wiring so it's available if we add per-image
    // streaming later.
  }

  function onVisionImageFinished(d: unknown) {
    const { source, summary } = d as { source: string; summary: string }
    const next = new Set(visionFinishedSources.value)
    next.add(source)
    visionFinishedSources.value = next
    visionLiveSummaries.value = { ...visionLiveSummaries.value, [source]: summary }
  }

  function onVisionFinished(_d: unknown) {
    visionRunning.value = false
    // The full persisted rows arrive on the next load() (triggered by
    // session_finished or a manual refresh). Until then, the visionLive*
    // state keeps the panel populated.
  }

  function onClarificationAdded(d: unknown) {
    const c = d as Clarification
    if (!c || typeof c.id !== 'number') return
    // De-dupe in case the SSE event lands AND a subsequent load() also
    // includes this row.
    if (clarifications.value.some((x) => x.id === c.id)) return
    clarifications.value = [...clarifications.value, c]
  }

  return {
    session, firstOpinions, rounds, synthesis, sessionFiles, clarifications,
    memberIdToModel, memberIdToDisplay, perMember, totalTokensIn, totalTokensOut,
    memoryCandidates, synthesisStream, synthesisError, liveBuffers,
    inFlightRound, finishedMembersThisRound, memberErrorsThisRound,
    visionRunning, visionModel, visionImageSources,
    visionFinishedSources, visionLiveSummaries, visionSummaries,
    loading, error,
    load, reset,
    liveBufferKey,
    onToken, onRoundStarted, onMemberFinished,
    onSynthesisToken, onRoundFinished, onSessionFinished,
    onSessionFailed, onSynthesisFailed, onMemoryCandidates, dismissCandidate,
    onClarificationAdded,
    onVisionStarted, onVisionImageStarted, onVisionImageFinished, onVisionFinished,
  }
})
