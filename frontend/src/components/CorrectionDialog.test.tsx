import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ApiError, apiFetch } from '@/lib/api'
import { conflictFact, makeFact, rhpDoc } from '@/test/fixtures'
import { renderCaseTab } from '@/test/render'
import { CorrectionDialog } from './CorrectionDialog'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const mocked = vi.mocked(apiFetch)

describe('CorrectionDialog', () => {
  beforeEach(() => {
    mocked.mockReset()
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases/1/documents') return [rhpDoc]
      throw new Error(`unexpected ${path}`)
    })
  })

  it('keeps submit disabled while the reason is blank after trimming', async () => {
    renderCaseTab(<CorrectionDialog fact={makeFact()} mode="verify" onDone={vi.fn()} />)
    const submit = await screen.findByRole('button', { name: /verify value/i })
    expect(submit).toBeDisabled()
    await userEvent.type(screen.getByLabelText(/reason/i), '   ')
    expect(submit).toBeDisabled()
    await userEvent.type(screen.getByLabelText(/reason/i), 'Checked against RHP p.330')
    expect(submit).toBeEnabled()
  })

  it('labels the suggested alternative and pre-selects nothing in resolve mode', async () => {
    renderCaseTab(<CorrectionDialog fact={conflictFact} mode="resolve" onDone={vi.fn()} />)
    const radios = await screen.findAllByRole('radio')
    expect(radios).toHaveLength(3) // two alternatives and "enter a value"
    radios.forEach((r) => expect(r).not.toBeChecked())
    const suggested = screen.getByRole('radio', { name: /956\.26/ })
    expect(suggested.closest('label')?.textContent).toMatch(/suggested/i)
    expect(screen.getByRole('radio', { name: /963\.58/ }).closest('label')?.textContent).not.toMatch(/suggested/i)
    expect(screen.queryByLabelText(/^quote/i)).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('radio', { name: /enter a value/i }))
    expect(screen.getByLabelText(/^quote/i)).toBeInTheDocument()
  })

  it('posts a chosen alternative by candidate id', async () => {
    const onDone = vi.fn()
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases/1/documents') return [rhpDoc]
      if (path === '/cases/tonbo/overrides') return { id: 9 }
      throw new Error(`unexpected ${path}`)
    })
    renderCaseTab(<CorrectionDialog fact={conflictFact} mode="resolve" onDone={onDone} />)
    await userEvent.click(await screen.findByRole('radio', { name: /963\.58/ }))
    await userEvent.type(screen.getByLabelText(/reason/i), 'Audited balance sheet figure')
    await userEvent.click(screen.getByRole('button', { name: /resolve conflict/i }))
    await waitFor(() => expect(onDone).toHaveBeenCalled())
    const call = mocked.mock.calls.find(([p]) => p === '/cases/tonbo/overrides')
    expect(JSON.parse(call?.[1]?.body as string)).toEqual({
      field_id: 'financial.total_borrowings', period: 'FY2024', action: 'resolve',
      reason: 'Audited balance sheet figure', candidate_id: 42,
    })
  })

  it('shows the server 422 detail inline and stays open', async () => {
    const onDone = vi.fn()
    mocked.mockImplementation(async (path: string) => {
      if (path === '/cases/1/documents') return [rhpDoc]
      throw new ApiError(422, 'the value 575.30 is not in the quote')
    })
    renderCaseTab(<CorrectionDialog fact={makeFact()} mode="correct" onDone={onDone} />)
    await userEvent.type(await screen.findByLabelText(/^value/i), '575.30')
    await userEvent.type(screen.getByLabelText(/reason/i), 'Typo in extraction')
    await userEvent.click(screen.getByRole('button', { name: /save correction/i }))
    expect(await screen.findByRole('alert')).toHaveTextContent('the value 575.30 is not in the quote')
    expect(onDone).not.toHaveBeenCalled()
    const call = mocked.mock.calls.find(([p]) => p === '/cases/tonbo/overrides')
    expect(JSON.parse(call?.[1]?.body as string)).toMatchObject({
      action: 'correct', value: '575.30', scale: 'none', document_id: 7, page_no: 330,
      quote: 'Revenue from operations 5,753.10',
    })
  })
})
