import { describe, it, expect, vi, afterEach } from 'vitest'
import { api, ApiError } from './api'

afterEach(() => vi.unstubAllGlobals())

function stubFetch(status, body, contentType = 'application/json') {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(body, {
    status, headers: { 'content-type': contentType },
  })))
}

describe('api error handling', () => {
  it('uses FastAPI detail as the message and keeps the status', async () => {
    stubFetch(402, JSON.stringify({ detail: 'Daily spend cap ($5.00) reached' }))
    const err = await api.runCouncil(new FormData()).catch(e => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err.message).toBe('Daily spend cap ($5.00) reached')
    expect(err.status).toBe(402)
  })

  it('falls back to status + raw body when there is no string detail', async () => {
    stubFetch(500, 'boom', 'text/plain')
    const err = await api.getModels().catch(e => e)
    expect(err.message).toBe('HTTP 500: boom')
    expect(err.status).toBe(500)
  })

  it('does not use a non-string detail (422 validation list)', async () => {
    const body = JSON.stringify({ detail: [{ msg: 'field required' }] })
    stubFetch(422, body)
    const err = await api.getModels().catch(e => e)
    expect(err.message).toBe(`HTTP 422: ${body}`)
  })
})
