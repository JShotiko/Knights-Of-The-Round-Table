<script setup>
import { renderMarkdown } from '../../markdown'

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

    <div v-if="synthesis" class="synthesis-content md" v-html="renderMarkdown(synthesis.content)"></div>
    <div v-else-if="liveStream" class="synthesis-content md live" v-html="renderMarkdown(liveStream)"></div>

    <div v-if="synthesis && synthesis.dissent_summary" class="minority-view">
      <h4>Minority view</h4>
      <div class="minority-content md" v-html="renderMarkdown(synthesis.dissent_summary)"></div>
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
  border: 1px solid var(--border);
  border-radius: 8px;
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
.minority-content {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  font-size: 0.95rem;
  padding: 1rem 1.25rem;
}
</style>
