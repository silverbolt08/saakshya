import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { ApiError, apiFetch } from '@/lib/api'
import { AuthProvider } from '@/lib/auth'
import { LoginPage } from './LoginPage'

vi.mock('@/lib/api', async (orig) => ({
  ...(await orig<typeof import('@/lib/api')>()),
  apiFetch: vi.fn(),
}))
const mocked = vi.mocked(apiFetch)

function renderLogin() {
  const client = new QueryClient()
  render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <MemoryRouter initialEntries={['/login']}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/cases" element={<p>Cases list</p>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  )
}

async function signIn(username: string, password: string) {
  const user = userEvent.setup()
  await user.type(screen.getByLabelText('Username'), username)
  await user.type(screen.getByLabelText('Password'), password)
  await user.click(screen.getByRole('button', { name: 'Sign in' }))
}

describe('LoginPage', () => {
  beforeEach(() => {
    mocked.mockReset()
  })

  it('shows a plain error when the credentials are wrong', async () => {
    mocked.mockImplementation(async () => {
      throw new ApiError(401, 'invalid credentials')
    })
    renderLogin()
    await signIn('vikram.reviewer', 'wrong')
    expect(await screen.findByText('Invalid username or password')).toBeInTheDocument()
    expect(screen.queryByText('Cases list')).not.toBeInTheDocument()
  })

  it('goes to /cases after a successful sign-in', async () => {
    mocked.mockResolvedValue({
      access_token: 'tok',
      token_type: 'bearer',
      user: { username: 'vikram.reviewer', display_name: 'Vikram Sen (Reviewer)', role: 'reviewer', clearance: 'dcm_only' },
    })
    renderLogin()
    await signIn('vikram.reviewer', 'vikram-demo-pass')
    expect(await screen.findByText('Cases list')).toBeInTheDocument()
    expect(mocked).toHaveBeenCalledWith('/auth/login', expect.objectContaining({ method: 'POST' }))
  })
})
