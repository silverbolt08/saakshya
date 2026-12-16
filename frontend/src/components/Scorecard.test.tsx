import { render, screen } from '@testing-library/react'
import type { Scorecard as Card, ScoreItem } from '@/lib/types'
import { Scorecard } from './Scorecard'

const item = (over: Partial<ScoreItem>): ScoreItem => ({
  id: 'recalc', rubric: 'Numerical accuracy', label: 'Working recalculation mismatches',
  value: '133 formulas, 0 mismatches', target: '0 (both tiers)', status: 'pass', detail: 'pycel', ...over,
})
const card = (verified: boolean): Card => ({
  generated_at: '2026-12-14T17:09:44Z',
  gold_verified: { tonbo: verified },
  cases: {
    tonbo: {
      items: [
        item({ id: 'extraction', rubric: 'Extraction accuracy', label: 'Extraction accuracy (UNVERIFIED GOLD)',
               value: '79.1% (117/148)', target: '≥ 95%', status: 'info' }),
        item({}),
        item({ id: 'determinism', rubric: 'Reliability', label: 'Two replay runs produce the same content',
               value: 'differs', target: 'identical', status: 'fail' }),
      ],
    },
  },
})

describe('Scorecard', () => {
  it('shows rubric, item, value, target and a status chip per item', () => {
    render(<Scorecard card={card(true)} slug="tonbo" />)
    const row = screen.getByText('Working recalculation mismatches').closest('tr') as HTMLElement
    expect(row).toHaveTextContent('Numerical accuracy')
    expect(row).toHaveTextContent('133 formulas, 0 mismatches')
    expect(row).toHaveTextContent('0 (both tiers)')
    expect(row.querySelector('[data-score="pass"]')).toHaveTextContent('Pass')
    expect(document.querySelector('[data-score="fail"]')).toHaveTextContent('Fail')
  })

  it('labels the info status UNVERIFIED GOLD while the gold set is unverified', () => {
    render(<Scorecard card={card(false)} slug="tonbo" />)
    expect(document.querySelector('[data-score="info"]')).toHaveTextContent('UNVERIFIED GOLD')
    expect(screen.getByRole('note')).toHaveTextContent(/not been hand-checked/)
  })

  it('says when the case has no scorecard rows', () => {
    render(<Scorecard card={card(true)} slug="govindah" />)
    expect(screen.getByText(/No scorecard rows for this case/)).toBeInTheDocument()
  })
})
