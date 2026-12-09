<script setup>
import { ref, watch } from 'vue'
import { useSettingsStore } from '../../stores/settings'
import { api } from '../../api'
import InfoButton from '../../components/InfoButton.vue'

const store = useSettingsStore()

const form = ref({
  max_rounds: 10,
  stagnation_threshold: 0.92,
  chair_model: '',
  vision_model: '',
  default_normalize_mode: 'normalize',
  system_prompt_template: '',
  daily_budget_usd: 0,
  monthly_budget_usd: 0,
})

import { computed } from 'vue'
const visionCapableModels = computed(
  () => (store.data?.models || []).filter(m => m.supports_vision),
)

const submitting = ref(false)
const saveStatus = ref(null)

watch(() => store.data, (data) => {
  if (data?.council) {
    // Keep current defaults as a baseline so fields the backend hasn't sent
    // yet (e.g. older server without `vision_model`) don't become undefined
    // — which would break v-model on the dropdown.
    form.value = { ...form.value, ...data.council }
  }
}, { immediate: true })

async function save() {
  submitting.value = true
  saveStatus.value = null
  try {
    await api.saveCouncil(form.value)
    saveStatus.value = 'saved'
    setTimeout(() => { saveStatus.value = null }, 2000)
    await store.refresh()
  } catch (e) {
    saveStatus.value = `error: ${e.message}`
  } finally {
    submitting.value = false
  }
}

function resetTemplate() {
  form.value.system_prompt_template = ''
}
</script>

<template>
  <h3>Council</h3>
  <form @submit.prevent="save" class="council">
    <label>
      Max rounds (debate cap)
      <InfoButton>
        Hard upper bound on debate rounds. The council can also stop earlier on consensus or
        stagnation. <code>0</code> disables the debate loop entirely (round 0 only).
      </InfoButton>
      <input type="number" v-model.number="form.max_rounds" min="0" max="50" required />
    </label>

    <label>
      Stagnation threshold (0.5–1.0)
      <InfoButton>
        After round 2+, if every member's position is at least this similar to their previous round,
        the debate stops as "stagnated". <code>0.92</code> ≈ 92% text similarity.
      </InfoButton>
      <input
        type="number"
        v-model.number="form.stagnation_threshold"
        min="0.5"
        max="1.0"
        step="0.01"
        required
      />
    </label>

    <label>
      Chair model
      <InfoButton>
        The LLM that synthesizes the final answer when the council doesn't reach consensus, and
        auto-suggests memory candidates after each session.
      </InfoButton>
      <select v-model="form.chair_model">
        <option value="">(none)</option>
        <option v-for="m in store.data?.models || []" :key="m.name" :value="m.name">
          {{ m.name }}
        </option>
      </select>
    </label>

    <label>
      Vision pre-pass model
      <InfoButton>
        Used to describe uploaded images before round 0 so text-only council members can debate
        visual content. Leave on <em>(auto)</em> to let the runner pick a vision-capable model from
        the current council, or set it explicitly here. Only models marked <strong>Vision</strong>
        in Settings → Models appear in this list — flip the toggle there first to add one
        (recommended: <code>llama3.2-vision:11b</code> via <code>ollama pull</code>).
      </InfoButton>
      <select v-model="form.vision_model">
        <option value="">(auto — pick from council)</option>
        <option v-for="m in visionCapableModels" :key="m.name" :value="m.name">
          {{ m.name }}
        </option>
      </select>
      <p v-if="visionCapableModels.length === 0" class="meta hint">
        No vision-capable models yet. Pull <code>llama3.2-vision:11b</code> via
        <code>ollama pull llama3.2-vision:11b</code>, add it under Settings → Models, then click
        its Vision toggle to enable.
      </p>
    </label>

    <fieldset>
      <legend>Default file mode</legend>
      <label class="inline">
        <input type="radio" v-model="form.default_normalize_mode" value="normalize" />
        Normalize (fair comparison)
      </label>
      <label class="inline">
        <input type="radio" v-model="form.default_normalize_mode" value="native" />
        Native passthrough
      </label>
    </fieldset>

    <fieldset class="budgets">
      <legend>Spend caps (USD)</legend>
      <p class="meta">
        Reject new sessions when today's or this month's accumulated cost
        reaches the cap. <code>0</code> = no cap. Caps are enforced at run start;
        an in-flight session can still finish and exceed the cap.
      </p>
      <label class="inline">
        Daily
        <input type="number" v-model.number="form.daily_budget_usd" min="0" step="0.01" />
      </label>
      <label class="inline">
        Monthly
        <input type="number" v-model.number="form.monthly_budget_usd" min="0" step="0.01" />
      </label>
    </fieldset>

    <details class="advanced">
      <summary>Advanced: system prompt template</summary>
      <p class="meta">
        Override the built-in system prompt. Use <code>{{ '{memory}' }}</code> as a placeholder for
        the user-memory block. Leave blank to restore the built-in template.
      </p>
      <textarea
        v-model="form.system_prompt_template"
        rows="10"
        style="font-family: monospace"
      />
      <button type="button" @click="resetTemplate">Reset to default</button>
    </details>

    <div class="actions">
      <button type="submit" :disabled="submitting">
        {{ submitting ? 'Saving...' : 'Save' }}
      </button>
      <span v-if="saveStatus === 'saved'" class="saved-flash">✓ saved</span>
      <span v-else-if="saveStatus" class="save-error">{{ saveStatus }}</span>
    </div>
  </form>
</template>

<style scoped>
/* Label text + "?" on one line, the control on its own line below, so every
   field starts at the same x regardless of label length. */
.council > label { display: block; margin: 1rem 0 0; }
.council > label > input,
.council > label > select { display: block; margin-top: 0.4rem; }
.council > label > select { width: 16rem; max-width: 100%; }
.council > label > input[type="number"] { width: 9rem; }
.council label.inline { display: inline-flex; align-items: center; margin: 0.4rem 1rem 0.4rem 0; }

.advanced, .budgets {
  margin-top: 1.25rem;
  padding: 1rem;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius);
}

.budgets legend { font-weight: 600; padding: 0 0.4rem; }
.budgets input[type="number"] { width: 7rem; }

.advanced summary { font-weight: 600; cursor: pointer; color: var(--primary); }
.advanced textarea { margin: 0.5rem 0; }

.actions { margin-top: 1.5rem; display: flex; gap: 0.75rem; align-items: center; }
.saved-flash { color: var(--success); font-size: var(--fs-sm); }
.save-error { color: var(--danger); font-size: var(--fs-sm); }
.meta.hint { margin: 0.4rem 0 0; font-size: var(--fs-sm); color: var(--text-muted); }
.meta.hint code { font-size: var(--fs-xs); }
</style>
