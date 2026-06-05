import { useQuery } from "@tanstack/react-query";
import { apiGet, apiPost, queryKeys } from "../lib/api/client";

interface JobsSummary {
  totals: {
    queued: number;
    running: number;
    done: number;
    failed: number;
  };
  jobs: unknown[];
}

export function Home() {
  const { data, refetch } = useQuery<JobsSummary>({
    queryKey: queryKeys.jobsSummary,
    queryFn: () => apiGet<JobsSummary>("/jobs/summary"),
    refetchInterval: 1000,
  });

  async function handleEnqueue() {
    await apiPost("/jobs/noop", { echo: "e2e" });
    await refetch();
  }

  return (
    <div data-testid="home">
      <h1 className="text-xl font-bold mb-4">Framewise</h1>
      <button
        onClick={handleEnqueue}
        className="px-4 py-2 bg-accent text-white rounded hover:opacity-80"
      >
        Enqueue
      </button>
      <p className="mt-4 text-sm">
        Done jobs: <span data-testid="done">{data?.totals.done ?? 0}</span>
      </p>
    </div>
  );
}
