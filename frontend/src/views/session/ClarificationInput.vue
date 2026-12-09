<script setup>
import { ref } from 'vue'
import { api } from '../../api'

const props = defineProps({
  sessionId: { type: String, required: true },
  nextRound: { type: Number, required: true },
})

const text = ref('')
const submitting = ref(false)
const flash = ref(null)  // 'sent' | error string | null

async function submit() {
  if (!text.value.trim() || submitting.value) return
  submitting.value = true
  flash.value = null
  try {
    const r = await api.addClarification(props.sessionId, text.value.trim())
    text.value = ''
    flash.value = `sent — will apply to round ${r.round_index}`
    setTimeout(() => { flash.value = null }, 4000)
  } catch (e) {
    flash.value = `error: ${e.message}`
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <section class="clarif-input">
    <header>
      <strong>💬 Add clarification</strong>
      <span class="meta">— picked up by the council at the start of round {{ nextRound }}</span>
    </header>
    <form @submit.prevent="submit">
      <textarea
        v-model="text"
        rows="2"
        placeholder="e.g. I'm mostly going to use it for gaming."
        :disabled="submitting"
        @keydown.meta.enter="submit"
        @keydown.ctrl.enter="submit"
      />
      <div class="row">
        <button type="submit" :disabled="submitting || !text.trim()">
          {{ submitting ? 'Sending…' : 'Send (⌘+Enter)' }}
        </button>
        <span v-if="flash" class="flash" :class="{ ok: flash.startsWith('sent') }">
          {{ flash }}
        </span>
      </div>
    </form>
  </section>
</template>

<style scoped>
.clarif-input {
  background: var(--surface);
  border: 1px solid var(--primary-soft);
  border-radius: var(--radius-lg);
  padding: 0.85rem 1.1rem;
  margin: 1rem 0;
  box-shadow: var(--shadow-sm);
}
header { display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.5rem; }
header strong { color: var(--primary); font-size: var(--fs-base); }
.meta { color: var(--text-muted); font-size: var(--fs-sm); }
textarea {
  width: 100%;
  padding: 0.55rem 0.75rem;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius);
  background: var(--surface);
  color: var(--text);
  font-family: inherit;
  font-size: var(--fs-sm);
  resize: vertical;
  min-height: 60px;
}
textarea:focus { outline: none; border-color: var(--primary); box-shadow: var(--focus-ring); }
.row { display: flex; align-items: center; gap: 0.65rem; margin-top: 0.45rem; }
button {
  font-size: var(--fs-sm);
  padding: 0.4rem 0.85rem;
  border-radius: var(--radius-sm);
  background: var(--primary);
  color: var(--primary-on);
  border: none;
  cursor: pointer;
  font-family: inherit;
}
button:disabled { opacity: 0.5; cursor: not-allowed; }
button:hover:not(:disabled) { background: var(--primary-hover); }
.flash { font-size: var(--fs-sm); color: var(--danger); }
.flash.ok { color: var(--success); }
</style>
