import { Pencil } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ClusteringQualityCard } from "../components/ClusteringQualityCard";
import { EmptyState } from "../components/EmptyState";
import { ImageSizeSlider } from "../components/ImageSizeSlider";
import { MatchProgressBanner } from "../components/photos/MatchProgressBanner";
import { PhotosPanel } from "../components/photos/PhotosPanel";
import { ReviewMatchesModal } from "../components/photos/ReviewMatchesModal";
import { VirtualGrid } from "../components/VirtualGrid";
import { usePeople, useRenamePerson } from "../hooks/queries/people";
import { useReviewSummary } from "../hooks/queries/review";
import { useTileSize } from "../hooks/useTileSize";
import type { Person } from "../lib/api/models";
import { artifactUrl } from "../lib/format";
import { MatchReviewProvider } from "../state/MatchReviewContext";

function ReviewBanner() {
  const { total, isLoading, isError } = useReviewSummary();
  if (isLoading || isError || total <= 0) return null;
  return (
    <div
      data-testid="review-banner"
      className="mb-4 flex items-center justify-between gap-3 rounded-lg border bg-card px-4 py-3"
    >
      <span className="text-sm">
        {total} face group{total === 1 ? "" : "s"} waiting to be named
      </span>
      <Button
        asChild
        variant="link"
        size="sm"
        className="shrink-0 text-primary"
      >
        <Link to="/review">Review now →</Link>
      </Button>
    </div>
  );
}

interface PersonCardProps {
  p: Person;
}

function PersonCard({ p }: PersonCardProps) {
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(p.name);
  const cover = artifactUrl("crops", p.cover_crop_sha);
  const rename = useRenamePerson({ onSuccess: () => setEditing(false) });

  return (
    <div className="group relative bg-card border border-border rounded-lg overflow-hidden">
      {/* Primary action: navigate to person detail page */}
      <Link
        to={`/people/${p.id}`}
        aria-label={p.name}
        className="block aspect-square bg-black/40"
      >
        {cover ? (
          <img
            src={cover}
            alt={p.name}
            className="w-full h-full object-cover"
          />
        ) : (
          <div className="w-full h-full grid place-items-center text-white/30 text-[13px]">
            no face
          </div>
        )}
      </Link>
      {!editing && (
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={() => {
            setName(p.name);
            setEditing(true);
          }}
          aria-label={`Rename ${p.name}`}
          className="absolute right-2 top-2 z-10 bg-background/70 text-foreground backdrop-blur-sm hover:bg-background/90 opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100"
        >
          <Pencil />
        </Button>
      )}
      <div className="p-2">
        {editing ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              rename.mutate({ id: p.id, name });
            }}
            className="flex gap-1"
          >
            <Input
              value={name}
              onChange={(e) => setName(e.target.value)}
              aria-label={`New name for ${p.name}`}
              autoFocus
              className="min-w-0 flex-1 h-7 text-sm px-1"
            />
            <Button
              type="submit"
              variant="ghost"
              size="xs"
              disabled={rename.isPending}
            >
              save
            </Button>
          </form>
        ) : (
          // Secondary "See in library" link: retained from original
          <Link
            to={`/library?people=${p.id}`}
            className="block truncate text-sm hover:text-primary"
          >
            {p.name}
          </Link>
        )}
        <p className="text-[13px] opacity-50">
          in {p.video_count} video{p.video_count === 1 ? "" : "s"}
        </p>
        {/* Per-card action: enrich — navigate to person detail where panel is seeded */}
        {!editing && (
          <Button
            type="button"
            variant="ghost"
            size="xs"
            className="mt-1 w-full text-[12px] text-muted-foreground hover:text-foreground"
            aria-label={`Find more / set photo for ${p.name}`}
            asChild
          >
            <Link to={`/people/${p.id}`}>Find more / set photo</Link>
          </Button>
        )}
      </div>
    </div>
  );
}

function PeopleInner() {
  const { data, isLoading } = usePeople();
  /** Person-card min width (px), user-adjustable + persisted. */
  const [tile, setTile] = useTileSize("people-tile", 150);
  const [panelOpen, setPanelOpen] = useState(false);

  if (isLoading) return <div className="opacity-60">Loading…</div>;
  const people = data?.items ?? [];
  const count = people.length;

  if (people.length === 0) {
    return (
      <div className="flex flex-col lg:flex-row gap-6">
        <div className="flex-1 min-w-0">
          <header className="mb-6 flex items-start justify-between gap-4">
            <div>
              <p className="text-eyebrow mb-1">People</p>
              <h1 className="font-display text-3xl font-bold tracking-tight">
                No people yet
              </h1>
            </div>
            {/* lg+: panel visible in rail — no toggle needed */}
            <Button
              type="button"
              className="lg:hidden"
              onClick={() => setPanelOpen((o) => !o)}
              data-testid="add-photos-toggle"
            >
              Add photos
            </Button>
          </header>
          <ReviewBanner />
          <MatchProgressBanner />
          <div className="mb-4">
            <ClusteringQualityCard />
          </div>
          <EmptyState
            title="No people yet"
            hint="Once videos are scanned, recognized faces are grouped here for naming."
          />
        </div>
        {/* Right rail (lg+) — always visible */}
        <div className="hidden lg:block shrink-0">
          <PhotosPanel />
        </div>
        {/* Narrow fallback — toggled */}
        {panelOpen && (
          <div className="lg:hidden">
            <PhotosPanel />
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="flex flex-col lg:flex-row gap-6">
      <div className="flex-1 min-w-0">
        <header className="mb-6 flex items-start justify-between gap-4">
          <div>
            <p className="text-eyebrow mb-1">
              {count} {count === 1 ? "person" : "people"}
            </p>
            <h1 className="font-display text-3xl font-bold tracking-tight">
              People
            </h1>
          </div>
          <div className="flex items-center gap-2 shrink-0 mt-1">
            {/* Narrow toggle (< lg) */}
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
          </div>
        </header>
        <ReviewBanner />
        <MatchProgressBanner />
        <div className="mb-4">
          <ClusteringQualityCard />
        </div>
        <div className="mb-3 flex items-center justify-end">
          <ImageSizeSlider
            value={tile}
            onChange={setTile}
            min={110}
            max={280}
          />
        </div>
        {/*
          aspect = tile / (tile + 56): approximates the card's intrinsic ratio
          (cover height ≈ cell width + ~56px text rows). `tile` tracks the MIN
          column width; when columns stretch wider the cover grows proportionally
          while the text stays ~56px, so this slightly under-estimates row height.
          The error is bounded to one breakpoint worth of stretch, and VirtualGrid's
          4-row overscan absorbs any residual gap before the next render.
        */}
        <div data-testid="people">
          <VirtualGrid
            items={people}
            columns={4}
            minColWidth={tile}
            aspect={tile / (tile + 56)}
            gap={12}
            window
            renderItem={(p) => <PersonCard key={p.id} p={p} />}
          />
        </div>
        {/* Narrow fallback panel — toggled */}
        {panelOpen && (
          <div className="mt-4 lg:hidden">
            <PhotosPanel />
          </div>
        )}
      </div>
      {/* Right rail (lg+) — always visible */}
      <div className="hidden lg:block shrink-0">
        <PhotosPanel />
      </div>
    </div>
  );
}

export function People() {
  return (
    <MatchReviewProvider>
      <PeopleInner />
      <ReviewMatchesModal />
    </MatchReviewProvider>
  );
}
