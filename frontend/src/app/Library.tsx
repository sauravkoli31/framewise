import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { EmptyState } from "../components/EmptyState";
import { PeopleFilter } from "../components/PeopleFilter";
import { VideoCard } from "../components/VideoCard";
import { VirtualGrid } from "../components/VirtualGrid";
import { fetchVideos, qk } from "../lib/api/client";
import type { MatchMode } from "../lib/api/models";

function parsePeople(raw: string | null): number[] {
  return raw ? raw.split(",").map(Number).filter((n) => Number.isFinite(n)) : [];
}

export function Library() {
  const [params, setParams] = useSearchParams();
  const people = parsePeople(params.get("people"));
  const match = (params.get("match") === "OR" ? "OR" : "AND") as MatchMode;
  const [cursor, setCursor] = useState<string | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: [...qk.videos(people.join(","), match), cursor],
    queryFn: () => fetchVideos({ people, match, cursor }),
  });

  function applyFilter(sel: number[], m?: MatchMode) {
    const next = new URLSearchParams(params);
    if (sel.length) next.set("people", sel.join(",")); else next.delete("people");
    if (sel.length >= 2) next.set("match", m ?? match); else next.delete("match");
    setCursor(null);
    setParams(next);
  }

  const items = data?.items ?? [];
  return (
    <div data-testid="library" className="space-y-4">
      <PeopleFilter selected={people} match={match} onChange={applyFilter} />
      {isLoading ? (
        <div className="opacity-60">Loading…</div>
      ) : items.length === 0 ? (
        <EmptyState title="No videos match"
          hint={people.length ? "Try removing a person or switching AND/OR." : "Add a source to get started."} />
      ) : (
        <div style={{ height: "70vh" }}>
          <VirtualGrid items={items} columns={4} minColWidth={180} rowHeight={170}
            renderItem={(c) => <VideoCard card={c} />} />
        </div>
      )}
      {data?.next_cursor && (
        <button type="button" onClick={() => setCursor(data.next_cursor)}
          className="px-3 py-2 bg-surface rounded hover:ring-1 hover:ring-accent">Load more</button>
      )}
    </div>
  );
}
