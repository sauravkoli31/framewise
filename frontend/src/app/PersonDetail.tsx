import { Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { EmptyState } from "../components/EmptyState";
import { CreatePersonFromPhotos } from "../components/people/CreatePersonFromPhotos";
import { PersonMatchCandidates } from "../components/people/PersonMatchCandidates";
import { MatchProgressBanner } from "../components/photos/MatchProgressBanner";
import { VideoResults } from "../components/VideoResults";
import { useIdentityAttention } from "../hooks/queries/identity";
import { useDeleteReference, usePerson } from "../hooks/queries/people";
import { artifactUrl } from "../lib/format";
import { MatchReviewProvider } from "../state/MatchReviewContext";

function PersonDetailInner() {
  const { id } = useParams<{ id: string }>();
  const personId = Number(id);

  const { data: person, isLoading, isError } = usePerson(personId);
  const [page, setPage] = useState(1);
  const attention = useIdentityAttention();

  const deleteMut = useDeleteReference({
    onSuccess: () => {
      // query invalidation is handled inside useDeleteReference
    },
    onError: () => {
      // no-op — could add toast here
    },
  });

  if (isLoading) {
    return <div className="opacity-60">Loading…</div>;
  }

  if (isError || !person) {
    return <EmptyState title="Person not found." />;
  }

  const coverUrl = artifactUrl("crops", person.cover_crop_sha);
  const hasReference = person.references.some((ref) => ref.status === "ready");
  // Use the first reference for delete (cover reference)
  const primaryRef = person.references[0] ?? null;
  const likelyGroups =
    attention.data?.likely_people.find((item) => item.person_id === personId)
      ?.group_count ?? 0;

  return (
    <div className="space-y-6" data-testid="person-detail">
      <div className="space-y-6">
        {/* Header */}
        <div className="flex items-start gap-4">
          {/* Cover / reference photo */}
          <div className="size-24 shrink-0 overflow-hidden rounded-lg bg-card border border-border">
            {coverUrl ? (
              <img
                src={coverUrl}
                alt={person.name}
                className="w-full h-full object-cover"
              />
            ) : (
              <div className="w-full h-full grid place-items-center text-muted-foreground text-xs">
                no face
              </div>
            )}
          </div>

          {/* Name + actions */}
          <div className="flex-1 space-y-2">
            <h1 className="font-display text-3xl font-bold tracking-tight">
              {person.name}
            </h1>
            <p className="text-sm text-muted-foreground">
              {person.face_count} confirmed face
              {person.face_count === 1 ? "" : "s"} · in {person.video_count}{" "}
              video
              {person.video_count === 1 ? "" : "s"}
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <CreatePersonFromPhotos
                existingReferenceIds={person.references.map((ref) => ref.id)}
                label="Add reference photo"
              />

              {likelyGroups > 0 && (
                <Button asChild size="sm">
                  <Link to={`/review?person=${person.id}`}>
                    Review {likelyGroups} likely group
                    {likelyGroups === 1 ? "" : "s"}
                  </Link>
                </Button>
              )}

              {hasReference && primaryRef && (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="text-destructive hover:text-destructive"
                  disabled={deleteMut.isPending}
                  aria-label="Delete reference"
                  onClick={() =>
                    deleteMut.mutate({
                      person_id: person.id,
                      ref_id: primaryRef.id,
                    })
                  }
                >
                  <Trash2 className="mr-2 size-4" />
                  Delete reference
                </Button>
              )}
            </div>
          </div>
        </div>

        {/* Match progress banner */}
        <MatchProgressBanner />

        <section
          id="references"
          className="rounded-2xl border border-border bg-card p-4"
        >
          <p className="text-eyebrow mb-1">Identity reference</p>
          <h2 className="text-lg font-semibold">
            {hasReference ? "Reference ready" : "Reference photo needed"}
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            {hasReference
              ? `${person.references.length} reference photo${person.references.length === 1 ? "" : "s"} attached.`
              : "Add a clear photo to improve future suggestions for this person."}
          </p>
        </section>

        {/* No reference photo → surface likely matches from this person's
            existing video faces (confirmable), instead of a dead-end. The
            Photos panel (right rail) still offers photo upload as well. */}
        {!hasReference && (
          <PersonMatchCandidates personId={personId} personName={person.name} />
        )}

        {/* Videos grid */}
        <section>
          <h2 className="mb-3 text-lg font-semibold">Videos</h2>
          <VideoResults
            filters={{ people: [personId] }}
            page={page}
            onPageChange={setPage}
          />
        </section>
      </div>
    </div>
  );
}

export function PersonDetail() {
  const { id } = useParams<{ id: string }>();
  return (
    <MatchReviewProvider personId={Number(id)}>
      <PersonDetailInner />
    </MatchReviewProvider>
  );
}
