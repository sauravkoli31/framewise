import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { useCallback, useMemo } from "react";
import { EmptyState } from "../components/EmptyState";
import { SearchBar } from "../components/SearchBar";
import { VideoCard } from "../components/VideoCard";
import { VideoResults } from "../components/VideoResults";
import { fetchFeed, qk } from "../lib/api/client";
import { filtersFromParams } from "../lib/videoFilters";

export function Home() {
  const [params, setParams] = useSearchParams();
  const filters = useMemo(() => filtersFromParams(params), [params]);
  const q = filters.q ?? "";
  const searching = q.trim().length > 0;

  const setQuery = useCallback(
    (next: string) => {
      setParams(
        (prev) => {
          const p = new URLSearchParams(prev);
          if (next) p.set("q", next);
          else p.delete("q");
          return p;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  const bar = (
    <div className="w-full max-w-[340px]">
      <SearchBar value={q} onChange={setQuery} />
    </div>
  );

  // While searching, the curated feed is replaced by the shared results grid —
  // identical component/behaviour to Library.
  if (searching) {
    return (
      <div data-testid="home" className="space-y-4">
        {bar}
        <VideoResults filters={filters} />
      </div>
    );
  }

  return <HomeFeed bar={bar} />;
}

function HomeFeed({ bar }: { bar: React.ReactNode }) {
  const { data, isLoading, isError } = useQuery({ queryKey: qk.feed, queryFn: fetchFeed });

  if (isLoading) {
    return (
      <div data-testid="home" className="space-y-4">
        {bar}
        <div className="opacity-60">Loading…</div>
      </div>
    );
  }
  if (isError) {
    return (
      <div data-testid="home" className="space-y-4">
        {bar}
        <EmptyState title="Couldn’t load your library" hint="Is the Framewise server running?" />
      </div>
    );
  }
  const rows = data?.rows ?? [];
  if (rows.length === 0) {
    return (
      <div data-testid="home" className="space-y-4">
        {bar}
        <EmptyState
          title="Nothing here yet"
          hint="Add a source in Settings and Framewise will start indexing."
        />
      </div>
    );
  }
  return (
    <div data-testid="home" className="space-y-8">
      {bar}
      {rows.map((row) => (
        <section key={row.key}>
          <h2 className="text-lg font-semibold mb-3">{row.title}</h2>
          <div className="flex gap-3 overflow-x-auto pb-2">
            {row.videos.map((c) => (
              <div key={c.id} className="w-56 shrink-0">
                <VideoCard card={c} />
              </div>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
