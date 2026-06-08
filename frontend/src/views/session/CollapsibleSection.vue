<script setup>
import { ref, watch } from 'vue'

const props = defineProps({
  title: { type: String, required: true },
  // Optional summary text shown next to the title when collapsed (e.g. "5
  // contributions"). Pure cosmetic.
  badge: { type: String, default: '' },
  // External force — if set, sync the local open state to it. Used by the
  // "Expand all / Collapse all" toggle in SessionDetailView.
  forceOpen: { type: Boolean, default: null },
  defaultOpen: { type: Boolean, default: true },
})

const open = ref(props.defaultOpen)

watch(() => props.forceOpen, (v) => {
  if (v !== null) open.value = v
})

function toggle() { open.value = !open.value }
</script>

<template>
  <section class="collapsible" :class="{ open }">
    <header @click="toggle">
      <span class="chevron">{{ open ? '▾' : '▸' }}</span>
      <h3>{{ title }}</h3>
      <span v-if="badge" class="badge">{{ badge }}</span>
    </header>
    <div v-show="open" class="body">
      <slot />
    </div>
  </section>
</template>

<style scoped>
.collapsible {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  margin: 1rem 0;
  box-shadow: var(--shadow-sm);
  overflow: hidden;
}

header {
  display: flex;
  align-items: center;
  gap: 0.6rem;
  padding: 0.85rem 1.25rem;
  cursor: pointer;
  user-select: none;
  background: var(--surface);
  transition: background-color 0.1s ease;
}

header:hover { background: var(--surface-2); }

.collapsible.open header { border-bottom: 1px solid var(--border); }

.chevron {
  font-size: 0.8rem;
  color: var(--text-muted);
  width: 1rem;
  display: inline-block;
}

header h3 {
  margin: 0;
  font-size: 1.05rem;
  flex: 1;
  min-width: 0;
}

header .badge {
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 0.15rem 0.6rem;
  font-size: 0.75rem;
  color: var(--text-muted);
  font-weight: 600;
}

.body { padding: 1.25rem 1.5rem; }
</style>
