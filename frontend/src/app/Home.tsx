import { useQuery } from "@tanstack/react-query";
import { EmptyState } from "../components/EmptyState";
import { VideoCard } from "../components/VideoCard";
import { fetchFeed, qk } from "../lib/api/client";

export function Home() {
  const { data, isLoading, isError } = useQuery({ queryKey: qk.feed, queryFn: fetchFeed });

  if (isLoading) return <div data-testid="home" className="opacity-60">Loading…</div>;
  if (isError) {
    return <div data-testid="home"><EmptyState title="Couldn’t load your library"
      hint="Is the Framewise server running?" /></div>;
  }
  const rows = data?.rows ?? [];
  if (rows.length === 0) {
    return <div data-testid="home"><EmptyState title="Nothing here yet"
      hint="Add a source in Settings and Framewise will start indexing." /></div>;
  }
  return (
    <div data-testid="home" className="space-y-8">
      {rows.map((row) => (
        <section key={row.key}>
          <h2 className="text-lg font-semibold mb-3">{row.title}</h2>
          <div className="flex gap-3 overflow-x-auto pb-2">
            {row.videos.map((c) => (
              <div key={c.id} className="w-56 shrink-0"><VideoCard card={c} /></div>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
