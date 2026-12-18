'use client';

import Link from 'next/link';
import { useRef, useState } from 'react';
import { ChevronDown, X } from 'lucide-react';
import { openDialog } from '../../lib/openDialog';
import { count } from '../../components/cinema/format';

interface Props {
  profiles: string[];
  available: string[];
  days: number;
  apply: (next: string[], days: number) => void;
}

export default function DiaryFilters({ profiles, available, days, apply }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const [draft, setDraft] = useState<string[]>([]);
  function open(trigger: HTMLButtonElement) {
    setDraft(profiles);
    openDialog(ref.current, trigger);
  }
  return <div className="cinema-filters">
    <button type="button" aria-label="Choose diary profiles" aria-haspopup="dialog" onClick={event => open(event.currentTarget)}>
      {profiles.length ? count(profiles.length, 'profile') : 'Profiles'} <ChevronDown aria-hidden />
    </button>
    <dialog className="cinema-dialog" ref={ref} aria-label="Choose diary profiles">
      <div className="cinema-heading">
        <h2>Diary profiles</h2>
        <button type="button" aria-label="Close profiles" className="spy-icon-button" onClick={() => ref.current?.close()}><X /></button>
      </div>
      <p>Choose up to 50 imported profiles. This filters the opening diary, not your saved panels.</p>
      <div className="flex flex-wrap gap-5">
        <button type="button" onClick={() => setDraft(available.slice(0, 50))}>{available.length > 50 ? 'First 50' : 'Select all'}</button>
        <button type="button" onClick={() => setDraft([])}>Clear</button>
      </div>
      <div className="cinema-choices">
        {available.map(name => <label key={name}>
          <input type="checkbox" checked={draft.includes(name)} disabled={draft.length >= 50 && !draft.includes(name)}
            onChange={event => setDraft(event.currentTarget.checked ? [...draft, name] : draft.filter(p => p !== name))} />
          @{name}
        </label>)}
        {!available.length ? <Link href="/data?tab=profiles">Check monitored profiles</Link> : null}
      </div>
      <button type="button" className="cinema-apply" disabled={!draft.length}
        onClick={() => { apply(draft, days); ref.current?.close(); }}>Apply {count(draft.length, 'profile')}</button>
    </dialog>
    <label>
      <select disabled={!profiles.length} aria-label="Diary period" value={days} onChange={event => apply(profiles, Number(event.currentTarget.value))}>
        {[7, 30, 90].map(d => <option value={d} key={d}>Last {d} days</option>)}
      </select>
      <ChevronDown aria-hidden />
    </label>
  </div>;
}
