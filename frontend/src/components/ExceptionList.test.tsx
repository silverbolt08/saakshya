import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { apiFetch } from '@/lib/api'
import type { ExceptionItem } from '@/lib/types'
import { renderCaseTab } from '@/test/render'
import { ExceptionList } from './ExceptionList'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const mocked = vi.mocked(apiFetch)

const exc = (id: number, over: Partial<ExceptionItem> = {}): ExceptionItem => ({
  id, category: 'low_confidence', severity: 'medium', hard_block: false, entity_type: 'field',
  entity_id: `field.${id}`, period: 'FY2026', message: `message ${id}`, dismissal: null, ...over,
})
const items = [
  exc(1),
  exc(2),
  exc(3, { category: 'missing_field', severity: 'high', hard_block: true, message: 'anchor.anchor_price missing' }),
  exc(4, { dismissal: { actor: 'vikram.reviewer', reason: 'seen', ts: '2026-12-10T06:30:00Z', carried_from: null } }),
]

describe('ExceptionList', () => {
  beforeEach(() => {
    mocked.mockReset()
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases/tonbo/exceptions') return items
      if (path === '/cases/tonbo/exceptions/dismiss') return []
      throw new Error(`unexpected ${path}`)
    })
  })

  it('groups by category with hard blocks first', async () => {
    renderCaseTab(<ExceptionList />)
    const groups = (await screen.findAllByRole('heading', { level: 4 })).map((h) => h.textContent)
    expect(groups[0]).toMatch(/Missing field/)
    expect(screen.getByText('Dismissed by vikram.reviewer: seen')).toBeInTheDocument()
  })

  it('disables bulk dismiss when a hard block is selected with another', async () => {
    renderCaseTab(<ExceptionList />)
    await userEvent.click(await screen.findByRole('checkbox', { name: /message 1/ }))
    await userEvent.click(screen.getByRole('checkbox', { name: /anchor\.anchor_price missing/ }))
    await userEvent.type(screen.getByLabelText('Reason for dismissal'), 'Checked by hand')
    const btn = screen.getByRole('button', { name: /Dismiss selected/ })
    expect(btn).toBeDisabled()
    expect(screen.getByTitle('Hard blocks are dismissed one at a time with a reason')).toBeInTheDocument()
  })

  it('dismisses soft exceptions in bulk with a reason', async () => {
    renderCaseTab(<ExceptionList />)
    await userEvent.click(await screen.findByRole('checkbox', { name: /message 1/ }))
    await userEvent.click(screen.getByRole('checkbox', { name: /message 2/ }))
    const btn = screen.getByRole('button', { name: /Dismiss selected/ })
    expect(btn).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Reason for dismissal'), 'Checked by hand')
    await userEvent.click(btn)
    await waitFor(() =>
      expect(mocked).toHaveBeenCalledWith('/cases/tonbo/exceptions/dismiss', expect.objectContaining({
        method: 'POST', body: JSON.stringify({ exception_ids: [1, 2], reason: 'Checked by hand' }),
      })),
    )
  })

  it('shows no selection controls to a viewer', async () => {
    renderCaseTab(<ExceptionList />, 'viewer')
    await screen.findByText('message 1')
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  })
})
