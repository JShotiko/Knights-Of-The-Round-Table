import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import CostFooter from './CostFooter.vue'

describe('CostFooter', () => {
  it('renders per-member rows + totals row', () => {
    const w = mount(CostFooter, {
      props: {
        perMember: [
          { member_id: 'm1', model: 'alpha', tokens_in: 100, tokens_out: 50, cost_usd: 0.01 },
          { member_id: 'm2', model: 'beta',  tokens_in: 200, tokens_out: 80, cost_usd: 0.025 },
        ],
        totalTokensIn: 300, totalTokensOut: 130, totalCostUsd: 0.035,
      },
    })
    const html = w.html()
    expect(html).toContain('alpha')
    expect(html).toContain('beta')
    // The model column identifies the row; the internal m1/m2 id is not shown.
    expect(w.text()).not.toContain('m1')
    expect(html).toContain('$0.0100')
    expect(html).toContain('$0.0250')
    expect(html).toContain('$0.0350')
    expect(html).toContain('300') // total tokens_in
    expect(html).toContain('130') // total tokens_out
  })

  it('renders zero-cost session', () => {
    const w = mount(CostFooter, {
      props: { perMember: [], totalTokensIn: 0, totalTokensOut: 0, totalCostUsd: 0 },
    })
    // Free (local) runs read "$0", not "$0.0000".
    expect(w.html()).toContain('$0')
    expect(w.html()).not.toContain('$0.0000')
  })

  it('formats large token counts with separators', () => {
    const w = mount(CostFooter, {
      props: {
        perMember: [{ member_id: 'm1', model: 'alpha', tokens_in: 11196, tokens_out: 5, cost_usd: 0 }],
        totalTokensIn: 11196, totalTokensOut: 5, totalCostUsd: 0,
      },
    })
    expect(w.text()).toContain((11196).toLocaleString())
  })
})
