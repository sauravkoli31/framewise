import { useVirtualizer } from "@tanstack/react-virtual";
import { useRef } from "react";
import { usePeople } from "../hooks/queries/people";
import { useReviewSummary } from "../hooks/queries/review";
import type { MatchMode } from "../lib/api/models";
import { artifactUrl } from "../lib/format";

const isTest = import.meta.env.MODE === "test";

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
  onChange: (next: {
    people: number[];
    clusters: number[];
    match?: MatchMode;
  }) => void;
}) {
  const peopleQ = usePeople();
  const review = useReviewSummary();

  const named = peopleQ.data?.items ?? [];
  const groups = review.items;

  const totalSelected = people.length + clusters.length;

  // A single ordering across both kinds for the order badges. People are keyed
  // "p:<id>", clusters "c:<id>"; the index in this combined list is the badge.
  const selectionOrder: string[] = [
    ...people.map((id) => `p:${id}`),
    ...clusters.map((id) => `c:${id}`),
  ];
  const orderOf = (key: string) => selectionOrder.indexOf(key);

  function togglePerson(id: number) {
    const next = people.includes(id)
      ? people.filter((x) => x !== id)
      : [...people, id];
    onChange({ people: next, clusters, match });
  }
  function toggleCluster(id: number) {
    const next = clusters.includes(id)
      ? clusters.filter((x) => x !== id)
      : [...clusters, id];
    onChange({ people, clusters: next, match });
  }

  // Build a single unified chips array: named people first, then unnamed groups.
  type ChipItem =
    | { kind: "person"; p: (typeof named)[number] }
    | { kind: "group"; g: (typeof groups)[number] };

  const chips: ChipItem[] = [
    ...named.map((p) => ({ kind: "person" as const, p })),
    ...groups.map((g) => ({ kind: "group" as const, g })),
  ];

  const stripRef = useRef<HTMLDivElement>(null);
  const v = useVirtualizer({
    horizontal: true,
    count: chips.length,
    getScrollElement: () => stripRef.current,
    estimateSize: () => 150,
    overscan: 8,
  });

  const virtualItems = v.getVirtualItems();

  // jsdom fallback: when running in test mode and the virtualizer returns no
  // items (because jsdom has no layout), render all chips at estimated positions.
  const itemsToRender =
    isTest && virtualItems.length === 0 && chips.length > 0
      ? Array.from({ length: chips.length }, (_, i) => ({
          key: i,
          index: i,
          start: i * 150,
          size: 150,
        }))
      : virtualItems;

  return (
    <div data-testid="people-strip" className="space-y-2">
      {totalSelected >= 2 && (
        <div className="flex items-center gap-2">
          <span className="text-[13px] opacity-60">Match</span>
          {/* biome-ignore lint/a11y/useSemanticElements: labeled toggle-button group; role=group is correct ARIA here, not a form fieldset */}
          <div
            className="inline-flex rounded-md overflow-hidden ring-1 ring-border text-[13px]"
            role="group"
            aria-label="Match mode"
          >
            {(
              [
                ["AND", "All"],
                ["OR", "Any"],
              ] as [MatchMode, string][]
            ).map(([m, label]) => (
              <button
                key={m}
                type="button"
                aria-pressed={match === m}
                onClick={() => onChange({ people, clusters, match: m })}
                className={`px-2.5 py-1 ${match === m ? "bg-primary text-primary-foreground" : "opacity-70 hover:opacity-100"}`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* 48px: the pill is 36px tall (28px avatar + py-1 = 4px top + 4px bottom),
          and the selected-state OrderBadge (-top-1) plus ring-2 paint ~6px above
          it — 48px keeps them inside this clipping (overflow-x) container.
          paddingRight on each measured chip wrapper restores the old gap-2. */}
      <div
        ref={stripRef}
        data-testid="people-strip-scroll"
        className="overflow-x-auto pb-1"
        style={{ height: "48px" }}
      >
        <div
          className="relative flex items-center"
          style={{
            width: v.getTotalSize() || chips.length * 150,
            height: "100%",
          }}
        >
          {itemsToRender.map((item) => {
            const chip = chips[item.index];
            if (!chip) return null;

            if (chip.kind === "person") {
              const p = chip.p;
              const on = people.includes(p.id);
              const cover = artifactUrl("crops", p.cover_crop_sha);
              return (
                <div
                  key={`p:${p.id}`}
                  data-index={item.index}
                  ref={v.measureElement}
                  style={{
                    position: "absolute",
                    top: 0,
                    left: 0,
                    transform: `translateX(${item.start}px)`,
                    height: "100%",
                    display: "flex",
                    alignItems: "center",
                    paddingRight: 8,
                  }}
                >
                  <button
                    type="button"
                    aria-pressed={on}
                    onClick={() => togglePerson(p.id)}
                    className={`relative shrink-0 inline-flex items-center gap-2 pl-1 pr-3 py-1 rounded-full
                                ring-1 transition ${on ? "ring-brand ring-2 bg-brand/15" : "ring-border hover:ring-ring/50"}`}
                  >
                    <Avatar src={cover} label={p.name} dashed={false} />
                    <span className="text-sm">{p.name}</span>
                    <span className="text-[13px] opacity-50">
                      {p.video_count} vid
                    </span>
                    {on && <OrderBadge n={orderOf(`p:${p.id}`) + 1} />}
                  </button>
                </div>
              );
            } else {
              const g = chip.g;
              const on = clusters.includes(g.cluster_id);
              const cover = artifactUrl("crops", g.sample_crops[0] ?? null);
              return (
                <div
                  key={`c:${g.cluster_id}`}
                  data-index={item.index}
                  ref={v.measureElement}
                  style={{
                    position: "absolute",
                    top: 0,
                    left: 0,
                    transform: `translateX(${item.start}px)`,
                    height: "100%",
                    display: "flex",
                    alignItems: "center",
                    paddingRight: 8,
                  }}
                >
                  <button
                    type="button"
                    aria-pressed={on}
                    aria-label={`Group ${g.cluster_id}`}
                    onClick={() => toggleCluster(g.cluster_id)}
                    className={`relative shrink-0 inline-flex items-center gap-2 pl-1 pr-3 py-1 rounded-full
                                ring-1 transition ${
                                  on
                                    ? "ring-brand ring-2 bg-brand/15"
                                    : "ring-border opacity-70 hover:opacity-100"
                                }`}
                  >
                    <Avatar src={cover} label="Group" dashed />
                    <span className="text-sm opacity-80">Group</span>
                    <span className="text-[13px] opacity-50">{g.size}</span>
                    {on && <OrderBadge n={orderOf(`c:${g.cluster_id}`) + 1} />}
                  </button>
                </div>
              );
            }
          })}
        </div>
      </div>
    </div>
  );
}

function Avatar({
  src,
  label,
  dashed,
}: {
  src: string | null;
  label: string;
  dashed: boolean;
}) {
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
                 bg-primary text-primary-foreground text-[13px] font-semibold leading-none"
    >
      {n}
    </span>
  );
}
