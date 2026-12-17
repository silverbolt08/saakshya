/** "Saakshya" with its Devanagari name in saffron, for the dark header bars. */
export function Wordmark({ size = 'base' }: { size?: 'base' | 'lg' }) {
  return (
    <span className="inline-flex items-baseline gap-2">
      <span className={`font-heading text-white ${size === 'lg' ? 'text-2xl' : 'text-[1.05rem]'}`}>
        Saakshya
      </span>
      <span lang="hi" className={`text-saffron ${size === 'lg' ? 'text-lg' : 'text-sm'}`}>
        साक्ष्य
      </span>
    </span>
  )
}
