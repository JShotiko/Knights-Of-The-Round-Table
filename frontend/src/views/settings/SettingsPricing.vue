<script setup>
import { ref, watch } from 'vue'
import { useSettingsStore } from '../../stores/settings'
import { api } from '../../api'
import InfoButton from '../../components/InfoButton.vue'

const store = useSettingsStore()

const rows = ref([])     // [{name, input_per_mtok, output_per_mtok}, ...]
const submitting = ref(false)
const saveStatus = ref(null)

watch(() => store.data, (data) => {
  if (data?.pricing_rows) {
    rows.value = data.pricing_rows.map(r => ({ ...r }))
  }
}, { immediate: true })

async function save() {
  submitting.value = true
  saveStatus.value = null
  try {
    await api.savePricing(rows.value.map(r => ({
      name: r.name,
      input_per_mtok: Number(r.input_per_mtok),
      output_per_mtok: Number(r.output_per_mtok),
    })))
    saveStatus.value = 'saved'
    setTimeout(() => { saveStatus.value = null }, 2000)
    await store.refresh()
  } catch (e) {
    saveStatus.value = `error: ${e.message}`
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <h3>
    Pricing
    <InfoButton>
      Per-model token pricing in <strong>$ per 1M tokens</strong>. Used to compute the cost shown
      after each session. Update these whenever providers change pricing — your bill is whatever
      the provider says, this is just a local estimate.
    </InfoButton>
  </h3>

  <form @submit.prevent="save" v-if="rows.length > 0">
    <table class="pricing">
      <thead>
        <tr><th>Model</th><th>Input $/Mtok</th><th>Output $/Mtok</th></tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="row.name">
          <td><code>{{ row.name }}</code></td>
          <td>
            <input
              type="number"
              v-model.number="row.input_per_mtok"
              step="0.01"
              min="0"
              required
            />
          </td>
          <td>
            <input
              type="number"
              v-model.number="row.output_per_mtok"
              step="0.01"
              min="0"
              required
            />
          </td>
        </tr>
      </tbody>
    </table>
    <div class="actions">
      <button type="submit" :disabled="submitting">
        {{ submitting ? 'Saving...' : 'Save' }}
      </button>
      <span v-if="saveStatus === 'saved'" class="saved-flash">✓ saved</span>
      <span v-else-if="saveStatus" class="save-error">{{ saveStatus }}</span>
    </div>
  </form>

  <p v-else class="empty">No models configured. Add a model in the Models tab first.</p>
</template>

<style scoped>
.pricing {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  margin: 0.5rem 0 1.25rem;
}

.pricing th {
  font-size: var(--fs-xs);
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-muted);
  text-align: left;
  padding: 0.5rem 0.75rem;
  border-bottom: 1px solid var(--border);
  font-weight: 600;
}

.pricing td {
  padding: 0.65rem 0.75rem;
  border-bottom: 1px solid var(--border);
  vertical-align: middle;
}

.pricing input[type="number"] { width: 8rem; }

.actions { display: flex; gap: 0.75rem; align-items: center; }
.saved-flash { color: var(--success); font-size: var(--fs-sm); }
.save-error { color: var(--danger); font-size: var(--fs-sm); }
</style>
