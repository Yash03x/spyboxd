'use client';

import { useScopedProfiles } from '../../hooks/useScopedProfiles';
import { Avatar } from '../../components/cinema/Artwork';

export default function DataCover() {
  const { data } = useScopedProfiles();
  const ready = data?.filter(p => p.scraping_status === 'completed');
  return <div className="cinema cinema-data">
    <div className="cinema-hero">
      <div className="cinema-story">
        <h1 className="cinema-title">Data</h1>
        {ready && data?.length ? <p>{ready.length} of {data.length} profiles have a completed import. Check refreshes for source dates.</p>
          : <p>Monitor profiles and check what’s missing from each import.</p>}
      </div>
      {ready && <div className="cinema-faces" aria-hidden>
        {ready.slice(0, 7).map(p => <Avatar key={p.username} name={p.username} src={p.profile_image_url || p.avatar_url} />)}
      </div>}
    </div>
  </div>;
}
