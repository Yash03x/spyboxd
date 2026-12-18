'use client';

import Image from 'next/image';
import { useState } from 'react';
import { Star, StarHalf } from 'lucide-react';

interface ArtProps {
  src?: string | null;
  alt?: string;
  priority?: boolean;
}

/** Never send private URLs to an image host, and never crop a title off its poster. */
function Artwork({ src, alt = '', priority }: ArtProps) {
  const [failed, setFailed] = useState('');
  if (!src || src === failed || !(src.startsWith('https://') || /^\/[^/]/.test(src))) return null;
  return <Image fill unoptimized src={src} alt={alt} referrerPolicy="no-referrer"
    loading={priority ? 'eager' : 'lazy'} fetchPriority={priority ? 'high' : 'auto'}
    onError={() => setFailed(src)} />;
}

export function Backdrop({ src }: ArtProps) {
  return <div className="cinema-backdrop" aria-hidden><Artwork src={src} priority /></div>;
}

export function Poster({ src, title, year }: ArtProps & { title: string; year?: number | null }) {
  const label = year ? `${title} (${year})` : title;
  return <span className="cinema-poster" role="img" aria-label={label} title={label}>
    <span aria-hidden>{title}{year ? <small>{year}</small> : null}</span>
    <Artwork src={src} />
  </span>;
}

export function Avatar({ name, src }: ArtProps & { name: string }) {
  return <span className="cinema-avatar" aria-hidden>
    {name.slice(0, 1).toUpperCase()}<Artwork src={src} />
  </span>;
}

export function Stars({ rating }: { rating: number | null }) {
  if (rating == null) return <span className="cinema-unrated">Unrated</span>;
  return <span className="cinema-stars" role="img" aria-label={`${rating} out of 5`}>
    {[1, 2, 3, 4, 5].map(i => <span key={i}>
      <Star aria-hidden fill={i <= rating ? 'currentColor' : 'none'} />
      {i - rating === 0.5 ? <StarHalf aria-hidden fill="currentColor" /> : null}
    </span>)}
  </span>;
}
