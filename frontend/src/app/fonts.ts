import { Bodoni_Moda, IBM_Plex_Sans, JetBrains_Mono } from 'next/font/google';

// Display serif only for cinematic titles; numeric tables retain their stable metrics.
export const bodoni = Bodoni_Moda({
  subsets: ['latin'],
  weight: '500',
  style: 'italic',
  variable: '--font-display',
  display: 'swap',
});

export const jetbrainsMono = JetBrains_Mono({
  subsets: ['latin'],
  weight: ['400', '500', '600', '700', '800'],
  variable: '--font-mono',
  display: 'swap',
});

export const ibmPlexSans = IBM_Plex_Sans({
  subsets: ['latin'],
  weight: ['400', '500', '600', '700'],
  variable: '--font-sans',
  display: 'swap',
});
