'use client';

import { ChevronLeft, ChevronRight } from 'lucide-react';
import { Children, useId, type ReactNode } from 'react';
import useHorizontalScroll from '../../hooks/useHorizontalScroll';

interface FilmShelfProps {
  title: string;
  action?: ReactNode;
  children: ReactNode;
  empty?: ReactNode;
}

/** Leave native touch, trackpad and focus scrolling in charge of the strip.
 * The buttons page through complete covers, keeping one for orientation. */
export default function FilmShelf({ title, action, children, empty }: FilmShelfProps) {
  const count = Children.count(children);
  const { ref, scrollable, before, after } = useHorizontalScroll(count);
  const id = useId();
  function page(direction: number) {
    const node = ref.current;
    if (!node || node.children.length < 2) return;
    const step = node.children[1].getBoundingClientRect().left - node.children[0].getBoundingClientRect().left;
    if (step <= 0) return;
    const amount = Math.max(1, Math.floor(node.clientWidth / step) - 1);
    node.scrollBy({ left: direction * amount * step });
  }
  return <>
    <div className="cinema-heading">
      <h2>{title}</h2>
      {action}
      {count && scrollable ? <div className="cinema-pages">
        <button type="button" aria-controls={id} aria-label={`Previous films in ${title}`}
          aria-disabled={!before} onClick={() => before && page(-1)}>
          <ChevronLeft size={20} aria-hidden />
        </button>
        <button type="button" aria-controls={id} aria-label={`Next films in ${title}`}
          aria-disabled={!after} onClick={() => after && page(1)}>
          <ChevronRight size={20} aria-hidden />
        </button>
      </div> : null}
    </div>
    {count ? <div className="cinema-shelf" id={id} ref={ref}>{children}</div> : empty}
  </>;
}
