'use client';

import { useAuth } from '@clerk/nextjs';
import { useQuery } from '@tanstack/react-query';
import { getDiscovery } from '../services/discoveryApi';
import { useAdminScope } from './useAdminScope';

export function useDiscovery(profiles: string[], days: number) {
  const { userId } = useAuth();
  const { effectiveScope, userReady } = useAdminScope();
  return useQuery({
    queryKey: ['discovery', userId, effectiveScope, profiles, days],
    queryFn: ({ signal }) => getDiscovery(profiles, days, signal),
    enabled: userReady && !!userId && profiles.length > 0 && profiles.length <= 50,
    staleTime: 60_000,
    retry: 1,
  });
}
