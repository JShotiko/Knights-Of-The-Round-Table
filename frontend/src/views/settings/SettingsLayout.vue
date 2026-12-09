<script setup>
import { onMounted } from 'vue'
import { RouterLink, RouterView } from 'vue-router'
import { useSettingsStore } from '../../stores/settings'

const store = useSettingsStore()
onMounted(() => { if (!store.data) store.refresh() })
</script>

<template>
  <h2>Settings</h2>

  <nav class="settings-tabs">
    <RouterLink class="settings-tab" :to="{ name: 'settings-models' }">Models</RouterLink>
    <RouterLink class="settings-tab" :to="{ name: 'settings-keys' }">API keys</RouterLink>
    <RouterLink class="settings-tab" :to="{ name: 'settings-council' }">Council</RouterLink>
    <RouterLink class="settings-tab" :to="{ name: 'settings-pricing' }">Pricing</RouterLink>
    <RouterLink class="settings-tab" :to="{ name: 'settings-memory' }">Memory</RouterLink>
    <RouterLink class="settings-tab" :to="{ name: 'settings-spend' }">Spend</RouterLink>
  </nav>

  <section class="settings-body">
    <div v-if="store.loading && !store.data" class="empty">Loading...</div>
    <div v-else-if="store.error" class="error-banner">{{ store.error }}</div>
    <RouterView v-else />
  </section>
</template>

<style scoped>
.settings-tabs {
  display: flex;
  gap: 0;
  margin: 1.25rem 0 0;
  border-bottom: 1px solid var(--border);
  flex-wrap: wrap;
}

.settings-tab {
  padding: 0.6rem 1.2rem;
  background: transparent;
  border: none;
  border-bottom: 2px solid transparent;
  color: var(--text-muted);
  text-decoration: none;
  font-size: var(--fs-base);
  font-weight: 500;
  margin-bottom: -1px;
  transition: color 0.15s ease, border-color 0.15s ease;
}

.settings-tab:hover { color: var(--text); text-decoration: none; }

.settings-tab.router-link-active {
  color: var(--primary);
  border-bottom-color: var(--primary);
  font-weight: 600;
}

.settings-body {
  background: var(--surface);
  border: 1px solid var(--border);
  border-top: none;
  border-radius: 0 0 var(--radius-lg) var(--radius-lg);
  padding: 1.75rem;
  box-shadow: var(--shadow-sm);
  min-height: 400px;
}

.error-banner {
  padding: 0.75rem 1rem;
  background: var(--danger-soft);
  color: var(--danger);
  border: 1px solid var(--danger);
  border-radius: var(--radius);
}
</style>
