import {
  createContext,
  type ReactNode,
  useContext,
  useMemo,
  useState,
} from "react";

interface MatchReviewValue {
  modalOpen: boolean;
  setModalOpen: (o: boolean) => void;
  personId?: number;
}

const Ctx = createContext<MatchReviewValue | null>(null);

/** @internal — test seam: lets tests read the context value directly. */
export const MatchReviewTestContext = Ctx;

export function MatchReviewProvider({
  personId,
  children,
}: {
  personId?: number;
  children: ReactNode;
}) {
  const [modalOpen, setModalOpen] = useState(false);
  const value = useMemo(
    () => ({ modalOpen, setModalOpen, personId }),
    [modalOpen, personId],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useMatchReview(): MatchReviewValue {
  const v = useContext(Ctx);
  if (!v)
    throw new Error("useMatchReview must be used within MatchReviewProvider");
  return v;
}
