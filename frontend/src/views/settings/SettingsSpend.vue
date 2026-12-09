<script setup>
import { formatUsd } from '../../format'
import { ref, onMounted, computed } from 'vue'
import { api } from '../../api'
import InfoButton from '../../components/InfoButton.vue'

const data = ref(null)
const loading = ref(true)
const error = ref(null)

async function refresh() {
  loading.value = true
  error.value = null
  try {
    data.value = await api.getSpend()
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

onMounted(refresh)

function fmt(n) {
  return formatUsd(n)
}

function pct(spent, cap) {
  if (!cap) return 0
  return Math.min(100, (spent / cap) * 100)
}

function pctClass(spent, cap) {
  if (!cap) return ''
  const ratio = spent / cap
  if (ratio >= 1) return 'over'
  if (ratio >= 0.8) return 'warn'
  return ''
}

const todayRows = computed(() =>
  Object.entries(data.value?.per_model_today || {}).sort((a, b) => b[1] - a[1])
)
const monthRows = computed(() =>
  Object.entries(data.value?.per_model_this_month || {}).sort((a, b) => b[1] - a[1])
)
</script>

<template>
  <h3>
    Spend
    <InfoButton>
      Aggregated cost across all sessions. Caps come from Council settings.
      "Per-model" sums first opinions, debate-round contributions, and chair
      synthesis costs, keyed by the real model name.
    </InfoButton>
  </h3>

  <p v-if="loading" class="meta">Loading...</p>
  <p v-else-if="error" class="save-error">{{ error }}</p>

  <template v-else-if="data">
    <p v-if="data.unknown_models?.length" class="notice-banner" role="status">
      No price for <strong>{{ data.unknown_models.join(', ') }}</strong>: their costs count as $0
      and spend caps can't see them. <router-link to="/settings/pricing">Check pricing</router-link>
    </p>
    <div class="cards">
      <div class="card">
        <div class="card-label">Today</div>
        <div class="card-value">{{ fmt(data.today_usd) }}</div>
        <div v-if="data.daily_budget_usd > 0" class="card-cap">
          of {{ fmt(data.daily_budget_usd) }}
          <div class="bar"><div :class="`fill ${pctClass(data.today_usd, data.daily_budget_usd)}`" :style="{ width: pct(data.today_usd, data.daily_budget_usd) + '%' }" /></div>
        </div>
        <div v-else class="card-cap meta">no daily cap</div>
      </div>
      <div class="card">
        <div class="card-label">This month</div>
        <div class="card-value">{{ fmt(data.this_month_usd) }}</div>
        <div v-if="data.monthly_budget_usd > 0" class="card-cap">
          of {{ fmt(data.monthly_budget_usd) }}
          <div class="bar"><div :class="`fill ${pctClass(data.this_month_usd, data.monthly_budget_usd)}`" :style="{ width: pct(data.this_month_usd, data.monthly_budget_usd) + '%' }" /></div>
        </div>
        <div v-else class="card-cap meta">no monthly cap</div>
      </div>
    </div>

    <div class="grid">
      <section>
        <h4>By model — today</h4>
        <p v-if="todayRows.length === 0" class="meta">No spend yet today.</p>
        <table v-else>
          <thead><tr><th>Model</th><th>Cost</th></tr></thead>
          <tbody>
            <tr v-for="[name, cost] in todayRows" :key="name">
              <td><code>{{ name }}</code></td>
              <td>{{ fmt(cost) }}</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section>
        <h4>By model — this month</h4>
        <p v-if="monthRows.length === 0" class="meta">No spend yet this month.</p>
        <table v-else>
          <thead><tr><th>Model</th><th>Cost</th></tr></thead>
          <tbody>
            <tr v-for="[name, cost] in monthRows" :key="name">
              <td><code>{{ name }}</code></td>
              <td>{{ fmt(cost) }}</td>
            </tr>
          </tbody>
        </table>
      </section>
    </div>

  </template>
</template>

<style scoped>
.cards {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 1rem;
  margin: 1rem 0;
}

.card {
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 1.25rem;
}

.card-label { font-size: var(--fs-sm); text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-muted); }
.card-value { font-size: var(--fs-xl); font-weight: 700; margin: 0.25rem 0; color: var(--text); }
.card-cap { font-size: var(--fs-sm); color: var(--text-muted); }

.bar {
  height: 6px;
  background: var(--surface-3);
  border-radius: var(--radius-pill);
  margin-top: 0.5rem;
  overflow: hidden;
}
.bar .fill { height: 100%; background: var(--primary); transition: width 0.2s ease; }
.bar .fill.warn { background: var(--warning); }
.bar .fill.over { background: var(--danger); }

.grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 1.25rem;
  margin: 1rem 0;
}

.grid table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
}
.grid th {
  text-align: left;
  font-size: var(--fs-xs);
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-muted);
  padding: 0.4rem 0.5rem;
  border-bottom: 1px solid var(--border);
}
.grid td { padding: 0.45rem 0.5rem; font-size: var(--fs-sm); border-bottom: 1px solid var(--border); }
.grid tr:last-child td { border-bottom: none; }

.save-error { color: var(--danger); }

@media (max-width: 720px) {
  .cards, .grid { grid-template-columns: 1fr; }
}
</style>
