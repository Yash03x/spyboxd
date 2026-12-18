import { AdminScopeProvider } from '../../hooks/useAdminScope';

/** One access scope across all seven sections and their deep links. */
export default function TerminalLayout({ children }: { children: React.ReactNode }) {
  return <AdminScopeProvider>{children}</AdminScopeProvider>;
}
