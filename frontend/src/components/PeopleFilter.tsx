import { useQuery } from "@tanstack/react-query";
import { fetchPeople, qk } from "../lib/api/client";
import type { MatchMode } from "../lib/api/models";

export function PeopleFilter({ selected, match, onChange }: {
  selected: number[]; match: MatchMode;
  onChange: (selected: number[], match?: MatchMode) => void;
}) {
  const { data } = useQuery({ queryKey: qk.people, queryFn: fetchPeople });
  const people = data?.items ?? [];

  function toggle(id: number) {
    onChange(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id]);
  }

  return (
    <div className="flex flex-wrap items-center gap-2" data-testid="people-filter">
      {selected.length >= 2 && (
        <div className="inline-flex rounded overflow-hidden border border-white/15 text-xs">
          {(["AND", "OR"] as MatchMode[]).map((m) => (
            <button key={m} type="button" aria-pressed={match === m} onClick={() => onChange(selected, m)}
              className={`px-2 py-1 ${match === m ? "bg-accent text-black" : "opacity-70"}`}>{m}</button>
          ))}
        </div>
      )}
      {people.map((p) => {
        const on = selected.includes(p.id);
        return (
          <button key={p.id} type="button" aria-pressed={on} onClick={() => toggle(p.id)}
            className={`px-2 py-1 rounded-full text-xs border ${on
              ? "bg-accent text-black border-accent" : "border-white/15 opacity-80 hover:opacity-100"}`}>
            {p.name} <span className="opacity-60">{p.face_count}</span>
          </button>
        );
      })}
    </div>
  );
}
