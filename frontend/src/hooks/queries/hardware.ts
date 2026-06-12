import { useQuery } from "@tanstack/react-query";
import { fetchHardware } from "../../lib/api/client";

/** Canonical hardware query key — follows the jobs/people key idiom. */
export const hardwareKeys = {
  status: ["system", "hardware"] as const,
};

/**
 * Hardware/system status with 3-second polling — same cadence as the jobs
 * summary. The endpoint returns both the (static-ish) accelerator info and the
 * live metrics, so a single polling query keeps everything fresh.
 */
export function useHardware() {
  return useQuery({
    queryKey: hardwareKeys.status,
    queryFn: fetchHardware,
    refetchInterval: 3000,
  });
}
