import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { defineComponent, h } from 'vue'
import { mount } from '@vue/test-utils'
import { useSSE } from './useSSE'

class FakeEventSource {
  static instances = []
  constructor(url) {
    this.url = url
    this.listeners = {}
    this.closed = false
    FakeEventSource.instances.push(this)
  }
  addEventListener(evt, fn) {
    (this.listeners[evt] ||= []).push(fn)
  }
  emit(evt, data) {
    for (const fn of (this.listeners[evt] || [])) {
      fn({ data: JSON.stringify(data) })
    }
  }
  emitRaw(evt) {
    for (const fn of (this.listeners[evt] || [])) {
      fn({})
    }
  }
  close() { this.closed = true }
}

beforeEach(() => {
  FakeEventSource.instances = []
  vi.stubGlobal('EventSource', FakeEventSource)
  vi.useFakeTimers()
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

function host(setupFn) {
  return mount(defineComponent({ setup: setupFn, render: () => h('div') }))
}

describe('useSSE', () => {
  it('parses JSON and dispatches handlers', () => {
    const onToken = vi.fn()
    host(() => useSSE('/x', { token: onToken }))
    const es = FakeEventSource.instances[0]
    es.emit('token', { member_id: 'm1', text: 'hi' })
    expect(onToken).toHaveBeenCalledWith({ member_id: 'm1', text: 'hi' }, expect.any(Object))
  })

  it('reconnects with exponential backoff after error', () => {
    host(() => useSSE('/x', {}))
    const es1 = FakeEventSource.instances[0]
    es1.emitRaw('error')
    expect(es1.closed).toBe(true)
    expect(FakeEventSource.instances.length).toBe(1)
    // First retry is at 500ms.
    vi.advanceTimersByTime(499)
    expect(FakeEventSource.instances.length).toBe(1)
    vi.advanceTimersByTime(1)
    expect(FakeEventSource.instances.length).toBe(2)

    // Second error → next backoff is 1000ms.
    const es2 = FakeEventSource.instances[1]
    es2.emitRaw('error')
    vi.advanceTimersByTime(999)
    expect(FakeEventSource.instances.length).toBe(2)
    vi.advanceTimersByTime(1)
    expect(FakeEventSource.instances.length).toBe(3)
  })

  it('does not reconnect after close()', () => {
    let closeFn
    host(() => {
      const sse = useSSE('/x', {})
      closeFn = sse.close
      return {}
    })
    closeFn()
    const es1 = FakeEventSource.instances[0]
    expect(es1.closed).toBe(true)
    es1.emitRaw('error')
    vi.advanceTimersByTime(10000)
    expect(FakeEventSource.instances.length).toBe(1)
  })

  it('resets backoff after successful reopen', () => {
    host(() => useSSE('/x', {}))
    const es1 = FakeEventSource.instances[0]
    es1.emitRaw('error')
    vi.advanceTimersByTime(500)
    const es2 = FakeEventSource.instances[1]
    es2.emitRaw('open') // success
    es2.emitRaw('error')
    // Back to 500ms after a successful open.
    vi.advanceTimersByTime(500)
    expect(FakeEventSource.instances.length).toBe(3)
  })

  it('gives up with status error after 10 consecutive failures', () => {
    let status
    host(() => { status = useSSE('/x', {}).status; return {} })
    for (let i = 0; i < 10; i++) {
      FakeEventSource.instances.at(-1).emitRaw('error')
      vi.advanceTimersByTime(8000)
    }
    expect(FakeEventSource.instances.length).toBe(11)
    FakeEventSource.instances.at(-1).emitRaw('error')
    vi.advanceTimersByTime(60000)
    expect(FakeEventSource.instances.length).toBe(11)
    expect(status.value).toBe('error')
  })

  it('stops reconnecting when shouldReconnect resolves false', async () => {
    let status
    const check = vi.fn(async () => false)
    host(() => { status = useSSE('/x', {}, check).status; return {} })
    FakeEventSource.instances[0].emitRaw('error')
    await vi.runAllTimersAsync()
    expect(check).toHaveBeenCalledOnce()
    expect(FakeEventSource.instances.length).toBe(1)
    expect(status.value).toBe('closed')
  })

  it('reconnects when shouldReconnect resolves true', async () => {
    host(() => useSSE('/x', {}, async () => true))
    FakeEventSource.instances[0].emitRaw('error')
    await vi.advanceTimersByTimeAsync(500)
    expect(FakeEventSource.instances.length).toBe(2)
  })
})
