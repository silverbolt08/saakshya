import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactElement } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { AuthContext, makeAuthValue } from '@/lib/auth'
import { CaseContext } from '@/lib/caseContext'
import type { CaseListItem, Role, User } from '@/lib/types'

export const USERS: Record<Role, User> = {
  analyst: { username: 'asha.analyst', display_name: 'Asha Rao (Analyst)', role: 'analyst', clearance: 'dcm_only' },
  reviewer: { username: 'vikram.reviewer', display_name: 'Vikram Sen (Reviewer)', role: 'reviewer', clearance: 'dcm_only' },
  approver: { username: 'meera.approver', display_name: 'Meera Pillai (Approver)', role: 'approver', clearance: 'dcm_only' },
  viewer: { username: 'nina.viewer', display_name: 'Nina Thomas (Viewer)', role: 'viewer', clearance: 'internal' },
}

export const TONBO: CaseListItem = {
  id: 1,
  slug: 'tonbo',
  issuer_name: 'Tonbo Imaging India Limited',
  issue_profile: 'mainboard',
  lifecycle_stage: 'post_anchor',
  as_of: '2026-10-14T12:30:00Z',
  latest_analysis_id: 'a1',
  conclusion: 'BLOCKED',
  provisional: true,
  latest_version: 3,
  latest_state: 'in_review',
}

/** Renders `ui` as a case tab: query client, a fixed signed-in user and the case context. */
export function renderCaseTab(ui: ReactElement, role: Role = 'reviewer', kase = TONBO) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const auth = makeAuthValue(USERS[role], { login: vi.fn(), logout: vi.fn() })
  return render(
    <QueryClientProvider client={client}>
      <AuthContext.Provider value={auth}>
        <CaseContext.Provider value={kase}>
          <MemoryRouter initialEntries={['/tab']}>
            <Routes>
              <Route path="/tab" element={ui} />
            </Routes>
          </MemoryRouter>
        </CaseContext.Provider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  )
}
