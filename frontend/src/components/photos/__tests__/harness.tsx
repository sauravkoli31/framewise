/**
 * Test harness for components that need MatchReviewContext + QueryClient +
 * a router with optional ?search= URL parameter.
 *
 * Usage:
 *   render(
 *     <MatchReviewContextTestHarness initialSearch={7} setModalOpen={spy}>
 *       <MatchProgressBanner />
 *     </MatchReviewContextTestHarness>
 *   )
 *
 * Control SearchStatus by intercepting at the MSW layer (server.use) — the
 * banner reads data through useSearch which hits GET /api/people/searches/:id.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { MatchReviewTestContext } from "../../../state/MatchReviewContext";

interface HarnessProps {
  children: ReactNode;
  /** Seed the ?search= URL param (numeric id). */
  initialSearch?: number;
  /** Override context values — defaults to no-op stubs. */
  modalOpen?: boolean;
  setModalOpen?: (o: boolean) => void;
  personId?: number;
  referenceIds?: number[];
  setReferenceIds?: (ids: number[]) => void;
}

export function MatchReviewContextTestHarness({
  children,
  initialSearch,
  modalOpen = false,
  setModalOpen = () => {},
  personId,
  referenceIds = [],
  setReferenceIds = () => {},
}: HarnessProps) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });

  const initialEntries =
    initialSearch != null ? [`/?search=${initialSearch}`] : ["/"];

  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={initialEntries}>
        <MatchReviewTestContext.Provider
          value={{
            modalOpen,
            setModalOpen,
            personId,
            referenceIds,
            setReferenceIds,
          }}
        >
          {children}
        </MatchReviewTestContext.Provider>
      </MemoryRouter>
    </QueryClientProvider>
  );
}
