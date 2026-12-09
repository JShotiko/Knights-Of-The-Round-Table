<script setup>
import { computed } from 'vue'
import { resolveLabels, extractCitedModels } from './labelResolver.ts'
import { stripJsonBlock } from './firstOpinionStructured.ts'
import { renderMarkdown } from '../../markdown'

const props = defineProps({
  contribution: { type: Object, required: true },
  showRealNames: Boolean,
  // Optional — when provided, citations and dissent_reason get
  // "Member A" / "A's" rewritten to the real model name.
  labelMap: { type: Object, default: () => ({}) },
  memberIdToModel: { type: Object, default: () => ({}) },
})

const resolvedDissent = computed(() =>
  resolveLabels(props.contribution.dissent_reason || '', props.labelMap, props.memberIdToModel)
)
const resolvedCitations = computed(() =>
  (props.contribution.citations || []).map(c =>
    resolveLabels(c, props.labelMap, props.memberIdToModel)
  )
)
// The ```json block duplicates position/dissent/citations shown above.
const freeTextHtml = computed(() => {
  const prose = stripJsonBlock(props.contribution.free_text || '')
  return prose ? renderMarkdown(resolveLabels(prose, props.labelMap, props.memberIdToModel)) : ''
})

// Which OTHER members this contribution responds to. Pulled from the
// resolved dissent + citations + free_text so the user can see at a glance
// which peers' arguments this position is engaging with.
const respondingTo = computed(() => {
  const texts = [
    resolvedDissent.value,
    ...resolvedCitations.value,
    resolveLabels(props.contribution.free_text || '', props.labelMap, props.memberIdToModel),
  ]
  // memberIdToModel now carries display names (model + role suffix), so use
  // the display name for self too — otherwise self isn't excluded from the
  // citation chips when another member shares the same raw model.
  const selfDisplay = props.memberIdToModel[props.contribution.member_id] || props.contribution.real_model
  return extractCitedModels(texts, props.memberIdToModel, selfDisplay)
})

// Label depending on vote polarity:
//   agree    → "Aligned with"   (the peers whose arguments this contribution endorses)
//   disagree → "Pushing back on" (the peers this contribution is rebutting)
// The proxy isn't perfect — a contribution can cite a peer to AGREE with one of their points
// while voting disagree overall — but it matches the common case and is more useful than nothing.
const respondingLabel = computed(() =>
  props.contribution.vote === 'agree' ? 'Aligned with' : 'Pushing back on'
)

function voteTooltip(vote) {
  return vote === 'agree'
    ? 'Endorsed the emerging consensus (thought the room was landing on the right answer)'
    : 'Rejected the emerging consensus (thought the room was missing it)'
}

// Mismatch between SUBJECTIVE vote and OBJECTIVE majority. When both align,
// no badge — that's the boring/expected case. The interesting cases:
//   vote=agree     + in_majority=false → "voted agree but in minority"
//   vote=disagree  + in_majority=true  → "voted disagree but in majority"
const mismatchLabel = computed(() => {
  const c = props.contribution
  if (c.in_majority == null) return null
  if (c.vote === 'agree' && !c.in_majority) {
    return {
      text: 'voted agree, but in minority',
      tooltip:
        'This member voted agree (endorsed the room) — but the objective majority of members landed on a different position.',
    }
  }
  if (c.vote === 'disagree' && c.in_majority) {
    return {
      text: 'voted disagree, but in majority',
      tooltip:
        'This member voted disagree (rejected the room) — even though the objective majority of members shared their position. Often a sign the model misread the consensus or is bound by an adversarial role (e.g. devil\'s advocate).',
    }
  }
  return null
})
</script>

<template>
  <div class="contribution">
    <div class="contrib-meta">
      <span
        class="badge"
        :class="`vote-${contribution.vote}`"
        :title="voteTooltip(contribution.vote)"
      >{{ contribution.vote }}</span>
      <span class="badge confidence">conf {{ contribution.confidence }}</span>
      <span v-if="showRealNames" class="badge real-model">{{ memberIdToModel[contribution.member_id] || contribution.real_model }}</span>
      <span
        v-if="mismatchLabel"
        class="badge mismatch"
        :title="mismatchLabel.tooltip"
      >{{ mismatchLabel.text }}</span>
    </div>

    <div v-if="respondingTo.length > 0" class="responding-to" :class="`polarity-${contribution.vote}`">
      <strong>{{ respondingLabel }}:</strong>
      <span v-for="m in respondingTo" :key="m" class="member-chip">{{ m }}</span>
    </div>

    <div v-if="contribution.position" class="contrib-position">
      <strong>Position:</strong> {{ contribution.position }}
    </div>

    <div v-if="resolvedDissent" class="contrib-dissent" :class="{ 'is-dissent': contribution.vote !== 'agree' }">
      <strong>{{ contribution.vote === 'agree' ? 'Reasoning:' : 'Dissent:' }}</strong> {{ resolvedDissent }}
    </div>

    <div v-if="resolvedCitations.length > 0" class="contrib-citations">
      <strong>Citations:</strong>
      <ul>
        <li v-for="(cit, i) in resolvedCitations" :key="i">{{ cit }}</li>
      </ul>
    </div>

    <div v-if="freeTextHtml" class="contrib-text md" v-html="freeTextHtml"></div>
  </div>
</template>

<style scoped>
.contribution { padding: 1rem 0 0.25rem; }

.contrib-meta { display: flex; gap: 0.5rem; margin-bottom: 0.75rem; flex-wrap: wrap; }

.badge {
  display: inline-flex;
  align-items: center;
  padding: 0.2rem 0.6rem;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  letter-spacing: 0.01em;
  text-transform: lowercase;
}

.vote-agree { background: var(--success-soft); color: var(--success); }
.vote-disagree { background: var(--danger-soft); color: var(--danger); }
.confidence { background: var(--surface-3); color: var(--text-muted); border: 1px solid var(--border); }
.real-model {
  background: var(--primary-soft);
  color: var(--primary);
  font-family: "SF Mono", Monaco, monospace;
}
.mismatch {
  background: var(--warning-soft);
  color: var(--warning);
  border: 1px solid var(--warning);
  text-transform: none;
  font-weight: 600;
  font-size: var(--fs-xs);
  cursor: help;
}

.responding-to {
  margin: 0.5rem 0 0.75rem;
  padding: 0.55rem 0.75rem;
  border-radius: var(--radius);
  border: 1px solid var(--border);
  background: var(--surface-2);
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex-wrap: wrap;
  font-size: var(--fs-sm);
}
.responding-to.polarity-agree {
  background: var(--success-soft);
  border-color: var(--success);
}
.responding-to.polarity-disagree {
  background: var(--danger-soft);
  border-color: var(--danger);
}
.responding-to strong {
  font-size: var(--fs-xs);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}
.responding-to.polarity-agree strong { color: var(--success); }
.responding-to.polarity-disagree strong { color: var(--danger); }
.member-chip {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  padding: 0.15rem 0.65rem;
  font-family: "SF Mono", Monaco, monospace;
  font-size: var(--fs-xs);
  color: var(--text);
  font-weight: 600;
}

.contrib-position, .contrib-dissent {
  margin: 0.5rem 0;
  padding: 0.5rem 0.75rem;
  background: var(--surface-2);
  border-left: 3px solid var(--border-strong);
  border-radius: 0 var(--radius) var(--radius) 0;
  font-size: var(--fs-sm);
}

.contrib-position { border-left-color: var(--primary); }
.contrib-dissent.is-dissent { border-left-color: var(--danger); }

.contrib-citations { margin: 0.5rem 0; font-size: var(--fs-sm); }
.contrib-citations ul { margin: 0.3rem 0 0; padding-left: 1.4rem; }

.contrib-text {
  background: var(--surface-2);
  padding: 0.85rem 1rem;
  border-radius: var(--radius);
  font-size: var(--fs-base);
  line-height: 1.6;
  border: 1px solid var(--border);
}
</style>
