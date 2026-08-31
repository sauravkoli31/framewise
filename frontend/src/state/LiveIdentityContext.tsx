import { useQueryClient } from "@tanstack/react-query";
import {
  createContext,
  type ReactNode,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { identityKeys } from "../hooks/queries/identity";
import { peopleKeys } from "../hooks/queries/people";
import { useProgressStream } from "../hooks/queries/progress";
import { reviewKeys } from "../hooks/queries/review";

export type LiveIdentityState = {
  active: boolean;
  detectedRevision: number;
};

const idleState: LiveIdentityState = { active: false, detectedRevision: 0 };
const LiveIdentityContext = createContext<LiveIdentityState>(idleState);

export const LiveIdentityTestContext = LiveIdentityContext;

export function LiveIdentityProvider({ children }: { children: ReactNode }) {
  const progress = useProgressStream();
  const queryClient = useQueryClient();
  const detected = progress.data?.totals.detected;
  const previousDetected = useRef<number | undefined>(undefined);
  const [detectedRevision, setDetectedRevision] = useState(0);

  // Progress arrives from EventSource, an external system. Keep the inexpensive
  // global reads fresh on each completed-video edge; Review owns its expanded
  // queue and decides when it is safe to refetch it.
  useEffect(() => {
    const previous = previousDetected.current;
    previousDetected.current = detected;
    if (detected == null || previous == null || detected <= previous) return;

    void queryClient.invalidateQueries({ queryKey: reviewKeys.summary });
    void queryClient.invalidateQueries({ queryKey: peopleKeys.list });
    void queryClient.invalidateQueries({ queryKey: identityKeys.attention });
    setDetectedRevision((revision) => revision + 1);
  }, [detected, queryClient]);

  const value = useMemo(
    () => ({ active: progress.active, detectedRevision }),
    [progress.active, detectedRevision],
  );

  return (
    <LiveIdentityContext.Provider value={value}>
      {children}
    </LiveIdentityContext.Provider>
  );
}

export function useLiveIdentity(): LiveIdentityState {
  return useContext(LiveIdentityContext);
}
