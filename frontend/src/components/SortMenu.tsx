import type { SortMode } from "../lib/api/models";
import { DEFAULT_SORT, SORT_OPTIONS } from "../lib/videoFilters";
import { FilterMenu } from "./FilterMenu";

/**
 * Single-select sort order → `sort`. "Newest" is the default and shows no badge;
 * any other selection lights the badge so the bar reflects an active sort.
 */
export function SortMenu({
  value,
  onChange,
}: {
  value: SortMode;
  onChange: (next: SortMode) => void;
}) {
  const current =
    SORT_OPTIONS.find((o) => o.value === value) ?? SORT_OPTIONS[0];
  return (
    <FilterMenu
      label={`Sort: ${current.label}`}
      testid="sort-menu"
      badge={value !== DEFAULT_SORT}
    >
      {(close) => (
        <div className="space-y-0.5" role="radiogroup" aria-label="Sort order">
          {SORT_OPTIONS.map((o) => {
            const on = o.value === value;
            return (
              // biome-ignore lint/a11y/useSemanticElements: styled radio within a role=radiogroup menu; a native input would break the menu design
              <button
                key={o.value}
                type="button"
                role="radio"
                aria-checked={on}
                onClick={() => {
                  onChange(o.value);
                  close();
                }}
                className={`flex w-full items-center justify-between gap-3 text-sm text-left
                            px-2 py-1 rounded-md hover:bg-accent hover:text-accent-foreground ${on ? "text-ring" : ""}`}
              >
                {o.label}
                {on && <span aria-hidden>✓</span>}
              </button>
            );
          })}
        </div>
      )}
    </FilterMenu>
  );
}
