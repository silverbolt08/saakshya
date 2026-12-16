import { ApiError, apiFetch, getToken, setOnUnauthorized, setToken } from './api'

function respond(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('apiFetch', () => {
  let fetchMock: ReturnType<typeof vi.fn>
  beforeEach(() => {
    fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    setOnUnauthorized(() => {})
  })

  it('prefixes /api and adds the Bearer header from the stored token', async () => {
    setToken('tok-123')
    fetchMock.mockResolvedValue(respond(200, { ok: true }))
    await apiFetch('/cases')
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/cases')
    expect(new Headers(init.headers).get('Authorization')).toBe('Bearer tok-123')
  })

  it('keeps the token in sessionStorage under saakshya.token', () => {
    setToken('abc')
    expect(sessionStorage.getItem('saakshya.token')).toBe('abc')
    expect(getToken()).toBe('abc')
    setToken(null)
    expect(getToken()).toBeNull()
  })

  it('on 401 clears the token and calls onUnauthorized', async () => {
    setToken('expired')
    const handler = vi.fn()
    setOnUnauthorized(handler)
    fetchMock.mockResolvedValue(respond(401, { detail: 'not authenticated' }))
    await expect(apiFetch('/auth/me')).rejects.toMatchObject({ status: 401 })
    expect(getToken()).toBeNull()
    expect(handler).toHaveBeenCalledTimes(1)
  })

  it('does not call onUnauthorized for a failed login', async () => {
    const handler = vi.fn()
    setOnUnauthorized(handler)
    fetchMock.mockResolvedValue(respond(401, { detail: 'invalid credentials' }))
    await expect(apiFetch('/auth/login', { method: 'POST', body: '{}' })).rejects.toMatchObject({
      status: 401,
      detail: 'invalid credentials',
    })
    expect(handler).not.toHaveBeenCalled()
  })

  it('throws an ApiError with the detail on 422', async () => {
    fetchMock.mockResolvedValue(respond(422, { detail: 'reason must not be blank' }))
    const err = (await apiFetch('/x', { method: 'POST' }).catch((e) => e)) as ApiError
    expect(err).toBeInstanceOf(ApiError)
    expect(err.status).toBe(422)
    expect(err.detail).toBe('reason must not be blank')
  })

  it('passes JSON through untouched and never parses amount strings', async () => {
    const body = { value: 1234.5, amount: '0092.410', result: '38.00' }
    fetchMock.mockResolvedValue(respond(200, body))
    const out = await apiFetch<typeof body>('/cases/tonbo/facts')
    expect(out).toEqual(body)
    expect(typeof out.amount).toBe('string')
    expect(out.amount).toBe('0092.410')
    expect(out.value).toBe(1234.5)
  })
})
