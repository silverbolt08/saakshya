import { render, screen } from '@testing-library/react'
import { StatTile } from './StatTile'

describe('StatTile', () => {
  it('renders the server strings verbatim', () => {
    render(<StatTile value="117/148 (79.1%)" label="Extraction accuracy" target="≥ 75%" status="info" />)
    expect(screen.getByText('117/148 (79.1%)')).toBeInTheDocument()
    expect(screen.getByText('Extraction accuracy')).toBeInTheDocument()
    expect(screen.getByText('Target ≥ 75%')).toBeInTheDocument()
  })
})
