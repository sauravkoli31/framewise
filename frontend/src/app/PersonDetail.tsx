import { Trash2 } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { EmptyState } from "../components/EmptyState";
import { PersonMatchCandidates } from "../components/people/PersonMatchCandidates";
import { MatchProgressBanner } from "../components/photos/MatchProgressBanner";
import { PhotosPanel } from "../components/photos/PhotosPanel";
import { ReviewMatchesModal } from "../components/photos/ReviewMatchesModal";
import { VideoResults } from "../components/VideoResults";
import { useDeleteReference, usePerson } from "../hooks/queries/people";
import { artifactUrl } from "../lib/format";
import { MatchReviewProvider } from "../state/MatchReviewContext";

function PersonDetailInner() {
  const { id } = useParams<{ id: string }>();
  const personId = Number(id);

  const { data: person, isLoading, isError } = usePerson(personId);
  const [panelOpen, setPanelOpen] = useState(false);
  const [page, setPage] = useState(1);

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
  const hasReference = person.references.length > 0;
  // Use the first reference for delete (cover reference)
  const primaryRef = person.references[0] ?? null;

  return (
    <div
      className="flex flex-col lg:flex-row gap-6"
      data-testid="person-detail"
    >
      {/* Main column */}
      <div className="flex-1 min-w-0 space-y-6">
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
              in {person.video_count} video{person.video_count === 1 ? "" : "s"}
            </p>
            <div className="flex items-center gap-2">
              {/* Narrow toggle (< lg): reveals panel stacked below header */}
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="lg:hidden"
                onClick={() => setPanelOpen((o) => !o)}
                data-testid="add-photos-toggle"
              >
                Add photos
              </Button>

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

        {/* Narrow panel fallback — toggled */}
        {panelOpen && (
          <div className="lg:hidden">
            <PhotosPanel
              existingReferenceIds={person.references.map((r) => r.id)}
            />
          </div>
        )}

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

      {/* Right rail (lg+) — PhotosPanel always visible */}
      <div className="hidden lg:block shrink-0">
        <PhotosPanel
          existingReferenceIds={person.references.map((r) => r.id)}
        />
      </div>

      {/* Modal — mounted once inside provider */}
      <ReviewMatchesModal />
    </div>
  );
}

export function PersonDetail() {
  const { id } = useParams<{ id: string }>();
  const personId = Number(id);
  return (
    <MatchReviewProvider personId={personId}>
      <PersonDetailInner />
    </MatchReviewProvider>
  );
}
