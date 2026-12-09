<script setup>
import { ref, onMounted } from 'vue'
import Sidebar from './components/Sidebar.vue'
import MemoryToast from './views/session/MemoryToast.vue'
import { useTheme } from './composables/useTheme'

const { theme, toggle } = useTheme()
// Start collapsed on narrow screens, where the sidebar stacks above the content.
const sidebarCollapsed = ref(window.matchMedia('(max-width: 900px)').matches)
</script>

<template>
  <header class="topbar">
    <h1><router-link to="/">Knights of the Round Table</router-link></h1>
    <nav class="topbar-nav">
      <router-link to="/settings">Settings</router-link>
      <button type="button" class="theme-toggle" @click="toggle" :aria-label="`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`">
        <!-- SVG, not ☀/☾ text glyphs: those render differently on every OS. -->
        <svg v-if="theme === 'dark'" viewBox="0 0 24 24" width="16" height="16" fill="none"
             stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41" />
        </svg>
        <svg v-else viewBox="0 0 24 24" width="16" height="16" fill="none"
             stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
        </svg>
      </button>
    </nav>
  </header>

  <div class="app-shell">
    <Sidebar :collapsed="sidebarCollapsed" @toggle="sidebarCollapsed = !sidebarCollapsed" />
    <main class="main">
      <router-view v-slot="{ Component }">
        <transition name="fade" mode="out-in">
          <!-- Keyed wrapper: remounts per session so local state (rerunning, tabs,
               SSE) never leaks across sessions, while settings sub-tabs share one
               key. The element root also lets out-in finish for views with a
               multi-root template (SessionDetailView), which otherwise never leave. -->
          <div :key="$route.params.id || $route.matched[0]?.path">
            <component :is="Component" />
          </div>
        </transition>
      </router-view>
    </main>
  </div>

  <MemoryToast />
</template>

<style scoped>
.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0.5rem 0 1.25rem;
  border-bottom: 1px solid var(--border);
  margin-bottom: 1.5rem;
}

.topbar h1 {
  margin: 0;
  font-size: var(--fs-lg);
  font-weight: 700;
  letter-spacing: -0.01em;
}

.topbar h1 :deep(a) {
  text-decoration: none;
  background: linear-gradient(135deg, var(--primary) 0%, var(--accent) 100%);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
  color: transparent;
}

.topbar-nav { display: flex; gap: 0.5rem; align-items: center; }

.topbar-nav :deep(a) {
  display: inline-flex;
  align-items: center;
  padding: 0.45rem 0.9rem;
  border-radius: var(--radius-sm);
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--text-muted);
  font-size: var(--fs-sm);
  font-weight: 500;
  text-decoration: none;
  transition: color 0.15s ease, background-color 0.15s ease, border-color 0.15s ease;
}

.topbar-nav :deep(a:hover),
.topbar-nav :deep(a.router-link-active) {
  color: var(--primary);
  border-color: var(--primary);
  background: var(--primary-soft);
}

.theme-toggle {
  width: 2.25rem;
  height: 2.25rem;
  padding: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--text);
  cursor: pointer;
  font-size: var(--fs-base);
}

.theme-toggle:hover {
  border-color: var(--primary);
  color: var(--primary);
  background: var(--primary-soft);
}

.app-shell {
  display: flex;
  gap: 1.5rem;
  align-items: flex-start;
}

.main {
  flex: 1;
  min-width: 0;
}

.fade-enter-active, .fade-leave-active { transition: opacity 0.15s ease; }
.fade-enter-from, .fade-leave-to { opacity: 0; }

@media (max-width: 900px) {
  .app-shell { flex-direction: column; align-items: stretch; }
}

@media (max-width: 600px) {
  /* One-line logo so the question and answer start higher on a phone. */
  .topbar { padding-bottom: 0.85rem; margin-bottom: 1rem; gap: 0.75rem; }
  .topbar h1 { font-size: var(--fs-base); white-space: nowrap; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
}
</style>
