<script setup lang="ts">
import { computed, type PropType } from 'vue'
import type { Round, SessionDetailSession, Synthesis } from '../../api'
import { toPlainText } from '../../markdown'

const props = defineProps({
  session: { type: Object as PropType<SessionDetailSession>, required: true },
  rounds: { type: Array as PropType<Round[]>, default: () => [] },
  synthesis: { type: Object as PropType<Synthesis | null>, default: null },
  memberIdToModel: { type: Object as PropType<Record<string, string>>, default: () => ({}) },
})

const TERMINAL_STATES = new Set(['consensus', 'stagnated', 'capped', 'cancelled', 'failed'])
const isTerminal = computed(() => TERMINAL_STATES.has(props.session.status))

const headline = computed(() => {
  switch (props.session.status) {
    case 'consensus':  return 'Consensus reached'
    case 'stagnated':  return 'Debate stagnated'
    case 'capped':     return 'Hit max-rounds cap'
    case 'cancelled':  return 'Stopped by user'
    case 'failed':     return 'Session failed'
    default:           return ''
  }
})

const explainer = computed(() => {
  const n = props.session.total_rounds || 0
  const members = Object.keys(props.memberIdToModel).length
  switch (props.session.status) {
    case 'consensus':
      return `${members} member${members === 1 ? '' : 's'} agreed after ${n} round${n === 1 ? '' : 's'}.`
    case 'stagnated':
      return `Positions stopped moving after ${n} round${n === 1 ? '' : 's'} — chair synthesized the answer below.`
    case 'capped':
      return `Reached the max-rounds limit (${n}) without consensus — chair synthesis below.`
    case 'cancelled':
      return `You stopped this run after ${n} round${n === 1 ? '' : 's'}.`
    case 'failed':
      return `Every member errored, so the council produced no answer.`
    default:
      return ''
  }
})

// The agreed answer, stated up front. The server's majority_position clusters
// near-identical phrasings; fall back to the most descriptive agreeing position.
const consensusAnswer = computed(() => {
  if (props.session.status !== 'consensus') return ''
  const lastRound = props.rounds[props.rounds.length - 1]
  if (!lastRound) return ''
  if (lastRound.majority_position) return lastRound.majority_position
  const agreeing = (lastRound.contributions || [])
    .filter(c => c.vote === 'agree' && c.position)
    .map(c => c.position)
  return agreeing.sort((a, b) => b.length - a.length)[0] || ''
})

// The "why" behind a consensus: up to 3 distinct reasons, taken in turn from
// each agreeing member's final contribution so one member can't fill the list.
const consensusReasons = computed(() => {
  if (!consensusAnswer.value) return []
  const lastRound = props.rounds[props.rounds.length - 1]
  const lists = (lastRound?.contributions || [])
    .filter(c => c.vote === 'agree')
    .map(c => c.pros || [])
  const seen = new Set<string>()
  const out: string[] = []
  for (let i = 0; out.length < 3 && lists.some(l => i < l.length); i++) {
    for (const l of lists) {
      const text = toPlainText(l[i] || '')
      if (text && !seen.has(text.toLowerCase()) && out.length < 3) {
        seen.add(text.toLowerCase())
        out.push(text)
      }
    }
  }
  return out
})

// Failed runs store each member's provider error, quoted and "; "-joined.
// Usually they are the same message repeated, so show each once.
const errorDetails = computed(() => {
  if (props.session.status !== 'failed') return []
  const parts = (props.session.stop_reason || '')
    .split(/;\s*/)
    .map(s => s.trim().replace(/^"|"$/g, ''))
    .filter(Boolean)
  return [...new Set(parts)]
})

// Compute richer "why it ended" detail using the actual round data.
const whyDetail = computed(() => {
  const lastRound = props.rounds[props.rounds.length - 1]
  const n = props.session.total_rounds || 0
  switch (props.session.status) {
    case 'consensus': {
      // Show the unanimous answer if we can find it. Use the last round's
      // contributions (excluding devil's advocate is the runner's rule, but
      // by the time we hit consensus everyone non-DA agreed anyway).
      const agreeing = lastRound?.contributions?.filter(c => c.vote === 'agree') || []
      const avgConf = agreeing.length
        ? (agreeing.reduce((s, c) => s + (c.confidence || 0), 0) / agreeing.length).toFixed(1)
        : null
      return {
        rule: 'Consensus rule',
        body: `Every council member (excluding the devil's advocate, if any) voted `
          + `agree in round ${n}${avgConf ? ` with average confidence ${avgConf}/10` : ''}. `
          + `When unanimity lands and no one is still dissenting, the debate ends — `
          + `the chair doesn't need to synthesize because the council already agrees.`,
      }
    }
    case 'stagnated':
      return {
        rule: 'Stagnation rule',
        body: `Between rounds ${n - 1} and ${n}, every member's position stayed similar `
          + `to their previous one (above the stagnation_threshold set in Settings → Council, `
          + `default 92%). When positions stop moving, the debate is going in circles, so `
          + `the chair synthesizes a final answer from what's on the table.`,
      }
    case 'capped':
      return {
        rule: 'Max-rounds cap',
        body: `The council reached the max-rounds limit (currently ${n} rounds) without `
          + `hitting either consensus or stagnation. The chair synthesizes a final answer. `
          + `If you want longer debates, raise Max rounds in Settings → Council.`,
      }
    case 'cancelled':
      return {
        rule: 'User stop',
        body: `You clicked Stop after ${n} round${n === 1 ? '' : 's'}. Any in-flight `
          + `provider calls were cancelled mid-stream; the partial transcript is preserved `
          + `and you can re-run the session if you want to continue from this query.`,
      }
    case 'failed':
      return {
        rule: 'Hard failure',
        body: `Every member's provider call failed, so there was nothing to debate. `
          + `The error details above show what each provider returned.`,
      }
    default:
      return null
  }
})

// Final positions per member: last round's contribution.position if any,
// else first-opinion content (truncated).
const finalPositions = computed(() => {
  const lastRound = props.rounds[props.rounds.length - 1]
  return Object.entries(props.memberIdToModel).map(([mid, model]) => {
    const c = lastRound?.contributions?.find(x => x.member_id === mid)
    return {
      member_id: mid,
      model,
      position: c?.position || '(no debate rounds — see first opinion)',
      vote: c?.vote,
      confidence: c?.confidence,
      pros: c?.pros || [],
      cons: c?.cons || [],
    }
  })
})

// De-facto majority position — pulled from the LAST round's server-computed
// objective majority (clusters by first-answer noun, matches "changed"
// detection). More robust than a client-side full-string text-match
// (handles "Rust" vs "Rust remains the best option…" correctly).
const majorityPosition = computed(() => {
  const lastRound = props.rounds[props.rounds.length - 1]
  if (!lastRound || !lastRound.majority_position) return null
  if (lastRound.majority_count < 2) return null
  return {
    position: lastRound.majority_position,
    count: lastRound.majority_count,
    total: lastRound.majority_total,
    clear: lastRound.majority_clear,
  }
})

const allDisagree = computed(() =>
  finalPositions.value.length > 0
  && finalPositions.value.every(p => p.vote === 'disagree')
)

function voteTooltip(vote) {
  return vote === 'agree'
    ? 'Endorsed the emerging consensus (thought the council was landing on the right answer)'
    : 'Rejected the emerging consensus (thought the council was missing it)'
}
</script>

<template>
  <section
    v-if="isTerminal"
    class="result-banner"
    :class="`status-${session.status}`"
  >
    <header>
      <span class="status-icon" aria-hidden="true">
        <span v-if="session.status === 'consensus'">✓</span>
        <span v-else-if="session.status === 'failed'">✗</span>
        <span v-else>•</span>
      </span>
      <div>
        <h3>{{ headline }}</h3>
        <p class="explainer">{{ explainer }}</p>
      </div>
    </header>

    <p v-if="consensusAnswer" class="answer">
      <span class="answer-label">The council's answer</span>
      {{ consensusAnswer }}
    </p>
    <ul v-if="consensusReasons.length" class="answer-reasons" aria-label="Why the council agreed">
      <li v-for="(r, i) in consensusReasons" :key="i">{{ r }}</li>
    </ul>

    <template v-if="session.status === 'failed'">
      <p class="fix-hint">
        Usually a missing or wrong API key.
        <router-link to="/settings/keys">Check API keys</router-link>
      </p>
      <details v-if="errorDetails.length" class="more error-detail">
        <summary>Error details</summary>
        <ul>
          <li v-for="(e, i) in errorDetails" :key="i"><code>{{ e }}</code></li>
        </ul>
      </details>
    </template>

    <details v-if="finalPositions.length > 0" class="more final-positions">
      <summary>
        How each member voted
        <span class="count">{{ finalPositions.length }}</span>
      </summary>
      <p class="vote-help">
        "agree" means the member endorsed where the council was landing; "disagree" means they
        thought it was missing the answer. It isn't a vote between members.
      </p>
      <ul>
        <li v-for="p in finalPositions" :key="p.member_id" class="final-row">
          <div class="row-head">
            <code>{{ p.model }}</code>
            <span
              v-if="p.vote"
              class="badge"
              :class="`vote-${p.vote}`"
              :title="voteTooltip(p.vote)"
            >{{ p.vote }}</span>
            <span v-if="p.confidence !== undefined" class="badge confidence">conf {{ p.confidence }}</span>
            <span class="position">{{ p.position }}</span>
          </div>
          <div v-if="p.pros.length > 0 || p.cons.length > 0" class="pros-cons">
            <div v-if="p.pros.length > 0" class="pros">
              <h5>Why they picked it</h5>
              <ul>
                <li v-for="(pro, i) in p.pros" :key="`pro-${i}`">{{ pro }}</li>
              </ul>
            </div>
            <div v-if="p.cons.length > 0" class="cons">
              <h5>What they conceded</h5>
              <ul>
                <li v-for="(con, i) in p.cons" :key="`con-${i}`">{{ con }}</li>
              </ul>
            </div>
          </div>
        </li>
      </ul>

      <p v-if="majorityPosition" class="majority-note">
        <strong>De-facto majority:</strong>
        {{ majorityPosition.count }} of {{ majorityPosition.total }} members
        ended on <em>{{ majorityPosition.position }}</em>.
        <span v-if="allDisagree" class="meta">
          — Each member still voted <code>disagree</code> because each viewed
          the others as the dissenting voice. The runner requires unanimous
          <code>agree</code> for consensus, so the chair synthesized.
        </span>
      </p>
    </details>

    <details v-if="whyDetail" class="more why-detail">
      <summary>Why it ended <span class="rule-tag">{{ whyDetail.rule }}</span></summary>
      <p>{{ whyDetail.body }}</p>
    </details>
  </section>
</template>

<style scoped>
.result-banner {
  border-radius: var(--radius-lg);
  padding: 1.5rem 1.75rem;
  margin: 1rem 0 1.5rem;
  border: 2px solid var(--border);
  background: var(--surface);
  box-shadow: var(--shadow);
}

.result-banner.status-consensus {
  border-color: var(--success);
  background: linear-gradient(135deg, var(--success-soft) 0%, var(--surface) 70%);
}
.result-banner.status-stagnated,
.result-banner.status-capped {
  border-color: var(--warning);
  background: linear-gradient(135deg, var(--warning-soft) 0%, var(--surface) 70%);
}
.result-banner.status-failed {
  border-color: var(--danger);
  background: linear-gradient(135deg, var(--danger-soft) 0%, var(--surface) 70%);
}
/* Cancelled is the user's own action, not an error: neutral, not red. */
.result-banner.status-cancelled { border-color: var(--border-strong); }

header {
  display: flex;
  align-items: flex-start;
  gap: 1rem;
}

.status-icon {
  font-size: var(--fs-lg);
  line-height: 1;
  width: 2.5rem;
  height: 2.5rem;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  flex-shrink: 0;
}
.status-consensus .status-icon { background: var(--success); color: var(--surface); }
.status-stagnated .status-icon,
.status-capped .status-icon { background: var(--warning); color: var(--surface); }
.status-failed .status-icon { background: var(--danger); color: var(--surface); }
.status-cancelled .status-icon { background: var(--surface-3); color: var(--text-muted); }

header h3 { margin: 0; font-size: var(--fs-lg); font-weight: 700; }
.explainer { margin: 0.25rem 0 0; color: var(--text-muted); font-size: var(--fs-base); }

/* The agreed answer — the largest text in the banner after the verdict. */
.answer {
  margin: 1.25rem 0 0;
  font-size: var(--fs-md);
  font-weight: 600;
  line-height: 1.45;
  color: var(--text);
  overflow-wrap: anywhere;
}
.answer-label {
  display: block;
  margin-bottom: 0.25rem;
  font-size: var(--fs-xs);
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--success);
}

.answer-reasons {
  margin: 0.5rem 0 0;
  padding-left: 1.1rem;
  font-size: var(--fs-sm);
  line-height: 1.5;
  color: var(--text-muted);
}
.answer-reasons li { margin: 0.15rem 0; }

.fix-hint { margin: 1rem 0 0; font-size: var(--fs-sm); color: var(--text); }
.fix-hint a { font-weight: 600; margin-left: 0.25rem; }
.error-detail ul { list-style: none; padding: 0; margin: 0.5rem 0 0; }
.error-detail li { margin: 0.25rem 0; }
.error-detail code {
  display: block;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-size: var(--fs-xs);
  color: var(--text-muted);
}

/* Secondary detail lives behind quiet disclosures. */
.more {
  margin-top: 1rem;
  border-top: 1px solid var(--border);
  padding-top: 0.75rem;
}
.more > summary {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  min-height: 2rem;
  cursor: pointer;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text-muted);
  list-style: none;
}
.more > summary::-webkit-details-marker { display: none; }
.more > summary::before {
  content: '▸';
  display: inline-block;
  width: 1rem;
  transition: transform 0.15s ease;
}
.more[open] > summary::before { transform: rotate(90deg); }
.more > summary:hover { color: var(--text); }
.more .count {
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  padding: 0 0.5rem;
  font-size: var(--fs-xs);
}

.why-detail .rule-tag {
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  padding: 0.05rem 0.55rem;
  font-weight: 600;
  font-size: var(--fs-xs);
  color: var(--text);
}
.why-detail p {
  margin: 0.5rem 0 0;
  font-size: var(--fs-sm);
  line-height: 1.55;
  color: var(--text);
}

.vote-help {
  margin: 0.5rem 0 0.75rem;
  font-size: var(--fs-sm);
  color: var(--text-muted);
}

.majority-note {
  margin: 0.75rem 0 0;
  padding: 0.7rem 0.85rem;
  background: var(--surface);
  border-left: 3px solid var(--primary);
  border-radius: 0 var(--radius) var(--radius) 0;
  font-size: var(--fs-sm);
  line-height: 1.5;
  color: var(--text);
}
.majority-note em { font-style: normal; font-weight: 600; }
.majority-note .meta { color: var(--text-muted); }
.majority-note code { background: var(--surface-2); padding: 0.05rem 0.35rem; border-radius: var(--radius-sm); font-size: var(--fs-sm); }

/* One divider per member instead of card → column → chip boxes. */
.final-positions > ul { list-style: none; padding: 0; margin: 0; }
.final-positions > ul > li.final-row {
  padding: 0.75rem 0;
  border-bottom: 1px solid var(--border);
  font-size: var(--fs-sm);
}
.final-positions > ul > li.final-row:last-child { border-bottom: 0; }
.row-head {
  display: flex;
  align-items: center;
  gap: 0.55rem;
  flex-wrap: wrap;
}
.pros-cons {
  margin-top: 0.5rem;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0.5rem 1.5rem;
}
@media (max-width: 720px) {
  .pros-cons { grid-template-columns: 1fr; }
}
.pros h5, .cons h5 {
  margin: 0 0 0.25rem;
  font-size: var(--fs-xs);
  text-transform: uppercase;
  letter-spacing: 0.05em;
  font-weight: 600;
}
.pros h5 { color: var(--success); }
.cons h5 { color: var(--warning); }
.pros ul, .cons ul {
  list-style: disc;
  padding-left: 1.1rem;
  margin: 0;
}
.pros li, .cons li {
  font-size: var(--fs-sm);
  line-height: 1.45;
  color: var(--text);
  margin: 0.15rem 0;
}
.final-positions code { background: transparent; padding: 0; font-weight: 600; font-size: var(--fs-sm); }
.final-positions .position { flex: 1 1 14rem; min-width: 0; color: var(--text); }

.badge {
  display: inline-flex;
  align-items: center;
  padding: 0.15rem 0.55rem;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  text-transform: lowercase;
}
.vote-agree { background: var(--success-soft); color: var(--success); }
.vote-disagree { background: var(--danger-soft); color: var(--danger); }
.confidence { background: var(--surface-2); color: var(--text-muted); border: 1px solid var(--border); }

@media (max-width: 600px) {
  .result-banner { padding: 1rem; }
  header { gap: 0.75rem; }
  .status-icon { width: 2rem; height: 2rem; font-size: var(--fs-md); }
}
</style>
