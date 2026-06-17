import { FilterMenu } from "./FilterMenu";

/** Reasonable static set of container/extension types (spec §F3). */
const FILE_TYPES = ["mp4", "mov", "mkv", "avi"] as const;

/**
 * Multi-select of file types/containers → `filetype[]`. Selected types are
 * stored lowercased. Shows a count badge when any are selected.
 */
export function TypeFilter({
  selected,
  onChange,
  types = FILE_TYPES as readonly string[],
}: {
  selected: string[];
  onChange: (next: string[]) => void;
  types?: readonly string[];
}) {
  function toggle(t: string) {
    onChange(
      selected.includes(t) ? selected.filter((x) => x !== t) : [...selected, t],
    );
  }

  return (
    <FilterMenu label="Type" testid="type-filter" badge={selected.length}>
      <div className="space-y-1">
        {types.map((t) => {
          const on = selected.includes(t);
          return (
            <label
              key={t}
              className="flex items-center gap-2 text-sm cursor-pointer px-1 py-0.5 rounded hover:bg-accent hover:text-accent-foreground"
            >
              <input
                type="checkbox"
                checked={on}
                onChange={() => toggle(t)}
                aria-label={t}
              />
              <span className="uppercase tracking-wide">{t}</span>
            </label>
          );
        })}
        {selected.length > 0 && (
          <button
            type="button"
            onClick={() => onChange([])}
            className="text-[13px] opacity-60 hover:opacity-100 pt-1"
          >
            Clear
          </button>
        )}
      </div>
    </FilterMenu>
  );
}
