import { createContext, useContext } from 'react'
import type { CaseListItem } from './types'

/** The case the workspace has open; provided by CaseLayout to every tab. */
export const CaseContext = createContext<CaseListItem | null>(null)

export function useCase(): CaseListItem {
  const c = useContext(CaseContext)
  if (!c) throw new Error('useCase must be used inside a case')
  return c
}
