<script setup lang="ts">
import { computed, ref, onMounted, onBeforeUnmount, type PropType } from 'vue'
import type { FirstOpinion, Round } from '../../api'
import { resolveLabels, extractCitedModels } from './labelResolver'
import { formatFirstOpinion } from './firstOpinionProse'
import { parseStructuredOpinion } from './firstOpinionStructured'
import TextModal from './TextModal.vue'
import { toPlainText } from '../../markdown'

const props = defineProps({
  firstOpinions: { type: Array as PropType<FirstOpinion[]>, required: true },
  rounds: { type: Array as PropType<Round[]>, required: true },
  memberIdToModel: { type: Object as PropType<Record<string, string>>, required: true },
  roles: { type: Object as PropType<Record<string, string>>, default: () => ({}) },
})

const memberIds = computed(() => Object.keys(props.memberIdToModel))

// The grid is wider than the page once there are 3+ rounds. The latest round
// matters most, so the first time the grid becomes visible (its section opens)
// scroll it to the end; fade the right edge while more columns are off-screen.
const gridEl = ref<HTMLElement | null>(null)
const moreRight = ref(false)
let shownOnce = false
function updateMore() {
  const el = gridEl.value
  if (el) moreRight.value = el.scrollLeft + el.clientWidth < el.scrollWidth - 1
}
const resizeObs = new ResizeObserver(() => {
  const el = gridEl.value
  if (!el || el.clientWidth === 0) return
  if (!shownOnce) { shownOnce = true; el.scrollLeft = el.scrollWidth }
  updateMore()
})
onMounted(() => { if (gridEl.value) resizeObs.observe(gridEl.value) })
onBeforeUnmount(() => resizeObs.disconnect())
const grid = computed(() => memberIds.value.map(mid => ({
  mid,
  cells: props.rounds.map((r, idx) => ({ r, cell: cellFor(mid, r), changed: changedFrom(mid, idx) })),
})))

function firstOpinionFor(mid: string) {
  const op = props.firstOpinions.find(o => o.member_id === mid)
  // Strip ```json``` fences if the model emitted JSON for the free-form
  // round-0 prompt (qwen-flavored models tend to do this).
  return formatFirstOpinion(op?.content || '')
}

const modal = ref<{ title: string; content: string; meta: Record<string, unknown> } | null>(null)
function openModal(title: string, content: string, meta: Record<string, unknown>) {
  modal.value = { title, content, meta }
}
function closeModal() { modal.value = null }

function cellFor(mid: string, round: Round) {
  const c = round.contributions.find(x => x.member_id === mid)
  if (!c) return null
  const dissent = resolveLabels(c.dissent_reason || '', round.label_map, props.memberIdToModel)
  const citations = (c.citations || []).map(cit =>
    resolveLabels(cit, round.label_map, props.memberIdToModel)
  )
  const free_text = resolveLabels(c.free_text || '', round.label_map, props.memberIdToModel)
  const respondingTo = extractCitedModels(
    [dissent, ...citations, free_text],
    props.memberIdToModel,
    props.memberIdToModel[mid] || c.real_model,
  )
  // Vote↔majority mismatch: server marks each contribution with in_majority.
  // The interesting cases are agree-but-minority (member misread the room
  // as agreeing) and disagree-but-majority (member was actually with the
  // majority but voted against the perceived consensus).
  let mismatch: 'agree-but-minority' | 'disagree-but-majority' | null = null
  if (c.in_majority != null) {
    if (c.vote === 'agree' && !c.in_majority) {
      mismatch = 'agree-but-minority'
    } else if (c.vote === 'disagree' && c.in_majority) {
      mismatch = 'disagree-but-majority'
    }
  }
  return {
    position: c.position,
    vote: c.vote,
    confidence: c.confidence,
    dissent,
    citations,
    free_text,
    respondingTo,
    respondingLabel: c.vote === 'agree' ? 'Aligned with' : 'Pushing back on',
    mismatch,
  }
}

// Did this member's position change from the previous round?
//
// Round 1 (roundIdx === 0): the round-0 content is free-form prose and the
// round-1 position field is a (sometimes long) sentence. Comparing them
// reliably is hard — substring checks miss when the model re-phrases the
// same position with extra words. Be conservative: extract the first
// significant capitalized noun from the round-1 position (the "answer"
// token like Rust / Go / Framework) and check whether THAT noun appears as
// the FIRST mentioned option in the first opinion. If both first opinions
// and round-1 lead with the same noun, no change.
//
// Round 2+: structured position vs structured position, normalized.
function changedFrom(mid: string, roundIdx: number) {
  const cur = props.rounds[roundIdx]
  const curC = cur.contributions.find(x => x.member_id === mid)
  if (!curC) return false
  const curPos = (curC.position || '').trim()
  if (!curPos) return false

  if (roundIdx === 0) {
    const op = props.firstOpinions.find(o => o.member_id === mid)
    if (!op) return false
    // Preferred path: structured first opinion has an exact `position` —
    // compare normalized strings directly. No regex guessing.
    const v2 = parseStructuredOpinion(op.content || '')
    if (v2) {
      return v2.position.trim().toLowerCase() !== curPos.toLowerCase()
    }
    // Legacy path (old sessions or unparseable content): fall back to the
    // first-content-bearing-noun heuristic so the badge isn't useless on
    // pre-structured sessions.
    const opFormatted = formatFirstOpinion(op.content || '')
                          .replace(/^\s*position:\s*/i, '')
    const opAnswer = firstAnswerNoun(opFormatted)
    const curAnswer = firstAnswerNoun(curPos.replace(/^\s*position:\s*/i, ''))
    if (!opAnswer || !curAnswer) return false
    return opAnswer !== curAnswer
  }

  const prevC = props.rounds[roundIdx - 1]?.contributions?.find(x => x.member_id === mid)
  if (!prevC) return false
  const prevPos = (prevC.position || '').trim().toLowerCase()
  return curPos.toLowerCase() !== prevPos
}

function truncate(s: string, n = 140) {
  s = toPlainText(s)
  return s.length > n ? s.slice(0, n) + '…' : s
}

// Pull the first content-bearing capitalized noun from a string, skipping
// sentence-starter pronouns / articles / connectives that would otherwise
// false-positive (e.g. "I would argue that Rust..." → "Rust", not "I").
// Used by changedFrom to detect round-0→round-1 position pivots reliably.
const STOPSTART = new Set([
  'i', 'id', 'ive', 'im', 'we', 'after', 'before', 'when', 'while', 'the',
  'a', 'an', 'both', 'either', 'this', 'that', 'these', 'those', 'my',
  'our', 'your', 'their', 'his', 'her', 'its', 'it', 'is', 'are', 'was',
  'were', 'be', 'been', 'being', 'have', 'has', 'had', 'do', 'does', 'did',
  'will', 'would', 'should', 'could', 'may', 'might', 'must', 'shall',
  'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'from', 'as', 'or',
  'and', 'but', 'so', 'if', 'because', 'although', 'though', 'since',
  'considering', 'given', 'overall', 'first', 'second', 'third', 'finally',
  'position', 'reasoning', 'answer', 'choice', 'option', 'best',
])
function firstAnswerNoun(s: string) {
  if (!s) return null
  const re = /[A-Z][A-Za-z0-9.+_-]{1,40}/g
  let m
  while ((m = re.exec(s)) !== null) {
    if (!STOPSTART.has(m[0].toLowerCase())) return m[0].toLowerCase()
  }
  return null
}

function voteTooltip(vote: string) {
  return vote === 'agree'
    ? 'Endorsed the emerging consensus this round'
    : 'Rejected the emerging consensus this round'
}
</script>

<template>
  <section v-if="rounds.length > 0 || firstOpinions.length > 0" class="trajectory">
    <p class="meta">
      How each member's position evolved across rounds. Cells marked
      <span class="legend-changed">changed</span> indicate the member shifted
      position vs the previous round. Click any cell to read the full text.
    </p>

    <div
      ref="gridEl"
      class="trajectory-grid"
      :class="{ 'more-right': moreRight }"
      :style="{ '--cols': rounds.length + 1 }"
      @scroll.passive="updateMore"
    >
      <div class="cell head sticky">Member</div>
      <div class="cell head">First opinion</div>
      <div v-for="r in rounds" :key="r.index" class="cell head">Round {{ r.index }}</div>

      <template v-for="row in grid" :key="row.mid">
        <div class="cell row-head sticky">
          <code>{{ memberIdToModel[row.mid] }}</code>
        </div>
        <div
          class="cell first-op clickable"
          @click="openModal(
            `${memberIdToModel[row.mid]} — First opinion`,
            firstOpinionFor(row.mid),
            { real_model: memberIdToModel[row.mid] }
          )"
        >
          <p>{{ truncate(firstOpinionFor(row.mid), 220) }}</p>
          <p v-if="firstOpinionFor(row.mid).length > 220" class="expand-hint">Click to read full</p>
        </div>
        <div
          v-for="col in row.cells"
          :key="col.r.index"
          class="cell clickable"
          :class="{ changed: col.changed }"
          @click="col.cell && openModal(
            `${memberIdToModel[row.mid]} — Round ${col.r.index}`,
            col.cell.free_text || col.cell.position,
            {
              vote: col.cell.vote,
              confidence: col.cell.confidence,
              real_model: memberIdToModel[row.mid],
            }
          )"
        >
          <template v-if="col.cell">
            <div class="cell-meta">
              <span
                class="badge"
                :class="`vote-${col.cell.vote}`"
                :title="voteTooltip(col.cell.vote)"
              >{{ col.cell.vote }}</span>
              <span class="badge confidence">conf {{ col.cell.confidence }}</span>
              <span
                v-if="col.changed"
                class="badge changed-tag"
                title="Position changed compared to the previous round"
              >changed</span>
              <span
                v-if="col.cell.mismatch === 'agree-but-minority'"
                class="badge mismatch"
                title="This member voted agree (endorsed the room) — but the objective majority landed on a different position."
              >agree, but in minority</span>
              <span
                v-if="col.cell.mismatch === 'disagree-but-majority'"
                class="badge mismatch"
                title="This member voted disagree — yet the objective majority shared their position. Often a sign the model misread the consensus."
              >disagree, but in majority</span>
            </div>
            <p class="position">{{ truncate(col.cell.position, 180) }}</p>
            <div
              v-if="col.cell.respondingTo.length > 0"
              class="responding-to-mini"
              :class="`polarity-${col.cell.vote}`"
            >
              <strong>{{ col.cell.respondingLabel }}:</strong>
              <span v-for="m in col.cell.respondingTo" :key="m" class="member-chip">{{ m }}</span>
            </div>
            <p v-if="col.cell.dissent" class="dissent">
              <strong>Reasoning:</strong> {{ truncate(col.cell.dissent, 140) }}
            </p>
            <p v-if="col.cell.citations.length > 0" class="cites">
              <strong>Peer arguments addressed:</strong>
              <span v-for="(c, i) in col.cell.citations" :key="i" class="cite-chip">
                {{ truncate(c, 80) }}
              </span>
            </p>
          </template>
          <p v-else class="meta">(no contribution)</p>
        </div>
      </template>
    </div>

  </section>

  <TextModal
    v-if="modal"
    :title="modal.title"
    :content="modal.content"
    :meta="modal.meta"
    @close="closeModal"
  />
</template>

<style scoped>
.trajectory {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 1.25rem 1.5rem;
  margin: 1rem 0;
  box-shadow: var(--shadow-sm);
}

.meta { color: var(--text-muted); font-size: var(--fs-sm); margin: 0.25rem 0 1rem; }

.trajectory-grid.more-right {
  mask-image: linear-gradient(to right, #000 calc(100% - 3rem), transparent);
}
.trajectory-grid {
  display: grid;
  grid-template-columns: max-content repeat(var(--cols), minmax(220px, 1fr));
  gap: 1px;
  background: var(--border);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow-x: auto;
}

.cell {
  background: var(--surface);
  padding: 0.7rem 0.85rem;
  font-size: var(--fs-sm);
  line-height: 1.45;
  min-width: 0;
}

.cell.head, .cell.row-head {
  background: var(--surface-2);
  font-weight: 600;
  font-size: var(--fs-xs);
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--text-muted);
}

.cell.row-head { text-transform: none; letter-spacing: 0; }
.cell.row-head code { background: transparent; padding: 0; font-weight: 700; color: var(--text); font-size: var(--fs-sm); }

.cell.sticky { position: sticky; left: 0; z-index: 1; }

.cell.changed { background: var(--warning-soft); }

.cell.clickable {
  cursor: pointer;
  transition: background-color 0.1s ease;
}
.cell.clickable:hover {
  background: var(--surface-2);
}
.cell.changed.clickable:hover {
  background: var(--warning-soft);
  filter: brightness(1.08);
}

.expand-hint {
  font-size: var(--fs-xs);
  color: var(--primary);
  margin: 0.35rem 0 0;
  font-style: normal;
}

.role {
  background: var(--primary-soft);
  color: var(--primary);
  padding: 0.05rem 0.55rem;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  text-transform: lowercase;
  margin-left: 0.5rem;
  display: inline-flex;
  align-items: center;
}

.legend-changed {
  display: inline-block;
  background: var(--warning);
  color: var(--on-warning);
  font-size: var(--fs-xs);
  font-weight: 600;
  padding: 0.05rem 0.45rem;
  border-radius: var(--radius-pill);
  text-transform: lowercase;
}

.cell-meta {
  display: flex;
  gap: 0.4rem;
  margin-bottom: 0.35rem;
  flex-wrap: wrap;
}

.badge {
  display: inline-flex;
  padding: 0.1rem 0.45rem;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  text-transform: lowercase;
}
.vote-agree { background: var(--success-soft); color: var(--success); }
.vote-disagree { background: var(--danger-soft); color: var(--danger); }
.confidence { background: var(--surface-3); color: var(--text-muted); }
.changed-tag { background: var(--warning); color: var(--on-warning); }
.mismatch {
  background: var(--warning-soft);
  color: var(--warning);
  border: 1px solid var(--warning);
  text-transform: none;
  font-weight: 600;
  font-size: var(--fs-xs);
  cursor: help;
}

.position { margin: 0; color: var(--text); }

.responding-to-mini {
  margin: 0.45rem 0 0;
  padding: 0.35rem 0.55rem;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  font-size: var(--fs-xs);
  display: flex;
  align-items: center;
  gap: 0.35rem;
  flex-wrap: wrap;
}
.responding-to-mini strong {
  font-size: var(--fs-xs);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}
.responding-to-mini.polarity-agree {
  background: var(--success-soft);
  border-color: var(--success);
}
.responding-to-mini.polarity-agree strong { color: var(--success); }
.responding-to-mini.polarity-disagree {
  background: var(--danger-soft);
  border-color: var(--danger);
}
.responding-to-mini.polarity-disagree strong { color: var(--danger); }
.responding-to-mini .member-chip {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  padding: 0.05rem 0.5rem;
  font-family: "SF Mono", Monaco, monospace;
  font-size: var(--fs-xs);
  font-weight: 600;
}

.dissent, .cites { margin: 0.5rem 0 0; font-size: var(--fs-sm); color: var(--text-muted); }
.dissent strong, .cites strong { color: var(--text); }

.cite-chip {
  display: inline-block;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 0.1rem 0.45rem;
  margin-left: 0.3rem;
  font-size: var(--fs-xs);
}

.first-op { color: var(--text-muted); font-style: italic; }
.first-op p { margin: 0; }
</style>
