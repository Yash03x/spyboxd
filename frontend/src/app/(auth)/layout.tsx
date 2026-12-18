import { Wordmark } from '../../components/terminal/Rail';
import { Backdrop } from '../../components/cinema/Artwork';
import { ThemeToggle } from '../../components/terminal/theme';

/**
 * Sign-in and sign-up sit on the same warm/dark surface as the rest of the
 * product and follow the same theme. Clerk's own card is themed through the
 * `appearance` prop on each page against the same CSS variables.
 */
export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="terminal-root spy-account">
      <Backdrop src="/marquee.webp" />
      <header><Wordmark /><ThemeToggle /></header>
      <main>{children}</main>
    </div>
  );
}
