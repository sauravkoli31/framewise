import { CheckCircle2, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useSearch } from "@/hooks/queries/people";
import { useMatchReview } from "@/state/MatchReviewContext";
import { useActiveSearch } from "@/state/useActiveSearch";

export function MatchProgressBanner() {
  const { searchId } = useActiveSearch();
  const { data: search } = useSearch(searchId, { enabled: searchId != null });
  const { setModalOpen, personId } = useMatchReview();

  if (!searchId || !search) return null;

  // Compute a single live-region message for the current state.
  let liveMessage = "";
  if (search.status === "pending" || search.status === "running") {
    liveMessage = `Scanning library, ${search.percent} percent`;
  } else if (search.status === "failed") {
    liveMessage = "Search failed";
  } else {
    // ready
    const n = search.result?.counts.videos ?? 0;
    const clusters = search.result?.clusters.length ?? 0;
    liveMessage =
      n === 0
        ? "No matching videos found"
        : clusters === 0
          ? "All possible matches confirmed"
          : `Found ${n} matching videos`;
  }

  // Single persistent live region — always rendered (for this mounted branch),
  // text content changes with state so AT announces transitions.
  const liveRegion = (
    <output aria-live="polite" className="sr-only">
      {liveMessage}
    </output>
  );

  if (search.status === "pending" || search.status === "running") {
    return (
      <div
        data-testid="match-banner"
        className="flex items-center gap-3 rounded-lg border bg-card px-4 py-2 text-sm"
      >
        <Loader2 className="size-4 animate-spin text-muted-foreground" />
        <span>Scanning your library for matches…</span>
        <span
          role="progressbar"
          aria-label="Match scan progress"
          aria-valuenow={search.percent}
          aria-valuemin={0}
          aria-valuemax={100}
          className="ml-auto tabular-nums text-muted-foreground"
        >
          {search.percent}%
        </span>
        {liveRegion}
      </div>
    );
  }

  if (search.status === "failed") {
    return (
      <div
        data-testid="match-banner"
        className="rounded-lg border border-destructive/40 bg-destructive/10 px-4 py-2 text-sm text-destructive"
      >
        Match search failed
        {search.failure_reason ? `: ${search.failure_reason}` : ""}. Try another
        photo.
        {liveRegion}
      </div>
    );
  }

  // status === "ready"
  const n = search.result?.counts.videos ?? 0;
  const clusterCount = search.result?.clusters.length ?? 0;

  if (n === 0) {
    return (
      <div
        data-testid="match-banner"
        className="flex items-center gap-3 rounded-lg border bg-card px-4 py-2 text-sm text-muted-foreground"
      >
        No matching videos found.
        {personId == null && (
          <Button
            data-testid="create-anyway"
            size="sm"
            variant="secondary"
            className="ml-auto"
            onClick={() => setModalOpen(true)}
          >
            Create this person anyway
          </Button>
        )}
        {liveRegion}
      </div>
    );
  }

  // Matching videos exist, but every matching face group is already assigned to
  // a person — there is nothing new to tag. Show a success banner, not a Review
  // CTA (opening the modal would only say "no new face groups").
  if (clusterCount === 0) {
    return (
      <div
        data-testid="match-banner"
        className="flex items-center gap-3 rounded-lg border border-green-600/40 bg-green-600/10 px-4 py-2 text-sm text-green-700 dark:text-green-400"
      >
        <CheckCircle2 className="size-4" />
        All possible matches confirmed.
        {liveRegion}
      </div>
    );
  }

  return (
    <div
      data-testid="match-banner"
      className="flex items-center gap-3 rounded-lg border bg-card px-4 py-2 text-sm"
    >
      Found <strong>{n} videos</strong> that may match.
      <Button
        data-testid="review-cta"
        size="sm"
        className="ml-auto"
        onClick={() => setModalOpen(true)}
      >
        Review {n} match{n === 1 ? "" : "es"}
      </Button>
      {liveRegion}
    </div>
  );
}
