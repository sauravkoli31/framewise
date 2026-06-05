import { render, screen } from "@testing-library/react";
import { useEffect } from "react";
import { JobsDrawerProvider, JobsDrawerSlot, useJobsDrawer } from "../JobsDrawer";

function Filler() {
  const { setContent } = useJobsDrawer();
  useEffect(() => {
    setContent(<div>drawer-body</div>);
  }, [setContent]);
  return null;
}
test("shell slot renders content provided by a feature module", () => {
  render(
    <JobsDrawerProvider>
      <Filler />
      <JobsDrawerSlot />
    </JobsDrawerProvider>,
  );
  expect(screen.getByText("drawer-body")).toBeInTheDocument();
});
