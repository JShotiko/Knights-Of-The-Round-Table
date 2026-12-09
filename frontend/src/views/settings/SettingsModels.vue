<script setup>
import { ref } from 'vue'
import { useSettingsStore } from '../../stores/settings'
import { api } from '../../api'
import InfoButton from '../../components/InfoButton.vue'

const store = useSettingsStore()

const newModel = ref({ name: '', provider: 'anthropic', default_in_council: false })
const submitting = ref(false)
const formError = ref(null)

async function toggle(name) {
  await api.toggleModel(name)
  await store.refresh()
}

async function toggleVision(name) {
  await api.toggleVision(name)
  await store.refresh()
}

async function remove(name) {
  if (!confirm(`Delete model ${name}?`)) return
  await api.deleteModel(name)
  await store.refresh()
}

async function add() {
  formError.value = null
  if (!newModel.value.name.trim()) {
    formError.value = 'Name is required'
    return
  }
  submitting.value = true
  try {
    await api.addModel({
      name: newModel.value.name.trim(),
      provider: newModel.value.provider,
      default_in_council: newModel.value.default_in_council,
    })
    newModel.value = { name: '', provider: 'anthropic', default_in_council: false }
    await store.refresh()
  } catch (e) {
    formError.value = e.message
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <h3>
    Models
    <InfoButton>
      The LLM models available to councils. Each has a <strong>provider</strong> family which
      determines which API key is used. Disabled models are hidden from the New Council form.
      <strong>Default in council</strong> means the checkbox is pre-checked when you start a new session.
      <strong>Vision</strong> marks a model as able to process images — flip this on for vision-capable
      Ollama models like <code>llama3.2-vision:11b</code> so they receive uploaded images natively
      instead of just the text fallback.
    </InfoButton>
  </h3>

  <table class="models">
    <thead>
      <tr>
        <th>Name</th><th>Provider</th><th>Enabled</th><th>Default</th><th>Vision</th><th></th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="m in store.data?.models || []" :key="m.name">
        <td><code>{{ m.name }}</code></td>
        <td>{{ m.provider }}</td>
        <td>{{ m.enabled ? '✓' : '✗' }}</td>
        <td>{{ m.default_in_council ? '✓' : '' }}</td>
        <td>
          <button
            type="button"
            class="vision-toggle"
            :class="{ on: m.supports_vision }"
            :title="m.supports_vision
              ? 'Vision enabled — this model receives uploaded images. Click to disable.'
              : 'Text-only. Click to enable vision (only works if the underlying model actually supports images).'"
            @click="toggleVision(m.name)"
          >{{ m.supports_vision ? '👁  on' : 'off' }}</button>
        </td>
        <td class="actions">
          <button @click="toggle(m.name)">{{ m.enabled ? 'Disable' : 'Enable' }}</button>
          <button class="danger" @click="remove(m.name)">Delete</button>
        </td>
      </tr>
    </tbody>
  </table>

  <form @submit.prevent="add" class="add-model">
    <h4>Add model</h4>
    <div v-if="formError" class="error-banner">{{ formError }}</div>
    <label>
      Name
      <input
        type="text"
        v-model="newModel.name"
        placeholder="e.g. claude-sonnet-4-6"
        required
      />
    </label>
    <label>
      Provider
      <select v-model="newModel.provider">
        <option value="anthropic">anthropic (Claude)</option>
        <option value="openai">openai (GPT, o-series)</option>
        <option value="google">google (Gemini)</option>
        <option value="xai">xai (Grok)</option>
        <option value="groq">groq (free-tier Llama / Kimi / DeepSeek / Qwen)</option>
        <option value="openrouter">openrouter (proxy to many vendors)</option>
        <option value="ollama">ollama (local — no key, $0 cost)</option>
      </select>
    </label>
    <label class="inline">
      <input type="checkbox" v-model="newModel.default_in_council" />
      Default in council
    </label>
    <button type="submit" :disabled="submitting">
      {{ submitting ? 'Adding...' : 'Add model' }}
    </button>
  </form>
</template>

<style scoped>
.models {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  margin: 0.5rem 0 1.25rem;
}

.models th {
  font-size: var(--fs-xs);
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-muted);
  text-align: left;
  padding: 0.5rem 0.75rem;
  border-bottom: 1px solid var(--border);
  font-weight: 600;
}

.models td {
  padding: 0.7rem 0.75rem;
  border-bottom: 1px solid var(--border);
  vertical-align: middle;
  font-size: var(--fs-sm);
}

.actions { display: flex; gap: 1rem; }
.actions button { padding: 0.35rem 0.7rem; font-size: var(--fs-sm); }
/* Destructive action: quiet until hovered, and not flush against Disable. */
.actions button.danger { margin-left: auto; background: transparent; border-color: transparent; }
.actions button.danger:hover { border-color: var(--danger); }

.vision-toggle {
  padding: 0.25rem 0.6rem;
  font-size: var(--fs-xs);
  font-weight: 600;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text-muted);
  cursor: pointer;
  transition: background 0.12s ease, color 0.12s ease, border-color 0.12s ease;
}
.vision-toggle.on {
  background: var(--primary-soft);
  color: var(--primary);
  border-color: var(--primary);
}
.vision-toggle:hover { filter: brightness(1.1); }

.add-model {
  margin-top: 1.5rem;
  padding: 1.25rem 1.5rem;
  border: 1px dashed var(--border-strong);
  border-radius: var(--radius-lg);
  background: var(--surface-2);
  display: flex;
  flex-wrap: wrap;
  gap: 1rem;
  align-items: end;
}

.add-model h4 {
  flex-basis: 100%;
  margin: 0;
  text-transform: none;
  letter-spacing: 0;
  color: var(--text);
  font-size: var(--fs-base);
}

.add-model label { margin: 0; flex: 0 0 auto; min-width: 16rem; }
.add-model label.inline { display: inline-flex; align-items: center; gap: 0.4rem; min-width: 0; flex-direction: row; }
.add-model input[type="checkbox"] { margin: 0; }
.add-model select { width: auto; min-width: 10rem; }

.error-banner {
  flex-basis: 100%;
  padding: 0.5rem 0.75rem;
  background: var(--danger-soft);
  color: var(--danger);
  border: 1px solid var(--danger);
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
}
</style>
