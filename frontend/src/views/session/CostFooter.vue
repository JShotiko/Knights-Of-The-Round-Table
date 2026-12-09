<script setup>
import { formatUsd, formatCount } from '../../format'
defineProps({
  perMember: { type: Array, required: true },
  totalTokensIn: { type: Number, default: 0 },
  totalTokensOut: { type: Number, default: 0 },
  totalCostUsd: { type: Number, default: 0 },
})
</script>

<template>
  <section class="cost-footer">
    <table>
      <thead>
        <tr><th>Model</th><th class="num">Tokens in</th><th class="num">Tokens out</th><th class="num">Cost</th></tr>
      </thead>
      <tbody>
        <tr v-for="p in perMember" :key="p.member_id">
          <td><code>{{ p.model }}</code></td>
          <td class="num">{{ formatCount(p.tokens_in) }}</td>
          <td class="num">{{ formatCount(p.tokens_out) }}</td>
          <td class="num">{{ formatUsd(p.cost_usd) }}</td>
        </tr>
        <tr class="total">
          <td><strong>Total</strong></td>
          <td class="num">{{ formatCount(totalTokensIn) }}</td>
          <td class="num">{{ formatCount(totalTokensOut) }}</td>
          <td class="num"><strong>{{ formatUsd(totalCostUsd) }}</strong></td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

<style scoped>
.cost-footer table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  margin-top: 0.5rem;
}

.cost-footer th {
  text-align: left;
  font-size: var(--fs-xs);
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-muted);
  padding: 0.5rem 0.75rem;
  border-bottom: 1px solid var(--border);
  font-weight: 600;
}

.cost-footer td {
  padding: 0.55rem 0.75rem;
  border-bottom: 1px solid var(--border);
  font-size: var(--fs-sm);
}

.cost-footer tr:last-child td { border-bottom: none; }
.cost-footer .num { text-align: right; font-variant-numeric: tabular-nums; }

.cost-footer tr.total td {
  border-top: 2px solid var(--text);
  background: var(--surface-2);
  font-weight: 600;
}
</style>
