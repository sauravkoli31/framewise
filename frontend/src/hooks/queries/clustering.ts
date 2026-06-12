import { useQuery } from "@tanstack/react-query";
import { fetchClusteringQuality } from "../../lib/api/client";

/** Canonical clustering query keys — follows the system/people key idiom. */
export const clusteringKeys = {
  quality: ["clustering", "quality"] as const,
};

/**
 * Grouping-quality readout. The endpoint is EXPENSIVE — it scans faces to
 * compute genuine/impostor similarity distributions — so this query does NOT
 * poll. A 60s `staleTime` keeps it from re-fetching on every mount/focus while
 * the People screen is open; the card exposes a manual Refresh affordance.
 */
export function useClusteringQuality() {
  return useQuery({
    queryKey: clusteringKeys.quality,
    queryFn: fetchClusteringQuality,
    staleTime: 60_000,
  });
}
