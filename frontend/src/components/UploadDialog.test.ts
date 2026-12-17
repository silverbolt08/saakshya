import { buildMeta } from './UploadDialog'

const base = {
  source_owner: ' Public web ',
  confidentiality: 'public' as const,
  version_label: '',
  doc_date: '2026-10-14',
  retrieved_at: '2026-10-14T23:02',
  source_url: ' https://web.archive.org/x ',
  is_synthetic: false,
}

describe('buildMeta', () => {
  it('gives a market snapshot a UTC retrieved_at and its source URL', () => {
    const meta = buildMeta({ ...base, doc_type: 'market_snapshot' })
    expect(meta.retrieved_at).toBe(new Date('2026-10-14T23:02').toISOString())
    expect(meta.retrieved_at).toMatch(/Z$/)
    expect(meta.source_url).toBe('https://web.archive.org/x')
    expect(meta.source_owner).toBe('Public web')
    expect(meta.version_label).toBeNull()
  })

  it('sends neither field for other document types', () => {
    const meta = buildMeta({ ...base, doc_type: 'rhp' })
    expect(meta).not.toHaveProperty('retrieved_at')
    expect(meta).not.toHaveProperty('source_url')
    expect(meta.doc_date).toBe('2026-10-14')
  })
})
