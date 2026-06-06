import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchPeople, qk, renamePerson } from "../lib/api/client";
import type { Person } from "../lib/api/models";
import { artifactUrl } from "../lib/format";
import { EmptyState } from "../components/EmptyState";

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
    <div className="bg-surface rounded-lg overflow-hidden">
      <Link to={`/library?people=${p.id}`} className="block aspect-square bg-black/40">
        {cover
          ? <img src={cover} alt={p.name} className="w-full h-full object-cover" />
          : <div className="w-full h-full grid place-items-center text-white/30 text-xs">no face</div>}
      </Link>
      <div className="p-2">
        {editing ? (
          <form onSubmit={(e) => { e.preventDefault(); rename.mutate(); }} className="flex gap-1">
            <input autoFocus value={name} onChange={(e) => setName(e.target.value)}
              aria-label={`New name for ${p.name}`}
              className="min-w-0 flex-1 bg-bg border border-white/15 rounded px-1 text-sm" />
            <button type="submit" disabled={rename.isPending}
              className="text-xs text-accent disabled:opacity-40">save</button>
          </form>
        ) : (
          <div className="flex items-center justify-between gap-2">
            <Link to={`/library?people=${p.id}`} className="truncate text-sm hover:text-accent">{p.name}</Link>
            <button type="button" onClick={() => { setName(p.name); setEditing(true); }}
              className="text-xs opacity-60 hover:opacity-100" aria-label={`Rename ${p.name}`}>rename</button>
          </div>
        )}
        <p className="text-xs opacity-50">{p.face_count} faces</p>
      </div>
    </div>
  );
}

export function People() {
  const { data, isLoading } = useQuery({ queryKey: qk.people, queryFn: fetchPeople });
  if (isLoading) return <div className="opacity-60">Loading…</div>;
  const people = data?.items ?? [];
  if (people.length === 0) {
    return <EmptyState title="No people yet"
      hint="Once videos are scanned, recognized faces are grouped here for naming." />;
  }
  return (
    <div data-testid="people" className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3">
      {people.map((p) => <PersonCard key={p.id} p={p} />)}
    </div>
  );
}
