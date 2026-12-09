import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import SettingsPricing from './SettingsPricing.vue'
import { useSettingsStore } from '../../stores/settings'

const status = { auto_update: true, last_success_at: null, last_error: null, unknown_models: [], unlisted_models: [] }
const row = (name, price) => ({
  name, input_per_mtok: price, output_per_mtok: price, source: 'litellm', updated_at: null, known: true,
})

describe('SettingsPricing', () => {
  it('keeps a typed price when fresh prices arrive before Save', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useSettingsStore()
    store.data = { pricing_rows: [row('a', 1), row('b', 2)], pricing_status: status }
    const w = mount(SettingsPricing, { global: { plugins: [pinia], stubs: { InfoButton: true } } })

    await w.find('input[aria-label="Input price for a"]').setValue('9')
    // e.g. "Update now" finished and the store reloaded
    store.data = { pricing_rows: [row('a', 5), row('b', 6)], pricing_status: status }
    await nextTick()

    expect(w.find('input[aria-label="Input price for a"]').element.value).toBe('9')
    expect(w.find('input[aria-label="Input price for b"]').element.value).toBe('6')
  })
})
