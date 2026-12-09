<script setup>
import { ref, computed, watch } from 'vue'
import { useSettingsStore } from '../../stores/settings'
import { api } from '../../api'
import { formatShortDateTime } from '../../format'
import { priceSourceLabel } from './priceLabel'
import InfoButton from '../../components/InfoButton.vue'

const store = useSettingsStore()

const rows = ref([])     // [{name, input_per_mtok, output_per_mtok, source, updated_at, known}, ...]
// Only rows the user actually changed are saved (and so become manual):
// a background update may have refreshed the others since the page loaded.
const edited = ref(new Set())
const submitting = ref(false)
const refreshing = ref(false)
const saveStatus = ref(null)
const status = computed(() => store.data?.pricing_status || null)

// Fresh data (after Update now, the switch, or another tab's save) replaces
// every row except the ones the user is still editing.
watch(() => store.data, (data) => {
  if (!data?.pricing_rows) return
  const typed = new Map(rows.value.filter(r => edited.value.has(r.name)).map(r => [r.name, r]))
  rows.value = data.pricing_rows.map(r => {
    const mine = typed.get(r.name)
    return mine ? { ...r, input_per_mtok: mine.input_per_mtok, output_per_mtok: mine.output_per_mtok } : { ...r }
  })
  edited.value = new Set(data.pricing_rows.filter(r => typed.has(r.name)).map(r => r.name))
}, { immediate: true })

function markEdited(name) {
  edited.value = new Set(edited.value).add(name)
}

async function updateNow() {
  refreshing.value = true
  saveStatus.value = null
  try {
    await api.refreshPricing()
    await store.refresh()
  } catch (e) {
    saveStatus.value = `error: ${e.message}`
  } finally {
    refreshing.value = false
  }
}

async function useAutomatic(name) {
  const rest = new Set(edited.value)
  rest.delete(name)
  edited.value = rest
  try {
    await api.savePricing([], [name])
    await updateNow()
  } catch (e) {
    saveStatus.value = `error: ${e.message}`
  }
}

async function toggleAuto(e) {
  try {
    await api.setPriceAutoUpdate(e.target.checked)
    await store.refresh()
  } catch (err) {
    saveStatus.value = `error: ${err.message}`
  }
}

async function save() {
  submitting.value = true
  saveStatus.value = null
  try {
    await api.savePricing(rows.value.filter(r => edited.value.has(r.name)).map(r => ({
      name: r.name,
      input_per_mtok: Number(r.input_per_mtok),
      output_per_mtok: Number(r.output_per_mtok),
    })))
    saveStatus.value = 'saved'
    setTimeout(() => { saveStatus.value = null }, 2000)
    edited.value = new Set()  // saved: take the server's values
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
      Per-model token pricing in <strong>$ per 1M tokens</strong>, used to estimate each session's
      cost and to enforce the spend caps. Prices come from LiteLLM's public price list and update
      daily. Edit a price to pin your own; automatic updates never overwrite it. Your bill is
      whatever the provider charges; this is a local estimate.
    </InfoButton>
  </h3>

  <p class="price-source meta">
    Updated automatically from LiteLLM's public price list
    · {{ status?.last_success_at ? `last updated ${formatShortDateTime(status.last_success_at)}` : 'not updated yet' }}
    · <button type="button" class="link-btn" :disabled="refreshing" @click="updateNow">
      {{ refreshing ? 'Updating…' : 'Update now' }}
    </button>
  </p>
  <label class="auto-switch">
    <input type="checkbox" :checked="status?.auto_update" @change="toggleAuto" />
    Update automatically
  </label>
  <p v-if="status?.last_error" class="meta last-error">Last update failed: {{ status.last_error }}</p>

  <div
    v-if="status && (status.unknown_models.length || status.unlisted_models.length)"
    class="notice-banner"
    role="status"
  >
    <p v-if="status.unknown_models.length">
      No price for <strong>{{ status.unknown_models.join(', ') }}</strong>: their costs count as $0
      and spend caps can't see them.
    </p>
    <p v-if="status.unlisted_models.length">
      Not found in the price list: <strong>{{ status.unlisted_models.join(', ') }}</strong>
      (using the last known price).
    </p>
  </div>

  <form @submit.prevent="save" v-if="rows.length > 0">
    <table class="pricing">
      <thead>
        <tr><th>Model</th><th>Input $/Mtok</th><th>Output $/Mtok</th><th>Source</th></tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="row.name">
          <td><code>{{ row.name }}</code></td>
          <td>
            <input
              type="number"
              v-model.number="row.input_per_mtok"
              :aria-label="`Input price for ${row.name}`"
              step="0.01"
              min="0"
              required
              @input="markEdited(row.name)"
            />
          </td>
          <td>
            <input
              type="number"
              v-model.number="row.output_per_mtok"
              :aria-label="`Output price for ${row.name}`"
              step="0.01"
              min="0"
              required
              @input="markEdited(row.name)"
            />
          </td>
          <td class="source">
            <span :class="{ unknown: !row.known }">{{ priceSourceLabel(row, status?.last_success_at ?? null) }}</span>
            <button
              v-if="row.source === 'manual'"
              type="button"
              class="link-btn use-auto"
              @click="useAutomatic(row.name)"
            >Use automatic price</button>
          </td>
        </tr>
      </tbody>
    </table>
    <div class="actions">
      <button type="submit" :disabled="submitting || edited.size === 0">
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
.source { white-space: nowrap; font-size: var(--fs-sm); color: var(--text-muted); }
.source .unknown { color: var(--danger); font-weight: 600; }
.use-auto { display: block; margin-top: 0.15rem; font-size: var(--fs-xs); }
.price-source { margin: 0 0 0.5rem; }
.auto-switch { display: inline-flex; align-items: center; gap: 0.4rem; font-size: var(--fs-sm); margin: 0 0 0.5rem; }
.last-error { color: var(--danger); }

.actions { display: flex; gap: 0.75rem; align-items: center; }
.saved-flash { color: var(--success); font-size: var(--fs-sm); }
.save-error { color: var(--danger); font-size: var(--fs-sm); }
</style>
