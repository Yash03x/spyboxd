'use client';

import { useEffect, useRef, useState } from 'react';

/** Reflect native scrolling, including swipes, wheel gestures and keyboard
 * navigation. Only the two edge crossings need to update the UI. */
export default function useHorizontalScroll(itemCount: number) {
  const ref = useRef<HTMLDivElement>(null);
  const [edges, setEdges] = useState({ before: false, after: false });

  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    const measure = () => {
      const before = node.scrollLeft > 1;
      const after = node.scrollLeft + node.clientWidth < node.scrollWidth - 1;
      setEdges(old => old.before === before && old.after === after ? old : { before, after });
    };
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    if (node.firstElementChild) observer.observe(node.firstElementChild);
    node.addEventListener('scroll', measure, { passive: true });
    return () => {
      observer.disconnect();
      node.removeEventListener('scroll', measure);
    };
  }, [itemCount]);

  return { ref, ...edges, scrollable: edges.before || edges.after };
}
