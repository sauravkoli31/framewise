import { Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useSearch } from "@/hooks/queries/people";
import { useMatchReview } from "@/state/MatchReviewContext";
import { useActiveSearch } from "@/state/useActiveSearch";

export function MatchProgressBanner() {
  const { searchId } = useActiveSearch();
  const { data: search } = useSearch(searchId, { enabled: searchId != null });
  const { setModalOpen, personId } = useMatchReview();

  if (!searchId || !search) return null;

  const liveRegion = (msg: string) => (
    <span className="sr-only" role="status" aria-live="polite">
      {msg}
    </span>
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
          aria-valuenow={search.percent}
          aria-valuemin={0}
          aria-valuemax={100}
          className="ml-auto tabular-nums text-muted-foreground"
        >
          {search.percent}%
        </span>
        {liveRegion(`Scanning library, ${search.percent} percent`)}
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
        {liveRegion("Search failed")}
      </div>
    );
  }

  // status === "ready"
  const n = search.result?.counts.videos ?? 0;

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
        {liveRegion("No matching videos found")}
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
      {liveRegion(`Found ${n} matching videos`)}
    </div>
  );
}
