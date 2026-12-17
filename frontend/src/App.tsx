import { Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom'
import { useAuth } from '@/lib/auth'
import { AuditPage } from '@/pages/AuditPage'
import { CaseLayout } from '@/pages/CaseLayout'
import { CasesPage } from '@/pages/CasesPage'
import { ConflictsPage } from '@/pages/ConflictsPage'
import { DashboardPage } from '@/pages/DashboardPage'
import { DocumentsPage } from '@/pages/DocumentsPage'
import { FieldsPage } from '@/pages/FieldsPage'
import { LoginPage } from '@/pages/LoginPage'
import { MetricsPage } from '@/pages/MetricsPage'
import { NewIpoPage } from '@/pages/NewIpoPage'
import { NotePage } from '@/pages/NotePage'
import { OutputsPage } from '@/pages/OutputsPage'
import { PipelineRunPage } from '@/pages/PipelineRunPage'
import { PolicyPage } from '@/pages/PolicyPage'

function RequireAuth() {
  const { user, checking } = useAuth()
  const location = useLocation()
  if (checking) return <p className="p-8 text-sm text-slate">Checking your session…</p>
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  return <Outlet />
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<RequireAuth />}>
        <Route path="/cases" element={<CasesPage />} />
        <Route path="/cases/new" element={<NewIpoPage />} />
        <Route path="/runs/:jobId" element={<PipelineRunPage />} />
        <Route path="/cases/:slug" element={<CaseLayout />}>
          <Route index element={<Navigate to="dashboard" replace />} />
          <Route path="dashboard" element={<DashboardPage />} />
          <Route path="documents" element={<DocumentsPage />} />
          <Route path="fields" element={<FieldsPage />} />
          <Route path="conflicts" element={<ConflictsPage />} />
          <Route path="metrics" element={<MetricsPage />} />
          <Route path="policy" element={<PolicyPage />} />
          <Route path="note" element={<NotePage />} />
          <Route path="outputs" element={<OutputsPage />} />
          <Route path="audit" element={<AuditPage />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/cases" replace />} />
    </Routes>
  )
}
