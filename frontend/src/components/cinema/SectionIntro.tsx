'use client';

import type { ReactNode } from 'react';
import { Backdrop } from './Artwork';
import type { SectionDef } from '../terminal/sections';

/** Short, in-flow cover above the section's tabs. Filters remain immediately available. */
export default function SectionIntro({ section, src, children }: {
  section: SectionDef;
  src?: string | null;
  children?: ReactNode;
}) {
  return <div className="cinema cinema-intro">
    <div className="cinema-hero">
      <Backdrop src={src} fallback="/marquee.webp" />
      <div className="cinema-story">
        <h1 className="cinema-title">{section.name}</h1>
        <p>{children || section.question}</p>
      </div>
    </div>
  </div>;
}
