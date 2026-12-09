<script setup>
import { ref, watch } from 'vue'
import { useSettingsStore } from '../../stores/settings'
import { api } from '../../api'
import InfoButton from '../../components/InfoButton.vue'

const store = useSettingsStore()

const memoryText = ref('')
const submitting = ref(false)
const saveStatus = ref(null)
const candidateStatus = ref({})  // {id: 'pending' | 'saving' | 'discarding' | 'saved' | 'discarded' | 'error'}

watch(() => store.data, (data) => {
  if (data?.memory_text !== undefined) memoryText.value = data.memory_text
}, { immediate: true })

async function save() {
  submitting.value = true
  saveStatus.value = null
  try {
    await api.saveMemoryText(memoryText.value)
    saveStatus.value = 'saved'
    setTimeout(() => { saveStatus.value = null }, 2000)
    await store.refresh()
  } catch (e) {
    saveStatus.value = `error: ${e.message}`
  } finally {
    submitting.value = false
  }
}

async function wipe() {
  if (!window.confirm('Wipe all memory? This clears every fact in memory.md. Cannot be undone.')) return
  submitting.value = true
  saveStatus.value = null
  try {
    await api.wipeMemory()
    memoryText.value = ''
    saveStatus.value = 'wiped'
    setTimeout(() => { saveStatus.value = null }, 2000)
    await store.refresh()
  } catch (e) {
    saveStatus.value = `error: ${e.message}`
  } finally {
    submitting.value = false
  }
}

async function saveCandidate(c) {
  candidateStatus.value[c.id] = 'saving'
  try {
    await api.saveMemoryCandidate(c.id)
    candidateStatus.value[c.id] = 'saved'
    await store.refresh()
  } catch (e) {
    candidateStatus.value[c.id] = `error: ${e.message}`
  }
}

async function discardCandidate(c) {
  candidateStatus.value[c.id] = 'discarding'
  try {
    await api.discardMemoryCandidate(c.id)
    candidateStatus.value[c.id] = 'discarded'
    await store.refresh()
  } catch (e) {
    candidateStatus.value[c.id] = `error: ${e.message}`
  }
}
</script>

<template>
  <h3>
    Memory
    <InfoButton>
      This text is injected into every council session's system prompt under
      "Persistent context about the user". One bullet per fact for clarity.
    </InfoButton>
  </h3>

  <p class="meta">
    Edit it like a notepad. Use one bullet per fact. Saved to <code>data/memory.md</code>.
  </p>

  <form @submit.prevent="save" class="memory-form">
    <textarea v-model="memoryText" rows="20" />
    <div class="actions">
      <button type="submit" :disabled="submitting">
        {{ submitting ? 'Saving...' : 'Save memory' }}
      </button>
      <button type="button" class="wipe-btn" :disabled="submitting" @click="wipe">
        Wipe all memory
      </button>
      <span v-if="saveStatus === 'saved'" class="saved-flash">✓ saved</span>
      <span v-else-if="saveStatus === 'wiped'" class="saved-flash">✓ wiped</span>
      <span v-else-if="saveStatus" class="save-error">{{ saveStatus }}</span>
    </div>
  </form>

  <section v-if="(store.data?.pending_candidates || []).length > 0" class="candidates">
    <h4>Pending candidates</h4>
    <p class="meta">
      Auto-suggested by the chair LLM after recent sessions. Save to append to
      <code>memory.md</code>; discard to forget.
    </p>
    <ul>
      <li v-for="c in store.data.pending_candidates" :key="c.id">
        <code>{{ c.content }}</code>
        <span class="cand-actions">
          <button
            type="button"
            :disabled="candidateStatus[c.id] && candidateStatus[c.id] !== 'pending'"
            @click="saveCandidate(c)"
          >Save</button>
          <button
            type="button"
            :disabled="candidateStatus[c.id] && candidateStatus[c.id] !== 'pending'"
            @click="discardCandidate(c)"
          >Discard</button>
          <span v-if="candidateStatus[c.id] === 'saved'" class="saved-flash">✓ saved</span>
          <span v-else-if="candidateStatus[c.id] === 'discarded'" class="meta">discarded</span>
          <span v-else-if="candidateStatus[c.id] && candidateStatus[c.id].startsWith('error')" class="save-error">
            {{ candidateStatus[c.id] }}
          </span>
        </span>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.memory-form textarea {
  font-family: "SF Mono", Monaco, "Roboto Mono", Consolas, monospace;
  font-size: var(--fs-sm);
  margin-bottom: 0.75rem;
}

.actions { display: flex; gap: 0.75rem; align-items: center; }
.saved-flash { color: var(--success); font-size: var(--fs-sm); }
.save-error { color: var(--danger); font-size: var(--fs-sm); }
.wipe-btn { background: var(--danger-soft); color: var(--danger); border-color: var(--danger-soft); }
.wipe-btn:hover:not(:disabled) { background: var(--danger); color: white; }

.candidates {
  margin-top: 2rem;
  padding-top: 1.5rem;
  border-top: 1px solid var(--border);
  background: transparent;
  border-bottom: none;
  border-left: none;
  border-right: none;
  border-radius: 0;
  box-shadow: none;
  padding-left: 0;
  padding-right: 0;
  padding-bottom: 0;
}

.candidates ul { list-style: none; padding: 0; }

.candidates li {
  padding: 0.75rem;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  margin-bottom: 0.5rem;
  background: var(--surface-2);
  display: flex;
  align-items: center;
  gap: 0.75rem;
  flex-wrap: wrap;
}

.candidates code { background: transparent; padding: 0; flex: 1; min-width: 200px; }

.cand-actions { display: flex; gap: 0.4rem; align-items: center; }
.cand-actions button { font-size: var(--fs-sm); padding: 0.3rem 0.7rem; }
</style>
