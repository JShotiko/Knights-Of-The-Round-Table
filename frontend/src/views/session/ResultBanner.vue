<script setup>
import { computed } from 'vue'

const props = defineProps({
  session: { type: Object, required: true },
  rounds: { type: Array, default: () => [] },
  synthesis: { type: Object, default: null },
  memberIdToModel: { type: Object, default: () => ({}) },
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
      return `All members errored at round 0. ${props.session.stop_reason || ''}`
    default:
      return ''
  }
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
        body: `All council members errored at round 0 — no debate could start. `
          + `${props.session.stop_reason || ''}. Check the dev server log for the underlying `
          + `provider error (usually a missing API key or wrong model name).`,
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
      <span class="status-icon">
        <span v-if="session.status === 'consensus'">✓</span>
        <span v-else-if="session.status === 'failed'">✗</span>
        <span v-else>•</span>
      </span>
      <div>
        <h3>{{ headline }}</h3>
        <p class="explainer">{{ explainer }}</p>
      </div>
    </header>

    <div v-if="whyDetail" class="why-detail">
      <h4>Why it ended — <span class="rule-tag">{{ whyDetail.rule }}</span></h4>
      <p>{{ whyDetail.body }}</p>
    </div>

    <div v-if="finalPositions.length > 0" class="final-positions">
      <h4>
        Final positions
        <span class="vote-help" title="The vote field shows whether each member endorsed the council's emerging consensus. 'agree' = they thought the room was landing on the right answer; 'disagree' = they thought the room was missing it. It's NOT a pairwise vote.">
          ⓘ what do these mean?
        </span>
      </h4>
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
    </div>

    <div v-if="synthesis" class="synthesis-pointer">
      <strong>Chair synthesis</strong> by <code>{{ synthesis.chair_model }}</code> — see below.
    </div>
  </section>
</template>

<style scoped>
.result-banner {
  border-radius: 14px;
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
.result-banner.status-cancelled,
.result-banner.status-failed {
  border-color: var(--danger);
  background: linear-gradient(135deg, var(--danger-soft) 0%, var(--surface) 70%);
}

header {
  display: flex;
  align-items: flex-start;
  gap: 1rem;
}

.status-icon {
  font-size: 2rem;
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
.status-consensus .status-icon { background: var(--success); color: white; }
.status-stagnated .status-icon,
.status-capped .status-icon { background: var(--warning); color: white; }
.status-cancelled .status-icon,
.status-failed .status-icon { background: var(--danger); color: white; }

header h3 { margin: 0; font-size: 1.35rem; font-weight: 700; }
.explainer { margin: 0.25rem 0 0; color: var(--text-muted); font-size: 0.95rem; }

.why-detail {
  margin-top: 1.25rem;
  padding: 0.9rem 1.1rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
}
.why-detail h4 {
  margin: 0 0 0.4rem;
  font-size: 0.78rem;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-muted);
  display: flex;
  align-items: center;
  gap: 0.5rem;
}
.why-detail .rule-tag {
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 0.05rem 0.55rem;
  text-transform: none;
  letter-spacing: 0;
  font-weight: 600;
  font-size: 0.72rem;
  color: var(--text);
}
.why-detail p {
  margin: 0;
  font-size: 0.92rem;
  line-height: 1.55;
  color: var(--text);
}

.final-positions { margin-top: 1.25rem; }
.final-positions h4 {
  margin: 0 0 0.5rem;
  font-size: 0.78rem;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-muted);
  display: flex;
  align-items: center;
  gap: 0.6rem;
}
.vote-help {
  font-size: 0.72rem;
  font-weight: 500;
  letter-spacing: 0;
  text-transform: none;
  color: var(--primary);
  cursor: help;
  border-bottom: 1px dotted var(--primary);
}

.majority-note {
  margin: 0.75rem 0 0;
  padding: 0.7rem 0.85rem;
  background: var(--surface);
  border-left: 3px solid var(--primary);
  border-radius: 0 8px 8px 0;
  font-size: 0.92rem;
  line-height: 1.5;
  color: var(--text);
}
.majority-note em { font-style: normal; font-weight: 600; }
.majority-note .meta { color: var(--text-muted); }
.majority-note code { background: var(--surface-2); padding: 0.05rem 0.35rem; border-radius: 4px; font-size: 0.82rem; }
.final-positions > ul { list-style: none; padding: 0; margin: 0; }
.final-positions > ul > li.final-row {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 0.65rem 0.85rem;
  margin-bottom: 0.5rem;
  font-size: 0.92rem;
}
.row-head {
  display: flex;
  align-items: center;
  gap: 0.55rem;
  flex-wrap: wrap;
}
.pros-cons {
  margin-top: 0.65rem;
  padding-top: 0.65rem;
  border-top: 1px dashed var(--border);
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0.85rem;
}
@media (max-width: 720px) {
  .pros-cons { grid-template-columns: 1fr; }
}
.pros, .cons {
  background: var(--surface-2);
  border-radius: 6px;
  padding: 0.55rem 0.75rem;
}
.pros { border-left: 3px solid var(--success); }
.cons { border-left: 3px solid var(--warning); }
.pros h5, .cons h5 {
  margin: 0 0 0.35rem;
  font-size: 0.72rem;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--text-muted);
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
  font-size: 0.86rem;
  line-height: 1.45;
  color: var(--text);
  margin: 0.15rem 0;
}
.final-positions code { background: transparent; padding: 0; font-weight: 600; font-size: 0.88rem; }
.final-positions .position { flex: 1; min-width: 250px; color: var(--text); }

.badge {
  display: inline-flex;
  align-items: center;
  padding: 0.15rem 0.55rem;
  border-radius: 999px;
  font-size: 0.74rem;
  font-weight: 600;
  text-transform: lowercase;
}
.vote-agree { background: var(--success-soft); color: var(--success); }
.vote-disagree { background: var(--danger-soft); color: var(--danger); }
.confidence { background: var(--surface-2); color: var(--text-muted); border: 1px solid var(--border); }

.synthesis-pointer {
  margin-top: 1rem;
  padding: 0.7rem 0.9rem;
  background: var(--surface-2);
  border-left: 3px solid var(--primary);
  border-radius: 0 8px 8px 0;
  font-size: 0.9rem;
  color: var(--text-muted);
}
.synthesis-pointer code { background: transparent; padding: 0; font-weight: 600; color: var(--text); }
</style>
