import { type QueryClient, useQuery } from "@tanstack/react-query";
import { fetchIdentityAttention } from "../../lib/api/client";

export const identityKeys = {
  attention: ["identity", "attention"] as const,
};

export function useIdentityAttention() {
  return useQuery({
    queryKey: identityKeys.attention,
    queryFn: fetchIdentityAttention,
  });
}

/** Refresh every read model affected by an identity decision or reference edit. */
export function invalidateIdentityQueries(qc: QueryClient, personId?: number) {
  void qc.invalidateQueries({ queryKey: identityKeys.attention });
  void qc.invalidateQueries({ queryKey: ["clusters", "review"] });
  void qc.invalidateQueries({ queryKey: ["clusters", "review", "summary"] });
  void qc.invalidateQueries({ queryKey: ["people"] });
  if (personId != null)
    void qc.invalidateQueries({ queryKey: ["people", personId] });
}
