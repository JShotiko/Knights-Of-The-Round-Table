<script setup>
import { computed } from 'vue'
import { useSessionStore } from '../../stores/session'
import { api } from '../../api'

const store = useSessionStore()
const visible = computed(() => store.memoryCandidates.length > 0)

async function save(c) {
  try {
    await api.saveMemoryCandidate(c.id)
    store.dismissCandidate(c.id, 'saved')
  } catch (e) {
    store.dismissCandidate(c.id, 'discarded')
  }
}

async function discard(c) {
  try {
    await api.discardMemoryCandidate(c.id)
    store.dismissCandidate(c.id, 'discarded')
  } catch (e) {
    store.dismissCandidate(c.id, 'discarded')
  }
}
</script>

<template>
  <transition name="toast">
    <div v-if="visible" class="memory-toast">
      <h4>Save these as memory?</h4>
      <p class="meta">Auto-suggested by the chair after this session.</p>
      <ul>
        <li v-for="c in store.memoryCandidates" :key="c.id" :class="{ done: c.status !== 'pending' }">
          <code>{{ c.content }}</code>
          <span v-if="c.status === 'pending'" class="actions">
            <button @click="save(c)">Save</button>
            <button @click="discard(c)">Discard</button>
          </span>
          <span v-else-if="c.status === 'saved'" class="resolved success">✓ saved</span>
          <span v-else class="resolved muted">discarded</span>
        </li>
      </ul>
    </div>
  </transition>
</template>

<style scoped>
.memory-toast {
  position: fixed;
  bottom: 1rem;
  right: 1rem;
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 1rem 1.1rem;
  width: 360px;
  z-index: 1000;
  box-shadow: var(--shadow-lg);
}

.memory-toast h4 {
  color: var(--text);
  text-transform: none;
  letter-spacing: 0;
  font-size: var(--fs-base);
  margin: 0 0 0.25rem;
}

.memory-toast > p.meta { margin: 0 0 0.75rem; }

.memory-toast ul { list-style: none; padding: 0; margin: 0; }

.memory-toast li {
  padding: 0.5rem 0;
  border-bottom: 1px solid var(--border);
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex-wrap: wrap;
  font-size: var(--fs-sm);
}

.memory-toast li:last-child { border-bottom: none; }
.memory-toast li.done { opacity: 0.6; }

.memory-toast code {
  background: transparent;
  padding: 0;
  flex: 1;
  min-width: 200px;
  font-family: -apple-system, BlinkMacSystemFont, sans-serif;
  font-size: var(--fs-sm);
  font-style: italic;
}

.actions { display: flex; gap: 0.4rem; }
.actions button { font-size: var(--fs-sm); padding: 0.25rem 0.6rem; }

.resolved { font-size: var(--fs-sm); }
.resolved.success { color: var(--success); }
.resolved.muted { color: var(--text-muted); }

.toast-enter-active, .toast-leave-active { transition: opacity 0.2s ease, transform 0.2s ease; }
.toast-enter-from, .toast-leave-to { opacity: 0; transform: translateY(8px); }
</style>
