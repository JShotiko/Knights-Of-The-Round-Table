<script setup>
import { onMounted, onBeforeUnmount } from 'vue'

const props = defineProps({
  title: { type: String, required: true },
  content: { type: String, default: '' },
  // Optional structured fields (vote, confidence, role) shown above the body.
  meta: { type: Object, default: null },
})
const emit = defineEmits(['close'])

function handleKey(e) {
  if (e.key === 'Escape') emit('close')
}

onMounted(() => {
  document.addEventListener('keydown', handleKey)
  document.body.style.overflow = 'hidden'  // prevent background scroll
})
onBeforeUnmount(() => {
  document.removeEventListener('keydown', handleKey)
  document.body.style.overflow = ''
})
</script>

<template>
  <div class="modal-backdrop" @click.self="emit('close')">
    <div class="modal" role="dialog" aria-modal="true">
      <header>
        <h3>{{ title }}</h3>
        <button type="button" class="close" @click="emit('close')" aria-label="Close">×</button>
      </header>

      <div v-if="meta" class="meta-row">
        <span v-if="meta.vote" class="badge" :class="`vote-${meta.vote}`">{{ meta.vote }}</span>
        <span v-if="meta.confidence !== undefined" class="badge confidence">
          conf {{ meta.confidence }}
        </span>
        <span v-if="meta.role && meta.role !== 'default'" class="badge role">
          {{ meta.role }}
        </span>
        <span v-if="meta.real_model" class="badge model">
          <code>{{ meta.real_model }}</code>
        </span>
      </div>

      <pre class="content">{{ content }}</pre>
    </div>
  </div>
</template>

<style scoped>
.modal-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.55);
  backdrop-filter: blur(2px);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
  padding: 2rem;
}

.modal {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  box-shadow: 0 10px 50px rgba(0, 0, 0, 0.5);
  max-width: 800px;
  width: 100%;
  max-height: 88vh;
  display: flex;
  flex-direction: column;
}

header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 1rem 1.25rem;
  border-bottom: 1px solid var(--border);
}
header h3 { margin: 0; font-size: var(--fs-base); }

.close {
  width: 2rem;
  height: 2rem;
  font-size: var(--fs-lg);
  line-height: 1;
  border: none;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
  border-radius: var(--radius-sm);
  transition: background-color 0.15s ease, color 0.15s ease;
}
.close:hover { background: var(--surface-2); color: var(--text); }

.meta-row {
  display: flex;
  gap: 0.5rem;
  padding: 0.75rem 1.25rem;
  background: var(--surface-2);
  border-bottom: 1px solid var(--border);
  flex-wrap: wrap;
}

.badge {
  display: inline-flex;
  align-items: center;
  padding: 0.15rem 0.6rem;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  text-transform: lowercase;
}
.vote-agree { background: var(--success-soft); color: var(--success); }
.vote-disagree { background: var(--danger-soft); color: var(--danger); }
.confidence { background: var(--surface-3); color: var(--text-muted); border: 1px solid var(--border); }
.role { background: var(--primary-soft); color: var(--primary); }
.model { background: var(--surface); border: 1px solid var(--border); color: var(--text); }
.model code { background: transparent; padding: 0; font-size: var(--fs-xs); }

.content {
  margin: 0;
  padding: 1.25rem 1.5rem;
  overflow-y: auto;
  white-space: pre-wrap;
  font-family: -apple-system, BlinkMacSystemFont, sans-serif;
  font-size: var(--fs-base);
  line-height: 1.6;
  color: var(--text);
}
</style>
