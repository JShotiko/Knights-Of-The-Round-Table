<script setup>
defineProps({
  synthesis: { type: Object, default: null },
  liveStream: { type: String, default: '' },
  stopReason: { type: String, default: '' },
})
</script>

<template>
  <section v-if="synthesis || liveStream" class="synthesis">
    <h3>
      <span v-if="stopReason === 'consensus'">Consensus</span>
      <span v-else-if="!synthesis">Synthesis (in progress)</span>
      <span v-else>Synthesis ({{ stopReason || 'no consensus' }})</span>
    </h3>

    <pre v-if="synthesis" class="synthesis-content">{{ synthesis.content }}</pre>
    <pre v-else-if="liveStream" class="synthesis-content live">{{ liveStream }}</pre>

    <div v-if="synthesis && synthesis.dissent_summary" class="minority-view">
      <h4>Minority view</h4>
      <pre>{{ synthesis.dissent_summary }}</pre>
    </div>

    <p v-if="synthesis" class="meta">
      Chair: <code>{{ synthesis.chair_model }}</code> ·
      {{ synthesis.tokens_in }} in / {{ synthesis.tokens_out }} out ·
      ${{ synthesis.cost_usd.toFixed(4) }}
    </p>
  </section>
</template>

<style scoped>
.synthesis {
  background: linear-gradient(135deg, var(--primary-soft) 0%, var(--surface-2) 100%);
  border: 1px solid var(--primary-soft);
  border-radius: 12px;
  padding: 1.5rem 1.75rem;
  margin: 1.5rem 0;
  box-shadow: var(--shadow);
}

.synthesis h3 { color: var(--primary); font-size: 1.2rem; margin: 0 0 1rem; }

.synthesis-content {
  background: var(--surface);
  white-space: pre-wrap;
  font-family: -apple-system, BlinkMacSystemFont, sans-serif;
  font-size: 0.95rem;
  line-height: 1.6;
  padding: 1rem 1.25rem;
}

.synthesis-content.live::after {
  content: '▌';
  display: inline-block;
  margin-left: 0.2rem;
  color: var(--accent);
  animation: blink 1s steps(1) infinite;
}

@keyframes blink { 50% { opacity: 0; } }

.minority-view { margin-top: 1.25rem; padding-top: 1.25rem; border-top: 1px solid var(--border); }
.minority-view h4 { color: var(--danger); margin-bottom: 0.5rem; text-transform: none; letter-spacing: 0; font-size: 1rem; }
.minority-view pre {
  background: var(--surface);
  white-space: pre-wrap;
  font-family: -apple-system, BlinkMacSystemFont, sans-serif;
  font-size: 0.95rem;
  padding: 1rem 1.25rem;
}
</style>
