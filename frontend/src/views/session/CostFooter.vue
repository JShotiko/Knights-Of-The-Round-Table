<script setup>
defineProps({
  perMember: { type: Array, required: true },
  totalTokensIn: { type: Number, default: 0 },
  totalTokensOut: { type: Number, default: 0 },
  totalCostUsd: { type: Number, default: 0 },
})
</script>

<template>
  <section class="cost-footer">
    <h3>Cost &amp; tokens</h3>
    <table>
      <thead>
        <tr><th>Member</th><th>Model</th><th>In</th><th>Out</th><th>Cost</th></tr>
      </thead>
      <tbody>
        <tr v-for="p in perMember" :key="p.member_id">
          <td>{{ p.member_id }}</td>
          <td><code>{{ p.model }}</code></td>
          <td>{{ p.tokens_in }}</td>
          <td>{{ p.tokens_out }}</td>
          <td>${{ p.cost_usd.toFixed(4) }}</td>
        </tr>
        <tr class="total">
          <td colspan="2"><strong>Total</strong></td>
          <td>{{ totalTokensIn }}</td>
          <td>{{ totalTokensOut }}</td>
          <td><strong>${{ totalCostUsd.toFixed(4) }}</strong></td>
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
  font-size: 0.74rem;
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
  font-size: 0.9rem;
}

.cost-footer tr:last-child td { border-bottom: none; }

.cost-footer tr.total td {
  border-top: 2px solid var(--text);
  background: var(--surface-2);
  font-weight: 600;
}
</style>
