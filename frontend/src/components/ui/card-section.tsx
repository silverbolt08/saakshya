import type { ReactNode } from 'react'

/** A titled white panel on the mist page. The icon is decorative; the title names the panel. */
export function SectionCard({
  title,
  icon,
  action,
  children,
  className = '',
}: {
  title: string
  icon?: ReactNode
  action?: ReactNode
  children: ReactNode
  className?: string
}) {
  const id = `section-${title.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`
  return (
    <section aria-labelledby={id} className={`rounded-xl bg-white shadow-card ${className}`}>
      <header className="flex items-center gap-2 border-b border-border/70 px-5 py-3">
        {icon && <span aria-hidden className="text-jade [&>svg]:size-4">{icon}</span>}
        <h2 id={id} className="flex-1 font-heading text-[1.05rem] text-ink">
          {title}
        </h2>
        {action}
      </header>
      <div className="px-5 py-4">{children}</div>
    </section>
  )
}
