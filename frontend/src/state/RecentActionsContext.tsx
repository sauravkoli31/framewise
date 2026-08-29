import { useQueryClient } from "@tanstack/react-query";
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useReducer,
  useRef,
} from "react";
import { invalidateIdentityQueries } from "../hooks/queries/identity";
import { undoAction } from "../lib/api/client";

export interface RecentAction {
  id: string;
  message: string;
  detail: string;
  undoToken: string;
  createdAt: number;
  state: "undoable" | "undoing" | "undone" | "unavailable";
  error?: string;
}

type NewAction = Pick<RecentAction, "message" | "detail" | "undoToken">;
type StateAction =
  | { type: "add"; action: RecentAction }
  | { type: "undoing"; id: string }
  | { type: "undone"; id: string }
  | { type: "unavailable"; id: string; error: string };

function reducer(state: RecentAction[], action: StateAction) {
  if (action.type === "add") return [action.action, ...state].slice(0, 10);
  return state.map((item) => {
    if (item.id !== action.id) return item;
    if (action.type === "undoing")
      return { ...item, state: "undoing" as const, error: undefined };
    if (action.type === "undone")
      return { ...item, state: "undone" as const, error: undefined };
    return {
      ...item,
      state: "unavailable" as const,
      error: action.error,
    };
  });
}

interface RecentActionsValue {
  actions: RecentAction[];
  addAction: (action: NewAction) => string;
  undoActionById: (id: string) => Promise<void>;
}

const RecentActionsContext = createContext<RecentActionsValue | null>(null);
let fallbackId = 0;

function makeId() {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto)
    return crypto.randomUUID();
  fallbackId += 1;
  return `recent-${Date.now()}-${fallbackId}`;
}

export function RecentActionsProvider({ children }: { children: ReactNode }) {
  const [actions, dispatch] = useReducer(reducer, []);
  const actionsRef = useRef(actions);
  const queryClient = useQueryClient();

  useEffect(() => {
    actionsRef.current = actions;
  }, [actions]);

  const addAction = useCallback((action: NewAction) => {
    const id = makeId();
    dispatch({
      type: "add",
      action: {
        ...action,
        id,
        createdAt: Date.now(),
        state: "undoable",
      },
    });
    return id;
  }, []);

  const undoActionById = useCallback(
    async (id: string) => {
      const action = actionsRef.current.find((item) => item.id === id);
      if (action?.state !== "undoable") return;
      dispatch({ type: "undoing", id });
      try {
        await undoAction(action.undoToken);
        dispatch({ type: "undone", id });
        invalidateIdentityQueries(queryClient);
      } catch (error) {
        dispatch({
          type: "unavailable",
          id,
          error:
            error instanceof Error ? error.message : "Undo is unavailable.",
        });
      }
    },
    [queryClient],
  );
  const value = useMemo(
    () => ({ actions, addAction, undoActionById }),
    [actions, addAction, undoActionById],
  );

  return (
    <RecentActionsContext.Provider value={value}>
      {children}
    </RecentActionsContext.Provider>
  );
}

export function useRecentActions() {
  const value = useContext(RecentActionsContext);
  if (!value)
    throw new Error(
      "useRecentActions must be used within RecentActionsProvider",
    );
  return value;
}
