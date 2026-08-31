import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { identityKeys } from "../../hooks/queries/identity";
import { peopleKeys } from "../../hooks/queries/people";
import { reviewKeys } from "../../hooks/queries/review";
import { LiveIdentityProvider, useLiveIdentity } from "../LiveIdentityContext";

const progressState = vi.hoisted(() => ({
  active: true,
  detected: 1,
}));

vi.mock("../../hooks/queries/progress", () => ({
  useProgressStream: () => ({
    active: progressState.active,
    data: { totals: { detected: progressState.detected } },
    isLoading: false,
  }),
}));

function Probe() {
  const live = useLiveIdentity();
  return (
    <div>
      {live.active ? "active" : "idle"}:{live.detectedRevision}
    </div>
  );
}

function Harness({
  client,
  children,
}: {
  client: QueryClient;
  children: ReactNode;
}) {
  return (
    <QueryClientProvider client={client}>
      <LiveIdentityProvider>{children}</LiveIdentityProvider>
    </QueryClientProvider>
  );
}

test("publishes each detected-video edge and invalidates lightweight identity reads", async () => {
  const client = new QueryClient();
  client.setQueryData(reviewKeys.summary, { total: 1 });
  client.setQueryData(peopleKeys.list, { items: [] });
  client.setQueryData(identityKeys.attention, { summary: {} });

  const view = render(
    <Harness client={client}>
      <Probe />
    </Harness>,
  );

  expect(screen.getByText("active:0")).toBeInTheDocument();
  progressState.detected = 2;
  view.rerender(
    <Harness client={client}>
      <Probe />
    </Harness>,
  );

  await screen.findByText("active:1");
  await waitFor(() => {
    expect(client.getQueryState(reviewKeys.summary)?.isInvalidated).toBe(true);
    expect(client.getQueryState(peopleKeys.list)?.isInvalidated).toBe(true);
    expect(client.getQueryState(identityKeys.attention)?.isInvalidated).toBe(
      true,
    );
  });
});
