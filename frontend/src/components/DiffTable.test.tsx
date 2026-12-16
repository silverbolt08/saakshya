import { render, screen, within } from '@testing-library/react'
import type { VersionDiff } from '@/lib/types'
import { DiffTable } from './DiffTable'

const M = 'Masked – DCM-only'
const diff: VersionDiff = {
  case: 'tonbo', from: 3, to: 4, analyses: { before: 'a3', after: 'a4' },
  facts: [
    { field_id: 'financial.pat', period: 'FY2026', cause: 12,
      before: { status: 'REVIEW', value: '50.80' }, after: { status: 'OK', value: '50.88' } },
    { field_id: 'financial.ebitda', period: 'FY2025', cause: null,
      before: { status: 'OK', value: '139.06' }, after: null },
  ],
  metrics: [{ metric_id: 'valuation.pat_margin', period: 'FY2026', before: '14.01', after: '14.03' }],
  rules: [{ rule_id: 'IP/EQ/4.3.1', before: { status: 'PASS', measure: '48.00' }, after: { status: 'FAIL', measure: '53.00' } }],
  conclusion: { before: { conclusion: 'BLOCKED', provisional: true }, after: { conclusion: 'BREACH', provisional: true } },
  exceptions: {
    added: [{ category: 'policy_breach', severity: 'high', hard_block: true, entity_type: 'rule',
              entity_id: 'IP/EQ/4.3.1', period: null, message: 'IP/EQ/4.3.1 FAIL' }],
    removed: [],
  },
  bid: { before: M, after: M },
  causes: [{ id: 12, action: 'correct', field_id: 'financial.pat', period: 'FY2026',
             actor: 'vikram.reviewer', reason: 'PAT per the audited statement' }],
}

describe('DiffTable', () => {
  it('renders each changed fact with the cause override’s actor and reason', () => {
    render(<DiffTable diff={diff} />)
    const facts = within(screen.getByRole('table', { name: 'Changed facts' }))
    const row = facts.getByText('financial.pat').closest('tr') as HTMLElement
    expect(row).toHaveTextContent('50.80')
    expect(row).toHaveTextContent('50.88')
    expect(row).toHaveTextContent('vikram.reviewer')
    expect(row).toHaveTextContent('PAT per the audited statement')
    expect(facts.getByText('financial.ebitda').closest('tr')).toHaveTextContent('Not in this version')
    expect(screen.getByRole('list', { name: 'Corrections applied' })).toHaveTextContent(
      '#12 Correct financial.pat @ FY2026 by vikram.reviewer',
    )
  })

  it('lists changed metrics, rules, the conclusion, exceptions and a masked bid', () => {
    render(<DiffTable diff={diff} />)
    expect(screen.getByText('valuation.pat_margin').closest('tr')).toHaveTextContent('14.03')
    expect(screen.getByText('IP/EQ/4.3.1', { selector: 'td' }).closest('tr')).toHaveTextContent('53.00')
    expect(screen.getByTestId('diff-conclusion')).toHaveTextContent('BLOCKED → BREACH')
    expect(screen.getByText('IP/EQ/4.3.1 FAIL')).toBeInTheDocument()
    expect(screen.getAllByText(M).length).toBeGreaterThan(0)
  })
})
