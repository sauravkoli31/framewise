import { ArrowRight, ScanFace } from "lucide-react";
import { Link } from "react-router-dom";
import { useReviewSummary } from "../hooks/queries/review";
import { useLiveIdentity } from "../state/LiveIdentityContext";

export function ReadyToReviewBanner() {
  const { total } = useReviewSummary();
  const { active } = useLiveIdentity();
  if (total === 0) return null;

  const label = `${total} face ${total === 1 ? "group" : "groups"} ready to review`;
  return (
    <Link
      to="/review"
      aria-label={label}
      className="mb-5 flex items-center gap-3 rounded-2xl border border-primary/30 bg-primary/5 px-4 py-3 transition-colors hover:border-primary/60 motion-reduce:transition-none"
    >
      <ScanFace className="size-5 shrink-0 text-primary" aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <p className="font-semibold">{label}</p>
        {active && (
          <p className="text-sm text-muted-foreground">
            More may appear while videos are processing.
          </p>
        )}
      </div>
      <ArrowRight className="size-4 shrink-0 text-primary" aria-hidden="true" />
    </Link>
  );
}
