import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { apiFetch } from '@/lib/api'
import type { PolicyReport, RuleResult } from '@/lib/types'
import { renderCaseTab } from '@/test/render'
import { PolicyPage } from './PolicyPage'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const mocked = vi.mocked(apiFetch)
const M = 'Masked – DCM-only'

const rule = (over: Partial<RuleResult>): RuleResult => ({
  rule_id: 'IP/EQ/4.2.3', title: 'Profitable track record', status: 'PASS',
  measure_display: 'FY2024 10.00; FY2025 20.00; FY2026 92.41', threshold: null,
  comparator: 'all_positive', reasons: ['restated PAT above zero in FY2024, FY2025, FY2026'],
  inputs: [], near_limit: false, kind: 'check', utilisation_pct: null, ...over,
})
const saved: PolicyReport = {
  conclusion: 'BLOCKED', provisional: true,
  reasons: ['IP/EQ/4.2.1 MANUAL_REVIEW: rating not parseable'],
  interim_loss: 'Q1FY2027: -17.74 crore',
  results: [
    rule({ rule_id: 'IP/EQ/4.2.1', title: 'Minimum credit rating', status: 'MANUAL_REVIEW',
           measure_display: 'BBB+', threshold: 'BBB-', comparator: 'rating_at_least',
           reasons: ['rating not parseable'] }),
    rule({}),
    rule({ rule_id: 'IP/EQ/4.3.1', title: 'Industry exposure', status: 'PASS', measure_display: '48',
           threshold: '50', comparator: '<=', near_limit: true, utilisation_pct: '96.00',
           reasons: ['existing 38 + bid 10 = 48 within the <= 50 crore test', 'headroom 2 crore'] }),
    rule({ rule_id: 'IP/EQ/4.4.2', title: 'Annual IPO limit', kind: 'limit', status: 'PASS',
           measure_display: '222', threshold: '300', comparator: '<=', utilisation_pct: '74.00',
           reasons: ['existing 212 + bid 10 = 222 within the <= 300 crore test'] }),
  ],
}
const maskedReport: PolicyReport = {
  ...saved,
  reasons: [M],
  results: saved.results.map((r) => ({
    ...r, measure_display: M, threshold: M, reasons: [M], near_limit: false,
    utilisation_pct: r.comparator === '<=' ? M : null,
  })),
}
const whatIf: PolicyReport = {
  conclusion: 'BLOCKED', provisional: true, reasons: [], interim_loss: null,
  results: saved.results.map((r) =>
    r.rule_id === 'IP/EQ/4.3.1'
      ? { ...r, status: 'FAIL', measure_display: '53', near_limit: false, utilisation_pct: undefined,
          kind: undefined, reasons: ['existing 38 + bid 15 = 53 exceeds the limit of 50 crore'] }
      : { ...r, utilisation_pct: undefined, kind: undefined },
  ),
}

function mockApi(report: PolicyReport) {
  mocked.mockImplementation(async (path: string) => {
    if (path === '/cases/tonbo/policy') return report
    if (path === '/cases/tonbo/what-if') return whatIf
    throw new Error(`unexpected ${path}`)
  })
}

describe('PolicyPage', () => {
  beforeEach(() => {
    mocked.mockReset()
    mockApi(saved)
  })

  it('states the conclusion as provisional with its reasons', async () => {
    renderCaseTab(<PolicyPage />)
    const banner = await screen.findByRole('status')
    expect(banner).toHaveTextContent('BLOCKED (provisional – rules not signed off)')
    expect(banner).toHaveTextContent('IP/EQ/4.2.1 MANUAL_REVIEW: rating not parseable')
  })

  it('lists every rule with status, measure, threshold, near-limit and a server-driven gauge', async () => {
    renderCaseTab(<PolicyPage />)
    const row = (await screen.findByText('Industry exposure')).closest('article') as HTMLElement
    expect(within(row).getByText('Pass')).toBeInTheDocument()
    expect(within(row).getByText(/near limit/i)).toBeInTheDocument()
    const gauge = within(row).getByRole('meter')
    expect(gauge).toHaveAttribute('aria-valuetext', '96.00% of the limit used')
    expect(within(row).getByText('96.00%')).toBeInTheDocument()
    expect(screen.getAllByRole('meter')).toHaveLength(2) // only the <= limit tests
    expect(screen.getByText('Profitable track record')).toBeInTheDocument()
  })

  it('posts a what-if bid as a string and shows its statuses beside the saved ones', async () => {
    renderCaseTab(<PolicyPage />)
    const input = await screen.findByLabelText(/proposed bid/i)
    await userEvent.type(input, '15')
    await userEvent.click(screen.getByRole('button', { name: /run what-if/i }))
    await waitFor(() =>
      expect(mocked).toHaveBeenCalledWith('/cases/tonbo/what-if', expect.objectContaining({ method: 'POST' })),
    )
    const call = mocked.mock.calls.find(([p]) => p === '/cases/tonbo/what-if')
    expect(JSON.parse(call?.[1]?.body as string)).toEqual({ bid_amount: '15' })
    const row = screen.getByText('Industry exposure').closest('article') as HTMLElement
    expect(await within(row).findByTestId('what-if-status')).toHaveTextContent('Fail')
    expect(within(row).getByText('Pass')).toBeInTheDocument()
  })

  it('refuses a bid that is not a decimal amount before any request', async () => {
    renderCaseTab(<PolicyPage />)
    await userEvent.type(await screen.findByLabelText(/proposed bid/i), 'abc')
    await userEvent.click(screen.getByRole('button', { name: /run what-if/i }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/decimal amount/i)
    expect(mocked).not.toHaveBeenCalledWith('/cases/tonbo/what-if', expect.anything())
  })

  it('gives a viewer no what-if form and shows masked values as masked', async () => {
    mockApi(maskedReport)
    renderCaseTab(<PolicyPage />, 'viewer')
    const row = (await screen.findByText('Industry exposure')).closest('article') as HTMLElement
    expect(within(row).getAllByTitle('Visible to the DCM desk only').length).toBeGreaterThanOrEqual(3)
    expect(within(row).queryByRole('meter')).not.toBeInTheDocument()
    expect(screen.queryByLabelText(/proposed bid/i)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /run what-if/i })).not.toBeInTheDocument()
  })

  it('never uses recommendation wording', async () => {
    const { container } = renderCaseTab(<PolicyPage />)
    await screen.findByText('Industry exposure')
    expect(container.textContent).not.toMatch(/invest|recommend/i)
  })
})
