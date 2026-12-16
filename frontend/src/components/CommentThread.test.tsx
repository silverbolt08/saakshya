import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { apiFetch } from '@/lib/api'
import type { Comment } from '@/lib/types'
import { renderCaseTab } from '@/test/render'
import { CommentThread } from './CommentThread'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const mocked = vi.mocked(apiFetch)
const LIST = '/cases/tonbo/comments?entity_type=field&entity_id=financial.pat'
const comments: Comment[] = [
  { id: 1, entity_type: 'field', entity_id: 'financial.pat', period: 'FY2026', body: 'Matches the audited PAT',
    actor: 'vikram.reviewer', created_at: '2026-12-10T06:30:00Z' },
  { id: 2, entity_type: 'field', entity_id: 'financial.pat', period: 'FY2025', body: 'Other year',
    actor: 'asha.analyst', created_at: '2026-12-10T07:00:00Z' },
]

describe('CommentThread', () => {
  beforeEach(() => {
    mocked.mockReset()
    mocked.mockImplementation(async (path: string, init?: RequestInit) => {
      if (path === LIST) return comments
      if (path === '/cases/tonbo/comments' && init?.method === 'POST') return { ...comments[0], id: 3 }
      throw new Error(`unexpected ${path}`)
    })
  })

  it('lists the comments of this period with actor and IST time', async () => {
    renderCaseTab(<CommentThread entityType="field" entityId="financial.pat" period="FY2026" />)
    expect(await screen.findByText('Matches the audited PAT')).toBeInTheDocument()
    expect(screen.getByText('vikram.reviewer')).toBeInTheDocument()
    expect(screen.getByText('10 Dec 2026, 12:00 IST')).toBeInTheDocument()
    expect(screen.queryByText('Other year')).not.toBeInTheDocument()
  })

  it('posts a comment for a user who may comment', async () => {
    renderCaseTab(<CommentThread entityType="field" entityId="financial.pat" period="FY2026" />, 'analyst')
    await screen.findByText('Matches the audited PAT')
    const send = screen.getByRole('button', { name: /add comment/i })
    expect(send).toBeDisabled()
    await userEvent.type(screen.getByLabelText(/new comment/i), 'Check the note 12 restatement')
    await userEvent.click(send)
    await waitFor(() =>
      expect(mocked).toHaveBeenCalledWith('/cases/tonbo/comments', expect.objectContaining({ method: 'POST' })),
    )
    const call = mocked.mock.calls.find(([, i]) => i?.method === 'POST')
    expect(JSON.parse(call?.[1]?.body as string)).toEqual({
      entity_type: 'field', entity_id: 'financial.pat', period: 'FY2026', body: 'Check the note 12 restatement',
    })
  })

  it('is read-only for a viewer', async () => {
    renderCaseTab(<CommentThread entityType="field" entityId="financial.pat" period="FY2026" />, 'viewer')
    expect(await screen.findByText('Matches the audited PAT')).toBeInTheDocument()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /add comment/i })).not.toBeInTheDocument()
    expect(screen.getByText(/read-only/i)).toBeInTheDocument()
  })
})
