import { useQuery } from "@tanstack/react-query";
import { fetchPeople, fetchReviewQueue, qk, qkReview } from "../lib/api/client";
import type { MatchMode } from "../lib/api/models";
import { artifactUrl } from "../lib/format";

/**
 * Horizontal, scrollable multi-select strip for the Library.
 *
 * Named people (solid, from `fetchPeople`) come first; unnamed groups (dimmed +
 * dashed avatar, from `fetchReviewQueue` items via `sample_crops[0]`) follow.
 * Clicking a chip toggles it. Selected chips get an accent ring and an order
 * badge reflecting overall selection order. Named selections drive `people[]`,
 * group selections drive `clusters[]`. An All/Any toggle (→ `match`) appears
 * only once 2+ entities (across both kinds) are selected; default is All (AND).
 */
export function PeopleStrip({
  people,
  clusters,
  match,
  onChange,
}: {
  people: number[];
  clusters: number[];
  match: MatchMode;
  onChange: (next: { people: number[]; clusters: number[]; match?: MatchMode }) => void;
}) {
  const peopleQ = useQuery({ queryKey: qk.people, queryFn: fetchPeople });
  const reviewQ = useQuery({ queryKey: qkReview.summary, queryFn: () => fetchReviewQueue() });

  const named = peopleQ.data?.items ?? [];
  const groups = reviewQ.data?.items ?? [];

  const totalSelected = people.length + clusters.length;

  // A single ordering across both kinds for the order badges. People are keyed
  // "p:<id>", clusters "c:<id>"; the index in this combined list is the badge.
  const selectionOrder: string[] = [
    ...people.map((id) => `p:${id}`),
    ...clusters.map((id) => `c:${id}`),
  ];
  const orderOf = (key: string) => selectionOrder.indexOf(key);

  function togglePerson(id: number) {
    const next = people.includes(id) ? people.filter((x) => x !== id) : [...people, id];
    onChange({ people: next, clusters, match });
  }
  function toggleCluster(id: number) {
    const next = clusters.includes(id) ? clusters.filter((x) => x !== id) : [...clusters, id];
    onChange({ people, clusters: next, match });
  }

  return (
    <div data-testid="people-strip" className="space-y-2">
      {totalSelected >= 2 && (
        <div className="flex items-center gap-2">
          <span className="text-xs opacity-60">Match</span>
          <div
            className="inline-flex rounded overflow-hidden ring-1 ring-white/15 text-xs"
            role="group"
            aria-label="Match mode"
          >
            {([
              ["AND", "All"],
              ["OR", "Any"],
            ] as [MatchMode, string][]).map(([m, label]) => (
              <button
                key={m}
                type="button"
                aria-pressed={match === m}
                onClick={() => onChange({ people, clusters, match: m })}
                className={`px-2.5 py-1 ${match === m ? "bg-accent text-black" : "opacity-70 hover:opacity-100"}`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="flex items-center gap-2 overflow-x-auto pb-1" data-testid="people-strip-scroll">
        {named.map((p) => {
          const on = people.includes(p.id);
          const cover = artifactUrl("crops", p.cover_crop_sha);
          return (
            <button
              key={`p:${p.id}`}
              type="button"
              aria-pressed={on}
              onClick={() => togglePerson(p.id)}
              className={`relative shrink-0 inline-flex items-center gap-2 pl-1 pr-3 py-1 rounded-full
                          ring-1 transition ${on ? "ring-accent ring-2 bg-accent/15" : "ring-white/15 hover:ring-white/30"}`}
            >
              <Avatar src={cover} label={p.name} dashed={false} />
              <span className="text-sm">{p.name}</span>
              <span className="text-xs opacity-50">{p.face_count}</span>
              {on && <OrderBadge n={orderOf(`p:${p.id}`) + 1} />}
            </button>
          );
        })}

        {groups.map((g) => {
          const on = clusters.includes(g.cluster_id);
          const cover = artifactUrl("crops", g.sample_crops[0] ?? null);
          return (
            <button
              key={`c:${g.cluster_id}`}
              type="button"
              aria-pressed={on}
              aria-label={`Group ${g.cluster_id}`}
              onClick={() => toggleCluster(g.cluster_id)}
              className={`relative shrink-0 inline-flex items-center gap-2 pl-1 pr-3 py-1 rounded-full
                          ring-1 transition ${
                            on
                              ? "ring-accent ring-2 bg-accent/15"
                              : "ring-white/10 opacity-70 hover:opacity-100"
                          }`}
            >
              <Avatar src={cover} label="Group" dashed />
              <span className="text-sm opacity-80">Group</span>
              <span className="text-xs opacity-50">{g.size}</span>
              {on && <OrderBadge n={orderOf(`c:${g.cluster_id}`) + 1} />}
            </button>
          );
        })}
      </div>
    </div>
  );
}

function Avatar({ src, label, dashed }: { src: string | null; label: string; dashed: boolean }) {
  return src ? (
    <img
      src={src}
      alt=""
      className={`w-7 h-7 rounded-full object-cover ${dashed ? "border border-dashed border-white/40" : ""}`}
    />
  ) : (
    <span
      aria-hidden
      className={`w-7 h-7 rounded-full grid place-items-center text-[10px] bg-black/40 ${
        dashed ? "border border-dashed border-white/40" : ""
      }`}
    >
      {label.slice(0, 1)}
    </span>
  );
}

function OrderBadge({ n }: { n: number }) {
  return (
    <span
      data-testid="order-badge"
      className="absolute -top-1 -right-1 min-w-[1rem] h-4 px-1 grid place-items-center rounded-full
                 bg-accent text-black text-[10px] font-semibold leading-none"
    >
      {n}
    </span>
  );
}
