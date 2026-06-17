import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  fetchMlConfig,
  testMlConfig,
  updateMlConfig,
} from "../../lib/api/client";

export const mlConfigKeys = { config: ["ml-config"] as const };

export function useMlConfig() {
  return useQuery({ queryKey: mlConfigKeys.config, queryFn: fetchMlConfig });
}

export function useUpdateMlConfig(opts?: {
  onSuccess?: () => void;
  onError?: (e: unknown) => void;
}) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: updateMlConfig,
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: mlConfigKeys.config });
      void qc.invalidateQueries({ queryKey: ["system", "hardware"] });
      opts?.onSuccess?.();
    },
    onError: opts?.onError,
  });
}

export function useTestMlConfig() {
  return useMutation({ mutationFn: testMlConfig });
}
