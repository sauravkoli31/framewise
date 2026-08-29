import { ImagePlus, Sparkles } from "lucide-react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { useIdentityAttention } from "../../hooks/queries/identity";
import { artifactUrl } from "../../lib/format";

function PersonAvatar({ name, sha }: { name: string; sha: string | null }) {
  const src = artifactUrl("crops", sha);
  return (
    <div className="size-12 shrink-0 overflow-hidden rounded-xl bg-muted">
      {src ? (
        <img src={src} alt="" className="size-full object-cover" />
      ) : (
        <span className="grid size-full place-items-center text-sm font-bold text-muted-foreground">
          {name.slice(0, 1).toUpperCase()}
        </span>
      )}
    </div>
  );
}

export function IdentityAttentionSection() {
  const query = useIdentityAttention();

  if (query.isLoading)
    return (
      <section aria-label="Needs attention" className="mb-6 animate-pulse">
        <div className="h-28 rounded-2xl bg-muted/60" />
      </section>
    );

  if (query.isError)
    return (
      <section
        aria-label="Needs attention"
        className="mb-6 rounded-2xl border border-border bg-card p-4"
      >
        <p className="text-sm text-muted-foreground">
          Identity suggestions could not be loaded.
        </p>
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="mt-3"
          onClick={() => void query.refetch()}
        >
          Try again
        </Button>
      </section>
    );

  const likely = query.data?.likely_people ?? [];
  const missing = query.data?.missing_references ?? [];
  if (likely.length === 0 && missing.length === 0) return null;

  return (
    <section aria-labelledby="attention-heading" className="mb-7">
      <div className="mb-3 flex items-end justify-between gap-3">
        <div>
          <p className="text-eyebrow mb-1">Identity queue</p>
          <h2 id="attention-heading" className="text-xl font-bold">
            Needs attention
          </h2>
        </div>
        <p className="text-sm text-muted-foreground">
          {likely.reduce((sum, item) => sum + item.group_count, 0)} likely ·{" "}
          {missing.length} missing photos
        </p>
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        {likely.map((person) => (
          <Link
            key={`likely-${person.person_id}`}
            to={`/review?person=${person.person_id}`}
            aria-label={`Review ${person.group_count} likely groups for ${person.name}`}
            className="group flex items-center gap-3 rounded-2xl border border-primary/25 bg-primary/5 p-3 transition-colors hover:border-primary/50 motion-reduce:transition-none"
          >
            <PersonAvatar name={person.name} sha={person.cover_crop_sha} />
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-primary">
                <Sparkles aria-hidden="true" className="size-3.5" />
                {person.top_confidence} match
              </div>
              <p className="truncate font-semibold">{person.name}</p>
              <p className="text-sm text-muted-foreground">
                {person.group_count} likely group
                {person.group_count === 1 ? "" : "s"} to review
              </p>
            </div>
            <span aria-hidden="true" className="text-primary">
              →
            </span>
          </Link>
        ))}
        {missing.map((person) => (
          <Link
            key={`reference-${person.person_id}`}
            to={`/people/${person.person_id}#references`}
            aria-label={`Add reference photo for ${person.name}`}
            className="group flex items-center gap-3 rounded-2xl border border-border bg-card p-3 transition-colors hover:border-primary/40 motion-reduce:transition-none"
          >
            <PersonAvatar name={person.name} sha={person.cover_crop_sha} />
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                <ImagePlus aria-hidden="true" className="size-3.5" />
                Reference needed
              </div>
              <p className="truncate font-semibold">{person.name}</p>
              <p className="text-sm text-muted-foreground">
                Seen in {person.video_count} video
                {person.video_count === 1 ? "" : "s"}
              </p>
            </div>
            <span aria-hidden="true" className="text-primary">
              →
            </span>
          </Link>
        ))}
      </div>
    </section>
  );
}
