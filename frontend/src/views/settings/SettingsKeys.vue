<script setup>
import { ref, reactive } from 'vue'
import { useSettingsStore } from '../../stores/settings'
import { api } from '../../api'
import InfoButton from '../../components/InfoButton.vue'

const store = useSettingsStore()

const KEYS = [
  'ANTHROPIC_API_KEY',
  'OPENAI_API_KEY',
  'GEMINI_API_KEY',
  'XAI_API_KEY',
  'GROQ_API_KEY',
  'OPENROUTER_API_KEY',
]
const FAMILY_BY_KEY = {
  ANTHROPIC_API_KEY: 'anthropic',
  OPENAI_API_KEY: 'openai',
  GEMINI_API_KEY: 'google',
  XAI_API_KEY: 'xai',
  GROQ_API_KEY: 'groq',
  OPENROUTER_API_KEY: 'openrouter',
}
const PROVIDER_LABEL = {
  ANTHROPIC_API_KEY: 'Anthropic (Claude)',
  OPENAI_API_KEY: 'OpenAI',
  GEMINI_API_KEY: 'Google Gemini',
  XAI_API_KEY: 'xAI (Grok)',
  GROQ_API_KEY: 'Groq',
  OPENROUTER_API_KEY: 'OpenRouter',
}
// Testing needs a saved key or one typed into the field.
function canTest(key) {
  const saved = store.data?.secrets_masked?.[key]
  return (saved && saved !== '(not set)') || newValues[key].trim().length > 0
}
// Inverse — used by the Test button to look up the unsaved input value
// for the family being tested, so paste-and-test works without Save.
const KEY_BY_FAMILY = Object.fromEntries(
  Object.entries(FAMILY_BY_KEY).map(([k, f]) => [f, k]),
)

const newValues = reactive(Object.fromEntries(KEYS.map((k) => [k, ''])))

const testStatus = reactive({})    // {family: 'idle' | 'testing' | text}
const submitting = ref(false)
const saveStatus = ref(null)

async function save() {
  submitting.value = true
  saveStatus.value = null
  try {
    await api.saveKeys(newValues)
    Object.keys(newValues).forEach(k => { newValues[k] = '' })
    await store.refresh()
    saveStatus.value = 'saved'
    setTimeout(() => { saveStatus.value = null }, 2000)
  } catch (e) {
    saveStatus.value = `error: ${e.message}`
  } finally {
    submitting.value = false
  }
}

async function test(family) {
  testStatus[family] = 'testing'
  try {
    // If the user typed a new key but hasn't clicked Save, send it as an
    // override so the test exercises the value they're trying right now.
    const unsaved = (newValues[KEY_BY_FAMILY[family]] || '').trim()
    const r = await api.testKey(family, unsaved || undefined)
    testStatus[family] = r.ok
      ? `✓ ${r.model || 'ok'} (${r.tokens || 0} tok)`
      : `✗ ${(r.error || 'error').slice(0, 60)}`
  } catch (e) {
    testStatus[family] = `✗ ${e.message.slice(0, 60)}`
  }
  setTimeout(() => { testStatus[family] = null }, 6000)
}
</script>

<template>
  <h3>
    API keys
    <InfoButton>
      Paste a new value to overwrite an existing key, or leave blank to keep what's saved. Keys are
      persisted to <code>data/secrets.env</code> (mode 0600). Stored keys are shown masked
      (first 7 + last 4 chars). Click <strong>Test</strong> to ping with one enabled model from
      that family.
    </InfoButton>
  </h3>

  <form @submit.prevent="save" class="keys-form">
    <table class="keys">
      <thead>
        <tr><th>Provider</th><th>New value</th><th>Currently</th><th>Test</th></tr>
      </thead>
      <tbody>
        <tr v-for="key in KEYS" :key="key">
          <td>
            <span class="provider-name">{{ PROVIDER_LABEL[key] }}</span>
            <code class="env-name">{{ key }}</code>
          </td>
          <td>
            <input
              type="password"
              v-model="newValues[key]"
              autocomplete="off"
            />
          </td>
          <td><code class="masked">{{ store.data?.secrets_masked?.[key] || '(not set)' }}</code></td>
          <td>
            <button
              type="button"
              class="test-btn"
              :disabled="testStatus[FAMILY_BY_KEY[key]] === 'testing' || !canTest(key)"
              @click="test(FAMILY_BY_KEY[key])"
            >
              <span v-if="testStatus[FAMILY_BY_KEY[key]] === 'testing'">testing...</span>
              <span v-else-if="testStatus[FAMILY_BY_KEY[key]]">{{ testStatus[FAMILY_BY_KEY[key]] }}</span>
              <span v-else>Test</span>
            </button>
          </td>
        </tr>
      </tbody>
    </table>

    <p class="meta">Leave blank to keep the current value.</p>
    <button type="submit" :disabled="submitting">
      {{ submitting ? 'Saving...' : 'Save' }}
    </button>
    <span v-if="saveStatus === 'saved'" class="saved-flash">✓ saved</span>
    <span v-else-if="saveStatus" class="save-error">{{ saveStatus }}</span>
  </form>
</template>

<style scoped>
.keys-form { display: flex; flex-direction: column; gap: 0.5rem; align-items: flex-start; }

.keys {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
}

.keys th {
  font-size: var(--fs-xs);
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-muted);
  text-align: left;
  padding: 0.5rem 0.75rem;
  border-bottom: 1px solid var(--border);
  font-weight: 600;
}

.keys td {
  padding: 0.65rem 0.75rem;
  border-bottom: 1px solid var(--border);
  vertical-align: middle;
}

.keys input[type="password"] {
  width: 22rem;
  font-family: "SF Mono", Monaco, monospace;
  font-size: var(--fs-sm);
}

.masked { font-size: var(--fs-sm); color: var(--text-muted); }
.test-btn { font-size: var(--fs-sm); padding: 0.3rem 0.7rem; min-width: 4.5rem; }
.saved-flash { color: var(--success); font-size: var(--fs-sm); margin-left: 0.5rem; }
.save-error { color: var(--danger); font-size: var(--fs-sm); margin-left: 0.5rem; }
.provider-name { display: block; font-weight: 600; }
.env-name { font-size: var(--fs-xs); color: var(--text-muted); background: transparent; padding: 0; }
</style>
