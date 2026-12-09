<script setup>
import { computed } from 'vue'

const props = defineProps({
  // Live state — populated while the pre-pass is running.
  running: { type: Boolean, default: false },
  visionModel: { type: [String, null], default: null },
  imageSources: { type: Array, default: () => [] },        // string[]
  finishedSources: { type: Set, default: () => new Set() },
  liveSummaries: { type: Object, default: () => ({}) },    // { source: summary }
  // Persisted state — populated after the session is loaded via the API.
  summaries: { type: Array, default: () => [] },           // VisionSummary[]
})

// Show the panel when either (a) the pre-pass is currently running, or (b)
// there are persisted summaries to display. Otherwise the panel is hidden
// entirely so sessions without images stay uncluttered.
const shouldShow = computed(
  () => props.running || (props.summaries && props.summaries.length > 0)
       || Object.keys(props.liveSummaries).length > 0,
)

// Render rows: prefer persisted summaries when available; fall back to live
// stream state during the pre-pass.
const rows = computed(() => {
  if (props.summaries && props.summaries.length > 0) {
    return props.summaries.map(s => ({
      source: s.source,
      summary: s.summary,
      model: s.real_model,
      status: 'done',
    }))
  }
  return props.imageSources.map(src => {
    const summary = props.liveSummaries[src] || ''
    let status = 'pending'
    if (props.finishedSources.has(src)) status = 'done'
    else if (summary) status = 'streaming'
    return { source: src, summary, model: props.visionModel, status }
  })
})

const progressLabel = computed(() => {
  const total = props.imageSources.length
  if (total === 0) return ''
  const done = props.finishedSources.size
  return `${done}/${total} described`
})
</script>

<template>
  <section v-if="shouldShow" class="vision-panel">
    <header>
      <h4>
        Vision summary
        <span v-if="running" class="badge live">live</span>
      </h4>
      <span v-if="visionModel" class="meta">
        via <code>{{ visionModel }}</code>
        <span v-if="running"> · {{ progressLabel }}</span>
      </span>
    </header>
    <details v-for="(r, i) in rows" :key="r.source" :open="i === 0 || running" class="image-row">
      <summary>
        <span class="status-dot" :class="`status-${r.status}`" />
        <span class="source">{{ r.source }}</span>
        <span v-if="r.status === 'pending'" class="hint">waiting…</span>
        <span v-else-if="r.status === 'streaming'" class="hint">describing…</span>
        <span v-else-if="r.status === 'done'" class="hint">✓</span>
      </summary>
      <p v-if="r.summary" class="summary-text">{{ r.summary }}</p>
      <p v-else class="meta">Waiting for the vision model…</p>
    </details>
  </section>
</template>

<style scoped>
.vision-panel {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 1rem 1.25rem;
  margin: 1rem 0;
  box-shadow: var(--shadow-sm);
}
.vision-panel header {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 1rem;
  margin-bottom: 0.6rem;
}
.vision-panel h4 { margin: 0; display: inline-flex; gap: 0.5rem; align-items: center; }

.badge.live {
  background: var(--primary-soft); color: var(--primary);
  padding: 0.05rem 0.45rem; border-radius: var(--radius-pill);
  font-size: var(--fs-xs); font-weight: 600; text-transform: uppercase;
  letter-spacing: 0.06em;
  animation: pulse 1.4s ease-in-out infinite;
}
@keyframes pulse { 50% { opacity: 0.55; } }

.meta { color: var(--text-muted); font-size: var(--fs-sm); }
.meta code { background: transparent; padding: 0; font-size: var(--fs-sm); }

.image-row {
  border-top: 1px solid var(--border);
  padding: 0.55rem 0;
}
.image-row:first-of-type { border-top: none; padding-top: 0.3rem; }
.image-row summary {
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: 0.55rem;
  font-size: var(--fs-sm);
  list-style: none;
}
.image-row summary::-webkit-details-marker { display: none; }
.image-row .source { font-weight: 600; color: var(--text); }
.image-row .hint { color: var(--text-muted); font-size: var(--fs-xs); }

.status-dot {
  width: 8px; height: 8px; border-radius: 50%;
  background: var(--surface-3);
  flex-shrink: 0;
}
.status-dot.status-pending { background: var(--surface-3); }
.status-dot.status-streaming {
  background: var(--primary);
  animation: pulse 1.2s ease-in-out infinite;
}
.status-dot.status-done { background: var(--success); }

.summary-text {
  margin: 0.55rem 0 0;
  padding: 0.65rem 0.85rem;
  background: var(--surface-2);
  border-radius: var(--radius);
  font-size: var(--fs-sm);
  line-height: 1.55;
  white-space: pre-wrap;
  color: var(--text);
}
</style>
