import { useQuery } from "@tanstack/react-query";
import { fetchLibraryStats, fetchContinue } from "../../lib/api/client";

export const libraryKeys = {
  stats: ["library", "stats"] as const,
  continue: ["library", "continue"] as const,
};

/** Aggregate library counts for the Home hero stat row. */
export function useLibraryStats() {
  return useQuery({ queryKey: libraryKeys.stats, queryFn: fetchLibraryStats });
}

/** Most-recent in-progress video for the continue-watching hero. */
export function useContinueWatching() {
  return useQuery({ queryKey: libraryKeys.continue, queryFn: fetchContinue });
}
