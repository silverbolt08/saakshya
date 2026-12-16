import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ApiError, apiFetch } from '@/lib/api'
import type { OutputVersion, VersionDiff } from '@/lib/types'
import { renderCaseTab } from '@/test/render'
import { OutputsPage } from './OutputsPage'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const mocked = vi.mocked(apiFetch)

const v = (version: number, state: OutputVersion['state']): OutputVersion => ({
  version, analysis_id: `a${version}`, provider: 'replay', created_at: '2026-12-11T06:00:00Z', state,
  files: [`IC_Note_v${version}.pdf`, `IPO_Working_v${version}.xlsx`],
})
const diff: VersionDiff = {
  case: 'tonbo', from: 2, to: 3, analyses: { before: 'a2', after: 'a3' },
  facts: [{ field_id: 'financial.pat', period: 'FY2026', cause: 12,
            before: { status: 'REVIEW', value: '50.80' }, after: { status: 'OK', value: '50.88' } }],
  metrics: [], rules: [],
  conclusion: { before: { conclusion: 'BLOCKED', provisional: true }, after: { conclusion: 'BLOCKED', provisional: true } },
  exceptions: { added: [], removed: [] }, bid: { before: '10', after: '10' },
  causes: [{ id: 12, action: 'correct', field_id: 'financial.pat', period: 'FY2026',
             actor: 'vikram.reviewer', reason: 'PAT per the audited statement' }],
}

function mockApi(state: OutputVersion['state'], onPost?: (path: string, body: unknown) => unknown) {
  mocked.mockImplementation(async (path: string, init?: RequestInit) => {
    if (init?.method === 'POST') return onPost?.(path, JSON.parse(String(init.body)))
    if (path === '/cases/tonbo/outputs') return [v(2, 'approved'), v(3, state)]
    if (path === '/cases/tonbo/outputs/3/transitions') return []
    if (path === '/cases/tonbo/diff?from=2&to=3') return diff
    throw new Error(`unexpected ${path}`)
  })
}

describe('OutputsPage', () => {
  beforeEach(() => {
    mocked.mockReset()
  })

  it('lists the versions with their state and downloads', async () => {
    mockApi('draft')
    renderCaseTab(<OutputsPage />)
    expect(await screen.findByRole('row', { name: /v3/ })).toHaveTextContent('Draft')
    expect(screen.getByRole('row', { name: /v2/ })).toHaveTextContent('Approved')
    expect(screen.getAllByRole('button', { name: /IC_Note_v3\.pdf/ })).toHaveLength(1)
  })

  it('hides Approve and Return from an analyst', async () => {
    mockApi('in_review')
    renderCaseTab(<OutputsPage />, 'analyst')
    await screen.findByRole('row', { name: /v3/ })
    expect(screen.getByRole('button', { name: 'Regenerate' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Return' })).not.toBeInTheDocument()
  })

  it('offers Submit on a draft and posts it', async () => {
    const posts: unknown[] = []
    mockApi('draft', (_p, body) => {
      posts.push(body)
      return { id: 1, version: 3, action: 'submit', from_state: 'draft', to_state: 'in_review',
               actor: 'asha.analyst', reason: null, created_at: '2026-12-11T06:00:00Z' }
    })
    renderCaseTab(<OutputsPage />, 'analyst')
    await userEvent.click(await screen.findByRole('button', { name: 'Submit' }))
    await waitFor(() => expect(posts).toEqual([{ action: 'submit' }]))
  })

  it('shows a 409 maker-checker refusal verbatim', async () => {
    mockApi('in_review', () => {
      throw new ApiError(409, 'maker-checker: meera.approver authored override 12')
    })
    renderCaseTab(<OutputsPage />, 'approver')
    await userEvent.click(await screen.findByRole('button', { name: 'Approve' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'maker-checker: meera.approver authored override 12',
    )
  })

  it('keeps Return disabled until a reason is written', async () => {
    mockApi('in_review')
    renderCaseTab(<OutputsPage />, 'approver')
    const ret = await screen.findByRole('button', { name: 'Return' })
    expect(ret).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Reason for returning'), '   ')
    expect(ret).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Reason for returning'), 'Check PAT')
    expect(ret).toBeEnabled()
  })

  it('posts a regenerate with the optional bid as a string', async () => {
    const posts: Array<[string, unknown]> = []
    mockApi('approved', (p, body) => {
      posts.push([p, body])
      return { version: 4, analysis_id: 'a4' }
    })
    renderCaseTab(<OutputsPage />, 'reviewer')
    await userEvent.type(await screen.findByLabelText(/Bid/), '15')
    await userEvent.click(screen.getByRole('button', { name: 'Regenerate' }))
    await waitFor(() => expect(posts).toEqual([['/cases/tonbo/regenerate', { bid_amount: '15' }]]))
  })

  it('keeps exactly one workflow card after a regenerate adds a version', async () => {
    let list = [v(2, 'approved'), v(3, 'approved')]
    mocked.mockImplementation(async (path: string, init?: RequestInit) => {
      if (init?.method === 'POST') {
        list = [...list, v(4, 'draft')]
        return { version: 4, analysis_id: 'a4' }
      }
      if (path === '/cases/tonbo/outputs') return list
      if (path.endsWith('/transitions')) return []
      throw new Error(`unexpected ${path}`)
    })
    const errors = vi.spyOn(console, 'error').mockImplementation(() => {})
    renderCaseTab(<OutputsPage />, 'reviewer')
    expect(await screen.findByRole('region', { name: 'Review workflow' })).toHaveTextContent('v3')
    await userEvent.click(screen.getByRole('button', { name: 'Regenerate' }))
    await screen.findByRole('row', { name: 'v4' })
    await waitFor(() => expect(screen.getAllByRole('region', { name: 'Review workflow' })).toHaveLength(1))
    expect(screen.getByRole('region', { name: 'Review workflow' })).toHaveTextContent('Workflow · v4')
    const dupes = errors.mock.calls.filter((c) => String(c[0]).includes('same key'))
    errors.mockRestore()
    expect(dupes).toEqual([])
  })

  it('compares two versions', async () => {
    mockApi('draft')
    renderCaseTab(<OutputsPage />)
    await userEvent.click(await screen.findByRole('button', { name: 'Compare' }))
    expect((await screen.findAllByText('PAT per the audited statement')).length).toBeGreaterThan(0)
  })
})
