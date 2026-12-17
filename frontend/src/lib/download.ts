import { apiFetchBlob } from './api'

/** The URL of one output file. The server picks the full or the masked pack by clearance. */
export function outputFilePath(slug: string, version: number, name: string): string {
  return `/cases/${encodeURIComponent(slug)}/outputs/${version}/files/${encodeURIComponent(name)}`
}

/** Downloads an output file with the bearer token (a plain link would carry no token). */
export async function downloadOutputFile(slug: string, version: number, name: string): Promise<void> {
  const blob = await apiFetchBlob(outputFilePath(slug, version, name))
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
