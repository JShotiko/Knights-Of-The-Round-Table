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
      <button class="theme-toggle" @click="toggle" :aria-label="`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`">
        <span v-if="theme === 'dark'">☀</span>
        <span v-else>☾</span>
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
  font-size: 1.4rem;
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
  border-radius: 6px;
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--text-muted);
  font-size: 0.9rem;
  font-weight: 500;
  text-decoration: none;
  transition: all 0.15s ease;
}

.topbar-nav :deep(a:hover),
.topbar-nav :deep(a.router-link-active) {
  color: var(--primary);
  border-color: var(--primary);
  background: var(--primary-soft);
}

.theme-toggle {
  width: 2.2rem;
  height: 2.2rem;
  padding: 0;
  border-radius: 50%;
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--text);
  cursor: pointer;
  font-size: 1rem;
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
</style>
