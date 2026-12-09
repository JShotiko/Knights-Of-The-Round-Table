<script setup>
import { ref, onMounted, onBeforeUnmount } from 'vue'

const open = ref(false)
const root = ref(null)

function onDocClick(e) {
  if (root.value && !root.value.contains(e.target)) {
    open.value = false
  }
}

onMounted(() => document.addEventListener('click', onDocClick))
onBeforeUnmount(() => document.removeEventListener('click', onDocClick))
</script>

<template>
  <span class="info" ref="root">
    <button type="button" class="info-btn" aria-label="More information" :aria-expanded="open" @click.stop="open = !open">?</button>
    <transition name="popover">
      <div v-if="open" class="info-popover">
        <slot />
      </div>
    </transition>
  </span>
</template>

<style scoped>
.info { display: inline-flex; align-items: center; position: relative; margin-left: 0.4rem; vertical-align: middle; }

.info-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 1.1rem;
  height: 1.1rem;
  padding: 0;
  border-radius: 50%;
  border: 1px solid var(--border-strong);
  background: var(--surface-2);
  color: var(--text-muted);
  font-size: var(--fs-xs);
  font-weight: 700;
  font-family: inherit;
  cursor: pointer;
  line-height: 1;
  position: relative;
}
/* The circle stays small; the tap area is ~34px so it works under a thumb. */
.info-btn::after { content: ''; position: absolute; inset: -0.6rem; }

.info-btn:hover {
  background: var(--primary-soft);
  border-color: var(--primary);
  color: var(--primary);
}

.info-popover {
  position: absolute;
  top: calc(100% + 6px);
  left: 50%;
  transform: translateX(-50%);
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 0.75rem 0.85rem;
  font-size: var(--fs-sm);
  font-weight: 400;
  line-height: 1.5;
  box-shadow: var(--shadow-lg);
  width: 280px;
  z-index: 50;
  text-transform: none;
  letter-spacing: normal;
}

.info-popover::before {
  content: '';
  position: absolute;
  top: -6px;
  left: 50%;
  transform: translateX(-50%) rotate(45deg);
  width: 10px;
  height: 10px;
  background: var(--surface);
  border-left: 1px solid var(--border);
  border-top: 1px solid var(--border);
}

.popover-enter-active, .popover-leave-active { transition: opacity 0.15s ease, transform 0.15s ease; }
.popover-enter-from, .popover-leave-to { opacity: 0; transform: translateX(-50%) translateY(-4px); }

@media (max-width: 720px) {
  .info-popover { width: min(280px, 90vw); left: 0; transform: none; }
  .info-popover::before { left: 1.2rem; transform: rotate(45deg); }
}
</style>
