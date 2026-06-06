import { useState } from "react";
import type { Person } from "../lib/api/models";

export type NamePick = { person_id: number } | { name: string };

export function NameCombobox({ people, onPick, disabled = false }: {
  people: Person[]; onPick: (pick: NamePick) => void; disabled?: boolean;
}) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const query = q.trim();
  const matches = query
    ? people.filter((p) => p.name.toLowerCase().includes(query.toLowerCase()))
    : people;
  const exact = people.some((p) => p.name.toLowerCase() === query.toLowerCase());

  function pickPerson(p: Person) { onPick({ person_id: p.id }); reset(); }
  function createNew() { if (query) { onPick({ name: query }); reset(); } }
  function reset() { setQ(""); setOpen(false); }

  return (
    <div className="relative">
      <input
        role="combobox" aria-expanded={open} aria-controls="name-listbox"
        aria-haspopup="listbox" aria-label="Name this person" disabled={disabled}
        value={q} placeholder="Name this person…"
        onChange={(e) => { setQ(e.target.value); setOpen(true); }}
        onFocus={() => setOpen(true)}
        onKeyDown={(e) => { if (e.key === "Enter" && query && !exact) { e.preventDefault(); createNew(); } }}
        className="w-full bg-bg border border-white/15 rounded px-2 py-1 text-sm disabled:opacity-40"
      />
      {open && !disabled && (query || matches.length > 0) && (
        <ul id="name-listbox" role="listbox"
          className="absolute z-10 mt-1 w-full max-h-56 overflow-auto bg-surface border border-white/15 rounded">
          {matches.map((p) => (
            // onMouseDown (not onClick) so the input's blur doesn't swallow the pick
            <li key={p.id} role="option" aria-selected={false}
              className="px-2 py-1 text-sm hover:bg-accent hover:text-black cursor-pointer"
              onMouseDown={(e) => { e.preventDefault(); pickPerson(p); }}>
              {p.name} <span className="opacity-50">{p.face_count}</span>
            </li>
          ))}
          {query && !exact && (
            <li role="option" aria-selected={false}
              className="px-2 py-1 text-sm text-accent hover:bg-accent hover:text-black cursor-pointer"
              onMouseDown={(e) => { e.preventDefault(); createNew(); }}>
              Create "{query}"
            </li>
          )}
        </ul>
      )}
    </div>
  );
}
