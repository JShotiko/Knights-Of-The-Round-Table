<script setup>
import { ref, watch } from 'vue'

const props = defineProps({
  title: { type: String, required: true },
  // Optional summary text shown next to the title when collapsed (e.g. "5
  // contributions"). Pure cosmetic.
  badge: { type: String, default: '' },
  // External force — if set, sync the local open state to it. Used by the
  // "Expand all / Collapse all" toggle in SessionDetailView.
  forceOpen: { type: [Boolean, null], default: null },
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
    <h3 class="heading">
      <!-- A real button so the section opens from the keyboard and screen
           readers announce its state. -->
      <button type="button" class="toggle" :aria-expanded="open" @click="toggle">
        <span class="chevron" aria-hidden="true">▸</span>
        <span class="title">{{ title }}</span>
        <span v-if="badge" class="badge">{{ badge }}</span>
      </button>
    </h3>
    <div v-show="open" class="body">
      <slot />
    </div>
  </section>
</template>

<style scoped>
.collapsible {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  margin: 1rem 0;
  /* The global `section` rule pads every section; here the toggle and body
     carry their own padding, so a collapsed bar is one line tall. */
  padding: 0;
  box-shadow: var(--shadow-sm);
  overflow: hidden;
}

.heading { margin: 0; font-size: var(--fs-md); }

.toggle {
  display: flex;
  align-items: center;
  gap: 0.6rem;
  width: 100%;
  padding: 0.85rem 1.25rem;
  border: 0;
  border-radius: 0;
  background: var(--surface);
  color: var(--text);
  font: inherit;
  font-weight: 600;
  text-align: left;
  box-shadow: none;
}
.toggle:hover { background: var(--surface-2); }
.toggle:focus-visible { outline: none; box-shadow: inset var(--focus-ring); }

.collapsible.open .toggle { border-bottom: 1px solid var(--border); }

.chevron {
  font-size: var(--fs-sm);
  color: var(--text-muted);
  width: 1rem;
  display: inline-block;
  transition: transform 0.15s ease;
}
.collapsible.open .chevron { transform: rotate(90deg); }

.title { flex: 1; min-width: 0; }

.badge {
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  padding: 0.15rem 0.6rem;
  font-size: var(--fs-xs);
  color: var(--text-muted);
  font-weight: 600;
}

.body { padding: 1.25rem 1.5rem; }

@media (max-width: 600px) {
  .toggle { padding: 0.85rem 1rem; }
  .body { padding: 1rem; }
}
</style>
