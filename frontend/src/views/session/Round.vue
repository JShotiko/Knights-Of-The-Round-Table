<script setup>
import { ref, computed } from 'vue'
import Contribution from './Contribution.vue'
import { onTablistKeydown } from '../../tabs'

const props = defineProps({
  round: { type: Object, required: true },
  showRealNames: Boolean,
  memberIdToModel: { type: Object, default: () => ({}) },
})

const activeMemberId = ref(props.round.contributions[0]?.member_id || null)
const active = computed(() =>
  props.round.contributions.find(c => c.member_id === activeMemberId.value) ||
  props.round.contributions[0]
)
</script>

<template>
  <section class="round">

    <div v-if="round.majority_position" class="majority-callout" :class="{ clear: round.majority_clear }">
      <strong>{{ round.majority_clear ? 'Majority' : 'Plurality' }}:</strong>
      {{ round.majority_count }}/{{ round.majority_total }} members held
      <em>{{ round.majority_position }}</em>
      <span v-if="!round.majority_clear" class="meta"> — no clear majority (≤ half).</span>
    </div>

    <div
      class="tabs"
      role="tablist"
      :aria-label="`Round ${round.index} contributions`"
      @keydown="onTablistKeydown($event, round.contributions.map(c => c.member_id), activeMemberId, id => activeMemberId = id)"
    >
      <button
        v-for="c in round.contributions"
        :key="c.member_id"
        type="button"
        class="tab"
        role="tab"
        :aria-selected="c.member_id === activeMemberId"
        :tabindex="c.member_id === activeMemberId ? 0 : -1"
        :class="{ active: c.member_id === activeMemberId }"
        @click="activeMemberId = c.member_id"
      >
        <span v-if="showRealNames">{{ memberIdToModel[c.member_id] || c.real_model }}</span>
        <span v-else>Member {{ c.label }}</span>
      </button>
    </div>
    <Contribution
      v-if="active"
      role="tabpanel"
      :contribution="active"
      :show-real-names="showRealNames"
      :label-map="round.label_map"
      :member-id-to-model="memberIdToModel"
    />
  </section>
</template>

<style scoped>
.majority-callout {
  border-left: 3px solid var(--text-muted);
  padding: 0.5rem 0.85rem;
  border-radius: 0 var(--radius) var(--radius) 0;
  font-size: var(--fs-sm);
  margin: 0 0 0.75rem;
  color: var(--text);
}
.majority-callout.clear { border-left-color: var(--success); }
.majority-callout em { font-style: normal; font-weight: 600; }
.majority-callout .meta { color: var(--text-muted); }

.tabs {
  display: flex;
  gap: 0;
  border-bottom: 1px solid var(--border);
}

.tab {
  padding: 0.55rem 1.1rem;
  border: none;
  background: transparent;
  color: var(--text-muted);
  font-size: var(--fs-sm);
  font-weight: 500;
  cursor: pointer;
  border-radius: 0;
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
  transition: color 0.15s ease, border-color 0.15s ease;
}

.tab:hover { color: var(--text); background: transparent; }
.tab.active { color: var(--primary); border-bottom-color: var(--primary); font-weight: 600; }
</style>
