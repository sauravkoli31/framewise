import {
  forwardRef,
  useId,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from "react";
import type { Person } from "../lib/api/models";
import { artifactUrl } from "../lib/format";
import { fuzzyRank } from "../lib/fuzzy";

/** What the parent commits. A person_id => merge into existing; a name => create new. */
export type NamePick = { person_id: number } | { name: string };

/** Imperative handle so the parent can refocus the input when the cluster changes. */
export interface NameComboboxHandle {
  focus: () => void;
}

export interface NameComboboxProps {
  people: Person[];
  /** Number of currently-selected faces — drives the "Name {n} selected →" label. */
  selectedCount: number;
  /** Commit. `pick` is `{person_id}` for merge or `{name}` for a new person. */
  onPick: (pick: NamePick) => void;
  disabled?: boolean;
}

/**
 * Name ⇄ Merge combobox (spec §F2 hero).
 *
 * A single combobox on its own boxed row. The dropdown opens only once the
 * user types (an empty query shows nothing), and auto-positions above or below
 * the input based on available room. It lists `fuzzyRank` matches over the
 * in-memory people (cover + name + "{face_count} faces"), with a "+ Create new
 * person" row last. Full keyboard: ↑/↓ move an `aria-activedescendant`
 * highlight, Enter commits the highlight, Esc closes.
 *
 * The primary button MORPHS:
 *   - highlighted/typed name == an existing person ⇒ "Merge into {Name} →"
 *     and the parent receives `{ person_id }`.
 *   - otherwise (new name) ⇒ "Name {n} selected →" and the parent receives
 *     `{ name }`.
 * The parent always attaches `face_ids: [...selected]` so the backend ejects
 * the deselected faces atomically.
 */
export const NameCombobox = forwardRef<NameComboboxHandle, NameComboboxProps>(
  function NameCombobox(
    { people, selectedCount, onPick, disabled = false },
    ref,
  ) {
    const [q, setQ] = useState("");
    const [open, setOpen] = useState(false);
    // Render the list above the input when there isn't room below — decided from
    // the surrounding space the moment the list opens (auto top/bottom).
    const [dropUp, setDropUp] = useState(false);
    // index into `options`; -1 means "nothing highlighted yet" so the first
    // ArrowDown lands on option 0 (standard combobox behavior).
    const [active, setActive] = useState(-1);
    const inputRef = useRef<HTMLInputElement>(null);
    const listId = useId();
    const optId = (i: number) => `${listId}-opt-${i}`;

    useImperativeHandle(
      ref,
      () => ({ focus: () => inputRef.current?.focus() }),
      [],
    );

    const query = q.trim();
    // Only rank (and therefore only show the list) once the user has typed —
    // an empty query yields no options, so the dropdown stays closed on focus.
    const ranked = useMemo(
      () => (query ? fuzzyRank(query, people, (p) => p.name) : []),
      [query, people],
    );
    const exact = useMemo(
      () =>
        people.find(
          (p) => p.name.trim().toLowerCase() === query.toLowerCase(),
        ) ?? null,
      [people, query],
    );

    // Build the option list: people rows, then (when there's a novel query) a
    // "Create new person" row. Each option carries the pick it would commit.
    type Option =
      | { kind: "person"; person: Person }
      | { kind: "create"; name: string };
    const options: Option[] = useMemo(() => {
      const rows: Option[] = ranked.map((person) => ({
        kind: "person",
        person,
      }));
      if (query && !exact) rows.push({ kind: "create", name: query });
      return rows;
    }, [ranked, query, exact]);

    // Clamp the active index. -1 (or empty list) means "nothing highlighted".
    const activeIdx =
      active < 0 || options.length === 0
        ? -1
        : Math.min(active, options.length - 1);
    const activeOption = activeIdx >= 0 ? options[activeIdx] : null;

    // The morph target decides Name vs Merge:
    //   - a highlighted person row ⇒ merge into that person;
    //   - a highlighted "create" row ⇒ new name (no merge);
    //   - nothing highlighted ⇒ fall back to an exact typed match (so typing a
    //     known name flips the button to Merge without arrowing).
    const mergeTarget: Person | null =
      activeOption == null
        ? exact
        : activeOption.kind === "person"
          ? activeOption.person
          : null;

    /** Open the list, choosing above/below from the room around the input. */
    function openList() {
      const el = inputRef.current;
      if (el) {
        const r = el.getBoundingClientRect();
        const room = 288; // ~ max-h-72 (18rem)
        const below = window.innerHeight - r.bottom;
        setDropUp(below < room && r.top > below);
      }
      setOpen(true);
    }

    function reset() {
      setQ("");
      setOpen(false);
      setActive(-1);
    }

    function commit(opt: Option | null) {
      if (!opt) return;
      if (opt.kind === "person") onPick({ person_id: opt.person.id });
      else if (opt.name.trim()) onPick({ name: opt.name.trim() });
      reset();
    }

    /** Primary button: commit the highlighted option, falling back to the typed name. */
    function commitPrimary() {
      if (mergeTarget) {
        onPick({ person_id: mergeTarget.id });
        reset();
        return;
      }
      if (query) {
        onPick({ name: query });
        reset();
      }
    }

    function onKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        openList();
        // From "nothing highlighted" (-1) the first ArrowDown lands on 0.
        setActive((i) =>
          options.length ? (i + 1 + options.length) % options.length : -1,
        );
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        openList();
        // From -1 the first ArrowUp wraps to the last option.
        setActive((i) =>
          options.length ? (i <= 0 ? options.length - 1 : i - 1) : -1,
        );
      } else if (e.key === "Enter") {
        e.preventDefault();
        if (open && activeOption) commit(activeOption);
        else commitPrimary();
      } else if (e.key === "Escape") {
        if (open) {
          e.preventDefault();
          // Stop the native event so Review's window listener doesn't also fire
          // and collapse the expanded view. A second Esc (dropdown already closed)
          // will reach Review and collapse — the desired two-step behavior.
          e.nativeEvent.stopPropagation();
          setOpen(false);
        }
      }
    }

    const showList = open && !disabled && options.length > 0;
    const canCommit = !disabled && (!!mergeTarget || query.length > 0);
    const primaryLabel = mergeTarget
      ? `Merge into ${mergeTarget.name} →`
      : `Name ${selectedCount} selected →`;

    return (
      <div className="space-y-2">
        <div className="relative">
          {/* Dropdown auto-positions above/below based on available room. */}
          {showList && (
            <div
              id={listId}
              role="listbox"
              aria-label="People"
              className={`absolute ${dropUp ? "bottom-full mb-1" : "top-full mt-1"} z-20 w-full
                        max-h-72 overflow-auto bg-popover border border-border rounded shadow-lg`}
            >
              {options.map((opt, i) => {
                const isActive = i === activeIdx;
                const id = optId(i);
                if (opt.kind === "person") {
                  const p = opt.person;
                  const cover = artifactUrl("crops", p.cover_crop_sha);
                  return (
                    <div
                      key={`p-${p.id}`}
                      id={id}
                      role="option"
                      tabIndex={-1}
                      aria-selected={isActive}
                      onMouseEnter={() => setActive(i)}
                      onMouseDown={(e) => {
                        e.preventDefault();
                        commit(opt);
                      }}
                      className={`flex items-center gap-2 px-2 py-1.5 text-sm cursor-pointer ${
                        isActive
                          ? "bg-accent text-accent-foreground"
                          : "hover:bg-accent/50"
                      }`}
                    >
                      {cover ? (
                        <img
                          src={cover}
                          alt=""
                          className="w-7 h-7 rounded object-cover shrink-0"
                        />
                      ) : (
                        <span
                          className="w-7 h-7 rounded bg-muted shrink-0"
                          aria-hidden
                        />
                      )}
                      <span className="truncate flex-1">{p.name}</span>
                      <span
                        className={
                          isActive ? "opacity-70" : "text-muted-foreground"
                        }
                      >
                        {p.video_count} videos
                      </span>
                    </div>
                  );
                }
                return (
                  <div
                    key="create"
                    id={id}
                    role="option"
                    tabIndex={-1}
                    aria-selected={isActive}
                    onMouseEnter={() => setActive(i)}
                    onMouseDown={(e) => {
                      e.preventDefault();
                      commit(opt);
                    }}
                    className={`px-2 py-1.5 text-sm cursor-pointer ${
                      isActive
                        ? "bg-accent text-accent-foreground"
                        : "text-primary hover:bg-accent/50"
                    }`}
                  >
                    + Create new person "{opt.name}"
                  </div>
                );
              })}
            </div>
          )}

          <input
            ref={inputRef}
            role="combobox"
            aria-expanded={showList}
            aria-controls={listId}
            aria-haspopup="listbox"
            aria-autocomplete="list"
            aria-activedescendant={
              showList && activeIdx >= 0 ? optId(activeIdx) : undefined
            }
            aria-label="Name this person"
            disabled={disabled}
            value={q}
            placeholder="Name this person…"
            onChange={(e) => {
              const v = e.target.value;
              setQ(v);
              setActive(-1);
              if (v.trim()) openList();
              else setOpen(false);
            }}
            onFocus={() => {
              if (q.trim()) openList();
            }}
            onKeyDown={onKeyDown}
            className="w-full bg-background border border-border rounded px-3 py-2 text-sm
                     focus:outline-hidden focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-40"
          />
        </div>

        <button
          type="button"
          disabled={!canCommit}
          onClick={commitPrimary}
          data-merge={mergeTarget ? "true" : "false"}
          className={`w-full px-4 py-2 text-sm font-medium rounded transition disabled:opacity-40 bg-primary text-primary-foreground hover:bg-primary/90`}
        >
          {primaryLabel}
        </button>
      </div>
    );
  },
);
