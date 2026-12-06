import { useRef } from 'react'
import type { ReactNode } from 'react'
import '../../styles/scrollableRegion.css'

// Native buttons make overflow operable without putting a passive region in
// the tab order. They become visible when reached with the keyboard.
export function ScrollableRegion({ children, className, label, axis }: {
  children: ReactNode; className: string; label: string; axis: 'horizontal' | 'vertical'
}) {
  const region = useRef<HTMLDivElement>(null)
  function scroll(direction: number) {
    const node = region.current
    if (!node) return
    node.scrollBy(axis === 'horizontal'
      ? { left: direction * Math.max(160, node.clientWidth / 2) }
      : { top: direction * Math.max(160, node.clientHeight / 2) })
  }
  return <div ref={region} className={className} role="region" aria-label={label}>
    <button type="button" className="scroll-region-control" onClick={() => scroll(-1)}>
      {axis === 'horizontal' ? 'Scroll table left' : 'Scroll preview up'}
    </button>
    <button type="button" className="scroll-region-control" onClick={() => scroll(1)}>
      {axis === 'horizontal' ? 'Scroll table right' : 'Scroll preview down'}
    </button>
    {children}
  </div>
}
