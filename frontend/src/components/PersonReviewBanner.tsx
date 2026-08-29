import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { usePeople } from "../hooks/queries/people";
import { useReviewQueue } from "../hooks/queries/review";

/** Shown in Library when a single person is selected: nudges the user to review
 *  unreviewed face groups that are likely the same person. Renders nothing
 *  while loading or when there are no candidates. */
export function PersonReviewBanner({ personId }: { personId: number }) {
  const { total, isLoading } = useReviewQueue({ person: personId });
  const { data, isLoading: peopleLoading } = usePeople();
  if (isLoading || peopleLoading || total <= 0) return null;
  const name =
    data?.items.find((p) => p.id === personId)?.name ?? "this person";
  return (
    <div
      data-testid="person-review-banner"
      className="flex items-center justify-between gap-3 rounded-lg border bg-card px-4 py-3"
    >
      <span className="text-sm">
        {total} more face group{total === 1 ? "" : "s"} look like {name}.
      </span>
      <Button
        asChild
        variant="link"
        size="sm"
        className="shrink-0 text-primary"
      >
        <Link to={`/review?person=${personId}`}>Review them →</Link>
      </Button>
    </div>
  );
}
