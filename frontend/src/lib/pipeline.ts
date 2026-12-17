/** The New IPO pipeline's stages, in run order, with the names people see. */
export const STAGE_LABELS: Record<string, string> = {
  register: 'Register documents',
  parse: 'Read and OCR',
  extract: 'Extract and verify',
  analyse: 'Analyse at your bid',
  render: 'Write the outputs',
  score: 'Score',
}

export function stageLabel(name: string | null | undefined): string {
  return name ? (STAGE_LABELS[name] ?? name) : ''
}
