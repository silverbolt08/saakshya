import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { apiFetch } from '@/lib/api'
import { AuthContext, makeAuthValue } from '@/lib/auth'
import type { PipelineRun, PipelineStage } from '@/lib/types'
import { USERS } from '@/test/render'
import { PipelineRunPage } from './PipelineRunPage'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const mocked = vi.mocked(apiFetch)

const NAMES = ['register', 'parse', 'extract', 'analyse', 'render', 'score']
const stage = (name: string, status: PipelineStage['status'], detail: string | null = null): PipelineStage => ({
  name, status, detail, started_at: status === 'waiting' ? null : '2026-12-17T10:00:00Z',
  finished_at: status === 'done' || status === 'failed' ? '2026-12-17T10:05:00Z' : null,
})
const run = (status: PipelineRun['status'], stages: PipelineStage[]): PipelineRun => ({
  job_id: 9, slug: 'acme', issuer_name: 'Acme Widgets Limited', provider: 'ollama', bid: '10', status,
  stages, created_by: 'asha.analyst', created_at: '2026-12-17T10:00:00Z', updated_at: '2026-12-17T10:06:00Z',
  case_exists: true, log: [{ at: '2026-12-17T10:00:00Z', action: 'pipeline.job_created', detail: null }],
})

function show(job: PipelineRun) {
  mocked.mockImplementation(async (path: string) => {
    if (path === '/pipeline/runs/9') return job
    throw new Error(`unexpected ${path}`)
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <AuthContext.Provider value={makeAuthValue(USERS.analyst, { login: vi.fn(), logout: vi.fn() })}>
        <MemoryRouter initialEntries={['/runs/9']}>
          <Routes>
            <Route path="/runs/:jobId" element={<PipelineRunPage />} />
          </Routes>
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  )
}

describe('PipelineRunPage', () => {
  beforeEach(() => {
    mocked.mockReset()
  })

  it('shows six steps and the running step’s progress', async () => {
    show(run('running', [stage('register', 'done'), stage('parse', 'done'),
      stage('extract', 'running', 'field group 12 of 40'), ...NAMES.slice(3).map((n) => stage(n, 'waiting'))]))
    const steps = await screen.findByRole('list', { name: 'Pipeline stages' })
    expect(within(steps).getAllByRole('listitem')).toHaveLength(6)
    expect(within(steps).getByText('Extract and verify')).toBeInTheDocument()
    expect(within(steps).getByText('field group 12 of 40')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cancel the run' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  })

  it('offers Retry on a failed run', async () => {
    show(run('failed', [stage('register', 'done'), stage('parse', 'done'),
      stage('extract', 'failed', 'RuntimeError: Ollama stopped answering'),
      ...NAMES.slice(3).map((n) => stage(n, 'waiting'))]))
    expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument()
    expect(screen.getByText('RuntimeError: Ollama stopped answering')).toBeInTheDocument()
  })

  it('links to the case when the run succeeded', async () => {
    show(run('succeeded', NAMES.map((n) => stage(n, 'done'))))
    expect(await screen.findByRole('link', { name: 'Open case' })).toHaveAttribute('href', '/cases/acme')
  })
})
