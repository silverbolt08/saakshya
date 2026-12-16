import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { apiFetch } from '@/lib/api'
import { conflictFact, rhpDoc } from '@/test/fixtures'
import { renderCaseTab } from '@/test/render'
import { ConflictsPage } from './ConflictsPage'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const pdfPane = vi.fn()
vi.mock('@/components/PdfPane', () => ({
  PdfPane: (props: unknown) => {
    pdfPane(props)
    return <div data-testid="pdf-pane" />
  },
}))
const mocked = vi.mocked(apiFetch)

describe('ConflictsPage', () => {
  beforeEach(() => {
    mocked.mockReset()
    pdfPane.mockReset()
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases/tonbo/facts?status=CONFLICT') return [conflictFact]
      if (path === '/cases/1/documents') return [rhpDoc]
      throw new Error(`unexpected ${path}`)
    })
  })

  it('shows the alternatives side by side with rank, page and a highlighted thumbnail', async () => {
    renderCaseTab(<ConflictsPage />)
    const card = await screen.findByRole('article', { name: /total borrowings/i })
    const alts = within(card).getAllByRole('listitem')
    expect(alts).toHaveLength(2)
    expect(within(alts[0]).getByText('₹ 956.26 crore')).toBeInTheDocument()
    expect(within(alts[0]).getByText(/rank 1/i)).toBeInTheDocument()
    expect(within(alts[0]).getByText('RHP p.396')).toBeInTheDocument()
    expect(within(alts[0]).getByText(/suggestion only/i)).toBeInTheDocument()
    expect(within(alts[1]).getByText(/rank 2/i)).toBeInTheDocument()
    expect(within(alts[1]).queryByText(/suggestion only/i)).not.toBeInTheDocument()
    expect(await within(card).findAllByTestId('pdf-pane')).toHaveLength(2)
    expect(pdfPane).toHaveBeenCalledWith(
      expect.objectContaining({ documentId: 7, pageNo: 401, width: 320, boxes: conflictFact.alternatives[1].highlight }),
    )
  })

  it('opens the resolver for a reviewer', async () => {
    renderCaseTab(<ConflictsPage />)
    await userEvent.click(await screen.findByRole('button', { name: /resolve/i }))
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    expect(screen.getAllByRole('radio')).toHaveLength(3)
  })

  it('gives a viewer no Resolve button', async () => {
    renderCaseTab(<ConflictsPage />, 'viewer')
    await screen.findByRole('article', { name: /total borrowings/i })
    expect(screen.queryByRole('button', { name: /resolve/i })).not.toBeInTheDocument()
  })
})

describe('ConflictsPage after a resolution', () => {
  it('says the resolution applies at the next regenerate', async () => {
    mocked.mockReset()
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases/tonbo/facts?status=CONFLICT') return [conflictFact]
      if (path === '/cases/1/documents') return [rhpDoc]
      if (path === '/cases/tonbo/overrides') return { id: 9 }
      throw new Error(`unexpected ${path}`)
    })
    renderCaseTab(<ConflictsPage />)
    await userEvent.click(await screen.findByRole('button', { name: /resolve/i }))
    await userEvent.click(await screen.findByRole('radio', { name: /956\.26/ }))
    await userEvent.type(screen.getByLabelText(/reason/i), 'Matches the audited balance sheet')
    await userEvent.click(screen.getByRole('button', { name: /resolve conflict/i }))
    expect(await screen.findByText(/Regenerate to apply corrections to the outputs\./)).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})
