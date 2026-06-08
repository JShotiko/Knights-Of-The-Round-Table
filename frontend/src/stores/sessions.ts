// Pinia store: recent sessions list (sidebar). Re-fetched on key actions.
import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api, type SessionRow } from '../api'

export const useSessionsStore = defineStore('sessions', () => {
  const list = ref<SessionRow[]>([])
  const loading = ref(false)
  const query = ref('')
  const error = ref<string | null>(null)

  async function refresh() {
    loading.value = true
    error.value = null
    try {
      const data = await api.getRecentSessions(query.value)
      list.value = data.sessions
    } catch (e) {
      error.value = (e as Error).message
    } finally {
      loading.value = false
    }
  }

  function setQuery(q: string) {
    query.value = q || ''
    return refresh()
  }

  return { list, loading, query, error, refresh, setQuery }
})
