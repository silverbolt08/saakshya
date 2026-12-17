import { render, screen } from '@testing-library/react'
import { SegmentBar } from './SegmentBar'

describe('SegmentBar', () => {
  it('names the counts in its accessible label', () => {
    render(<SegmentBar segments={['pass', 'pass', 'fail', 'na', 'na']} />)
    expect(
      screen.getByRole('img', { name: '2 of 5 gates passed, 1 failed, 2 not applicable' }),
    ).toBeInTheDocument()
  })

  it('takes a custom label', () => {
    render(<SegmentBar segments={['pass']} label="Gate summary" />)
    expect(screen.getByRole('img', { name: 'Gate summary' })).toBeInTheDocument()
  })
})
