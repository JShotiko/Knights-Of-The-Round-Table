<script setup>
defineProps({ tab: String })
</script>

<template>
  <section>
    <h2>Settings</h2>
    <p class="empty">
      Settings UI is being migrated to Vue. For now, the original Settings page is fully
      functional at <a href="/settings">/settings</a> — Models, API keys, Council, Pricing,
      and Memory tabs all work, including <strong>+ Add model</strong>, <strong>Test connection</strong>,
      and the <strong>system prompt template editor</strong>.
    </p>
  </section>
</template>
