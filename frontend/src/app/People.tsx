import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchPeople, fetchReviewQueue, qk, qkReview, renamePerson } from "../lib/api/client";
import type { Person } from "../lib/api/models";
import { artifactUrl } from "../lib/format";
import { EmptyState } from "../components/EmptyState";
import { ImageSizeSlider } from "../components/ImageSizeSlider";
import { useTileSize } from "../hooks/useTileSize";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

function ReviewBanner() {
  const { data, isLoading, isError } = useQuery({
    queryKey: qkReview.summary,
    queryFn: () => fetchReviewQueue(),
  });
  const total = data?.total ?? 0;
  if (isLoading || isError || total <= 0) return null;
  return (
    <div
      data-testid="review-banner"
      className="mb-4 flex items-center justify-between gap-3 rounded-lg border bg-card px-4 py-3"
    >
      <span className="text-sm">
        {total} face group{total === 1 ? "" : "s"} waiting to be named
      </span>
      <Button asChild variant="link" size="sm" className="shrink-0 text-brand">
        <Link to="/review">Review now →</Link>
      </Button>
    </div>
  );
}

function PersonCard({ p }: { p: Person }) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(p.name);
  const cover = artifactUrl("crops", p.cover_crop_sha);
  const rename = useMutation({
    mutationFn: () => renamePerson(p.id, name),
    onSuccess: () => { setEditing(false); void qc.invalidateQueries({ queryKey: qk.people }); },
  });

  return (
    <div className="bg-card border border-border rounded-lg overflow-hidden">
      <Link to={`/library?people=${p.id}`} className="block aspect-square bg-black/40">
        {cover
          ? <img src={cover} alt={p.name} className="w-full h-full object-cover" />
          : <div className="w-full h-full grid place-items-center text-white/30 text-xs">no face</div>}
      </Link>
      <div className="p-2">
        {editing ? (
          <form onSubmit={(e) => { e.preventDefault(); rename.mutate(); }} className="flex gap-1">
            <Input value={name} onChange={(e) => setName(e.target.value)}
              aria-label={`New name for ${p.name}`} autoFocus
              className="min-w-0 flex-1 h-7 text-sm px-1" />
            <Button type="submit" variant="ghost" size="xs" disabled={rename.isPending}>save</Button>
          </form>
        ) : (
          <div className="flex items-center justify-between gap-2">
            <Link to={`/library?people=${p.id}`} className="truncate text-sm hover:text-brand">{p.name}</Link>
            <Button type="button" variant="ghost" size="xs"
              onClick={() => { setName(p.name); setEditing(true); }}
              aria-label={`Rename ${p.name}`}>rename</Button>
          </div>
        )}
        <p className="text-xs opacity-50">{p.face_count} faces</p>
      </div>
    </div>
  );
}

export function People() {
  const { data, isLoading } = useQuery({ queryKey: qk.people, queryFn: fetchPeople });
  /** Person-card min width (px), user-adjustable + persisted. */
  const [tile, setTile] = useTileSize("people-tile", 150);
  if (isLoading) return <div className="opacity-60">Loading…</div>;
  const people = data?.items ?? [];
  if (people.length === 0) {
    return (
      <>
        <ReviewBanner />
        <EmptyState title="No people yet"
          hint="Once videos are scanned, recognized faces are grouped here for naming." />
      </>
    );
  }
  return (
    <>
      <ReviewBanner />
      <div className="mb-3 flex items-center justify-end">
        <ImageSizeSlider value={tile} onChange={setTile} min={110} max={280} />
      </div>
      <div
        data-testid="people"
        className="grid gap-3"
        style={{ gridTemplateColumns: `repeat(auto-fill,minmax(${tile}px,1fr))` }}
      >
        {people.map((p) => <PersonCard key={p.id} p={p} />)}
      </div>
    </>
  );
}
