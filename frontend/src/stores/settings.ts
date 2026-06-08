import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api, type SettingsBody } from '../api'

export const useSettingsStore = defineStore('settings', () => {
  const data = ref<SettingsBody | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)

  async function refresh() {
    loading.value = true
    error.value = null
    try {
      data.value = await api.getSettings()
    } catch (e) {
      error.value = (e as Error).message
    } finally {
      loading.value = false
    }
  }

  return { data, loading, error, refresh }
})
