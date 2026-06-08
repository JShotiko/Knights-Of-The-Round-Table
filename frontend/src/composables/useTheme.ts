import { ref, watch } from 'vue'

type Theme = 'light' | 'dark'

const initial = (document.documentElement.getAttribute('data-theme') as Theme) || 'light'
const theme = ref<Theme>(initial)

watch(theme, (next) => {
  document.documentElement.setAttribute('data-theme', next)
  localStorage.setItem('knights-theme', next)
})

export function useTheme() {
  return {
    theme,
    toggle: () => { theme.value = theme.value === 'dark' ? 'light' : 'dark' },
  }
}
