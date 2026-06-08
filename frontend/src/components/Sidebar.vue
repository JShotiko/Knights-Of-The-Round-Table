<script setup>
import { onMounted, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { useSessionsStore } from '../stores/sessions'
import { api } from '../api'

defineProps({ collapsed: Boolean })
defineEmits(['toggle'])

const store = useSessionsStore()
const route = useRoute()
const router = useRouter()
const searchInput = ref('')

onMounted(() => {
  store.refresh()
})

function onSearch() {
  store.setQuery(searchInput.value)
}

async function deleteSession(sid, title) {
  if (!window.confirm(`Delete "${title}"? This removes the session, debate transcript, and any uploaded files. Cannot be undone.`)) return
  try {
    await api.deleteSession(sid)
    await store.refresh()
    // If the deleted session was the active one, navigate home.
    if (route.params.id === sid) router.push('/')
  } catch (e) {
    alert(`Delete failed: ${e.message}`)
  }
}
</script>

<template>
  <aside class="sidebar" :class="{ 'is-collapsed': collapsed }">
    <div class="sidebar-head">
      <RouterLink class="sidebar-new" to="/" @click="store.refresh()">+ New council</RouterLink>
      <button type="button" class="sidebar-collapse" @click="$emit('toggle')" aria-label="Toggle sidebar">
        <span v-if="!collapsed">‹</span>
        <span v-else>›</span>
      </button>
    </div>

    <template v-if="!collapsed">
      <form class="sidebar-search" @submit.prevent="onSearch">
        <input
          type="search"
          v-model="searchInput"
          placeholder="Search sessions..."
          @input="onSearch"
        />
      </form>

      <nav class="sidebar-sessions">
        <p v-if="store.loading && store.list.length === 0" class="sidebar-empty">Loading...</p>
        <p v-else-if="store.list.length === 0" class="sidebar-empty">
          {{ store.query ? `No matches for "${store.query}"` : 'No sessions yet.' }}
        </p>
        <ul v-else>
          <li v-for="s in store.list" :key="s.id" class="sidebar-session-li">
            <RouterLink :to="`/sessions/${s.id}`" v-slot="{ isActive }">
              <span class="sidebar-session-row" :class="{ active: isActive }">
                <span class="sidebar-session-title">{{ s.title || s.query.slice(0, 60) }}</span>
                <span class="sidebar-session-meta">
                  <span class="status-pill" :class="`status-${s.status}`">{{ s.status }}</span>
                  · {{ s.created_at.slice(0, 10) }}
                </span>
              </span>
            </RouterLink>
            <button
              type="button"
              class="sidebar-session-delete"
              :title="`Delete ${s.title || s.query.slice(0, 40)}`"
              aria-label="Delete session"
              @click.stop.prevent="deleteSession(s.id, s.title || s.query.slice(0, 40))"
            >×</button>
          </li>
        </ul>
      </nav>
    </template>
  </aside>
</template>

<style scoped>
.sidebar {
  width: 280px;
  flex-shrink: 0;
  position: sticky;
  top: 1rem;
  max-height: calc(100vh - 2rem);
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 0.85rem;
  box-shadow: var(--shadow-sm);
  overflow: hidden;
}

.sidebar.is-collapsed { width: auto; }

.sidebar-head { display: flex; gap: 0.5rem; align-items: center; margin-bottom: 0.75rem; }

.sidebar-new {
  flex: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0.55rem 1rem;
  background: var(--primary);
  color: var(--primary-on);
  border-radius: 8px;
  font-weight: 600;
  font-size: 0.92rem;
  text-decoration: none;
  transition: background-color 0.15s ease;
}

.sidebar-new:hover { background: var(--primary-hover); }

.sidebar-collapse {
  width: 2.2rem;
  height: 2.2rem;
  padding: 0;
  border-radius: 6px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  color: var(--text-muted);
  cursor: pointer;
  font-size: 1rem;
  line-height: 1;
}

.sidebar-collapse:hover { color: var(--text); }

.sidebar-search { margin-bottom: 0.5rem; }
.sidebar-search input[type="search"] {
  width: 100%;
  font-size: 0.9rem;
  padding: 0.5rem 0.7rem;
  border: 1px solid var(--border-strong);
  border-radius: 8px;
  background: var(--surface);
  color: var(--text);
}

.sidebar-search input[type="search"]:focus {
  outline: none;
  border-color: var(--primary);
  box-shadow: var(--focus-ring);
}

.sidebar-sessions {
  overflow-y: auto;
  flex: 1;
  min-height: 0;
}

.sidebar-sessions ul { list-style: none; padding: 0; margin: 0; }
.sidebar-sessions li { margin-bottom: 0.15rem; }
.sidebar-session-li { position: relative; }
.sidebar-session-li .sidebar-session-delete {
  position: absolute;
  top: 0.45rem;
  right: 0.4rem;
  width: 1.5rem;
  height: 1.5rem;
  border: none;
  background: transparent;
  color: var(--text-faint);
  cursor: pointer;
  border-radius: 4px;
  font-size: 1rem;
  line-height: 1;
  opacity: 0;
  transition: opacity 0.1s ease, background-color 0.1s ease, color 0.1s ease;
}
.sidebar-session-li:hover .sidebar-session-delete { opacity: 1; }
.sidebar-session-delete:hover { background: var(--danger-soft); color: var(--danger); }

.sidebar-session-row {
  display: flex;
  flex-direction: column;
  gap: 0.15rem;
  padding: 0.55rem 0.7rem;
  border-radius: 6px;
  color: var(--text);
  transition: background-color 0.1s ease;
}

.sidebar-sessions a { text-decoration: none; }
.sidebar-sessions a:hover .sidebar-session-row { background: var(--surface-2); }
.sidebar-session-row.active { background: var(--primary-soft); color: var(--primary); }

.sidebar-session-title {
  font-size: 0.9rem;
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.sidebar-session-meta {
  font-size: 0.75rem;
  color: var(--text-faint);
  display: flex;
  align-items: center;
  gap: 0.3rem;
}

.status-pill {
  display: inline-flex;
  align-items: center;
  padding: 0.05rem 0.45rem;
  border-radius: 999px;
  font-size: 0.7rem;
  font-weight: 600;
  background: var(--surface-3);
  color: var(--text-muted);
}

.status-consensus { background: var(--success-soft); color: var(--success); }
.status-running { background: var(--primary-soft); color: var(--primary); }
.status-failed, .status-cancelled { background: var(--danger-soft); color: var(--danger); }
.status-stagnated, .status-capped { background: var(--warning-soft); color: var(--warning); }

.sidebar-empty {
  font-size: 0.85rem;
  color: var(--text-faint);
  font-style: italic;
  text-align: center;
  padding: 1.5rem 0.5rem;
}

@media (max-width: 900px) {
  .sidebar { width: 100%; position: static; max-height: none; }
}
</style>
