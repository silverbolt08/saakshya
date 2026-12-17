import { Download } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { useCase } from '@/lib/caseContext'
import { downloadOutputFile } from '@/lib/download'

/** One button per output file. The server sends the full pack to the DCM desk and the masked
 * pack to everyone else; a refusal shows inline. */
export function FileDownload({ version, names }: { version: number; names: string[] }) {
  const { slug } = useCase()
  const [error, setError] = useState<string | null>(null)
  if (names.length === 0) return <span className="text-xs text-slate">No files</span>
  return (
    <div className="flex flex-wrap items-center gap-1">
      {names.map((name) => (
        <Button
          key={name}
          type="button"
          variant="outline"
          size="xs"
          onClick={() => {
            setError(null)
            downloadOutputFile(slug, version, name).catch((e: Error) => setError(`${name}: ${e.message}`))
          }}
        >
          <Download aria-hidden="true" />
          {name}
        </Button>
      ))}
      {error && (
        <p role="alert" className="w-full text-xs text-vermilion">
          {error}
        </p>
      )}
    </div>
  )
}
