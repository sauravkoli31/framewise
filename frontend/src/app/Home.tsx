import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { EmptyState } from "../components/EmptyState";
import { LibraryStats } from "../components/LibraryStats";
import { SearchBar } from "../components/SearchBar";
import { VideoCard } from "../components/VideoCard";
import { VideoResults } from "../components/VideoResults";
import { useFeed } from "../hooks/queries/videos";
import { filtersFromParams } from "../lib/videoFilters";

export function Home() {
  const [params, setParams] = useSearchParams();
  const filters = useMemo(() => filtersFromParams(params), [params]);
  const q = filters.q ?? "";
  const searching = q.trim().length > 0;
  const page = Math.max(1, Number(params.get("page")) || 1);

  const setQuery = useCallback(
    (next: string) => {
      setParams(
        (prev) => {
          const p = new URLSearchParams(prev);
          if (next) p.set("q", next);
          else p.delete("q");
          p.delete("page"); // a new search restarts results at page 1
          return p;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  const setPage = useCallback(
    (next: number) => {
      setParams(
        (prev) => {
          const p = new URLSearchParams(prev);
          if (next > 1) p.set("page", String(next));
          else p.delete("page");
          return p;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  const hero = (
    <section className="fw-rise border-b border-border pb-9">
      <p className="text-eyebrow mb-4">Your library</p>
      <h1 className="font-display text-4xl font-extrabold tracking-tight md:text-5xl">
        Recently added
      </h1>
      <div className="mt-7">
        <LibraryStats />
      </div>
    </section>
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
        {hero}
        {bar}
        <VideoResults filters={filters} page={page} onPageChange={setPage} />
      </div>
    );
  }

  return <HomeFeed hero={hero} bar={bar} />;
}

function HomeFeed({
  hero,
  bar,
}: {
  hero: React.ReactNode;
  bar: React.ReactNode;
}) {
  const { data, isLoading, isError } = useFeed();

  if (isLoading) {
    return (
      <div data-testid="home" className="space-y-8">
        {hero}
        {bar}
        <div className="opacity-60">Loading…</div>
      </div>
    );
  }
  if (isError) {
    return (
      <div data-testid="home" className="space-y-8">
        {hero}
        {bar}
        <EmptyState
          title="Couldn't load your library"
          hint="Is the Framewise server running?"
        />
      </div>
    );
  }
  const rows = data?.rows ?? [];
  if (rows.length === 0) {
    return (
      <div data-testid="home" className="space-y-8">
        {hero}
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
      {hero}
      {bar}
      {rows.map((row) => (
        <section key={row.key}>
          <h2 className="font-display text-2xl font-bold tracking-tight mb-3">
            {row.title}
          </h2>
          <div className="flex gap-3 overflow-x-auto pb-2">
            {row.videos.map((c) => (
              <div key={c.id} className="w-72 shrink-0">
                <VideoCard card={c} />
              </div>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
