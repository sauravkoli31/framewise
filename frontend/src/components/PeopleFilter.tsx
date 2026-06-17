import { usePeople } from "../hooks/queries/people";
import type { MatchMode } from "../lib/api/models";

export function PeopleFilter({
  selected,
  match,
  onChange,
}: {
  selected: number[];
  match: MatchMode;
  onChange: (selected: number[], match?: MatchMode) => void;
}) {
  const { data } = usePeople();
  const people = data?.items ?? [];

  function toggle(id: number) {
    onChange(
      selected.includes(id)
        ? selected.filter((x) => x !== id)
        : [...selected, id],
    );
  }

  return (
    <div
      className="flex flex-wrap items-center gap-2"
      data-testid="people-filter"
    >
      {selected.length >= 2 && (
        <div className="inline-flex rounded-md overflow-hidden border border-border text-[13px]">
          {(["AND", "OR"] as MatchMode[]).map((m) => (
            <button
              key={m}
              type="button"
              aria-pressed={match === m}
              onClick={() => onChange(selected, m)}
              className={`px-2 py-1 ${match === m ? "bg-primary text-primary-foreground" : "opacity-70"}`}
            >
              {m}
            </button>
          ))}
        </div>
      )}
      {people.map((p) => {
        const on = selected.includes(p.id);
        return (
          <button
            key={p.id}
            type="button"
            aria-pressed={on}
            onClick={() => toggle(p.id)}
            className={`px-2 py-1 rounded-full text-[13px] border ${
              on
                ? "bg-primary text-primary-foreground border-primary"
                : "border-border opacity-80 hover:opacity-100"
            }`}
          >
            {p.name} <span className="opacity-60">{p.video_count}</span>
          </button>
        );
      })}
    </div>
  );
}
