import { createContext, useContext, useState, type ReactNode } from "react";

type Ctx = { content: ReactNode; setContent: (n: ReactNode) => void };
const JobsDrawerCtx = createContext<Ctx | null>(null);

export function JobsDrawerProvider({ children }: { children: ReactNode }) {
  const [content, setContent] = useState<ReactNode>(null);
  return <JobsDrawerCtx.Provider value={{ content, setContent }}>{children}</JobsDrawerCtx.Provider>;
}
export function useJobsDrawer() {
  const c = useContext(JobsDrawerCtx);
  if (!c) throw new Error("JobsDrawer used outside provider");
  return c;
}
export function JobsDrawerSlot() {
  const { content } = useJobsDrawer();
  return <div data-testid="jobs-drawer-slot">{content}</div>;
}
