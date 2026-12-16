import { render, screen, within } from '@testing-library/react'
import { GateBreakdown } from './GateBreakdown'
import type { Gate } from '@/lib/types'

const gates: Gate[] = [
  { gate: 1, result: 'pass', detail: 'quote found on page' },
  { gate: 2, result: 'pass', detail: 'every number in the quote' },
  { gate: 3, result: 'fail', detail: 'column period FY2025 != FY2026' },
  { gate: 4, result: 'n/a', detail: 'no validator for this field' },
  { gate: 5, result: 'pass', detail: 'llm agrees on p.312' },
]

describe('GateBreakdown', () => {
  it('renders five gate rows with tick, cross and n/a', () => {
    render(<GateBreakdown gates={gates} />)
    const rows = screen.getAllByRole('listitem')
    expect(rows).toHaveLength(5)
    expect(within(rows[0]).getByText('Gate 1')).toBeInTheDocument()
    expect(within(rows[0]).getByText('✓')).toBeInTheDocument()
    expect(within(rows[2]).getByText('✗')).toBeInTheDocument()
    expect(within(rows[3]).getByText('n/a')).toBeInTheDocument()
    expect(within(rows[3]).getByText('no validator for this field')).toBeInTheDocument()
  })

  it('states confidence as gates passed out of five', () => {
    render(<GateBreakdown gates={gates} gatesPassed={4} />)
    expect(screen.getByText(/Confidence = gates passed \(4\/5\)/)).toBeInTheDocument()
    expect(screen.getByText('review')).toHaveAttribute('aria-current', 'true')
  })
})
