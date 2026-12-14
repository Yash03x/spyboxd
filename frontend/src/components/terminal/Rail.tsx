'use client';

import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import {
  CalendarDays, ChartNoAxesColumn, Clapperboard, House, Layers, Tv, Users, Blend,
} from 'lucide-react';
import { SECTIONS, type SectionId } from './sections';

const ICONS = {
  'layout-grid': House,
  radio: Blend,
  'users-round': Users,
  popcorn: CalendarDays,
  clapperboard: Clapperboard,
  database: ChartNoAxesColumn,
  tv: Tv,
} as const;

export function Wordmark() {
  return (
    <Link href="/" aria-label="Spyboxd public dashboard" className="spy-wordmark">
      <span aria-hidden>S</span>
      <strong>Spyboxd</strong>
    </Link>
  );
}

export default function Rail({ active }: { active: SectionId }) {
  // A tab belongs to one section. Group selection and filters follow the
  // reader between film sections but never cross into the private MAL area.
  const params = new URLSearchParams(useSearchParams().toString());
  params.delete('tab');
  const carried = params.size ? `?${params}` : '';

  return (
    <nav aria-label="Sections" className="spy-rail">
      <Wordmark />
      {SECTIONS.map((section) => {
        const Icon = ICONS[section.icon];
        const query = section.id === 'anime' || active === 'anime' ? '' : carried;
        return (
          <Link
            key={section.id}
            href={section.legacyPath ?? `/${section.id}${query}`}
            title={`${section.ordinal} · ${section.name}`}
            aria-label={`${section.ordinal} ${section.name}`}
            aria-current={section.id === active ? 'page' : undefined}
            className="spy-rail-item"
          >
            <Icon size={20} strokeWidth={1.8} aria-hidden />
            <span>{section.name}</span>
          </Link>
        );
      })}
      <Link href="/architecture" title="Architecture map" className="spy-rail-item spy-architecture">
        <Layers size={19} aria-hidden /> Architecture
      </Link>
    </nav>
  );
}
