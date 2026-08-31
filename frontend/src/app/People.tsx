import { Pencil } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ClusteringQualityCard } from "../components/ClusteringQualityCard";
import { EmptyState } from "../components/EmptyState";
import { ImageSizeSlider } from "../components/ImageSizeSlider";
import { CreatePersonFromPhotos } from "../components/people/CreatePersonFromPhotos";
import { IdentityAttentionSection } from "../components/people/IdentityAttentionSection";
import { MatchProgressBanner } from "../components/photos/MatchProgressBanner";
import { ReadyToReviewBanner } from "../components/ReadyToReviewBanner";
import { VirtualGrid } from "../components/VirtualGrid";
import { usePeople, useRenamePerson } from "../hooks/queries/people";
import { useTileSize } from "../hooks/useTileSize";
import type { Person } from "../lib/api/models";
import { artifactUrl } from "../lib/format";
import { MatchReviewProvider } from "../state/MatchReviewContext";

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

  if (isLoading) return <div className="opacity-60">Loading…</div>;
  const people = data?.items ?? [];
  const count = people.length;

  if (people.length === 0) {
    return (
      <div>
        <header className="mb-6 flex items-start justify-between gap-4">
          <div>
            <p className="text-eyebrow mb-1">People</p>
            <h1 className="font-display text-3xl font-bold tracking-tight">
              No people yet
            </h1>
          </div>
          <CreatePersonFromPhotos />
        </header>
        <ReadyToReviewBanner />
        <IdentityAttentionSection />
        <MatchProgressBanner />
        <div className="mb-4">
          <ClusteringQualityCard />
        </div>
        <EmptyState
          title="No people yet"
          hint="Once videos are scanned, recognized faces are grouped here for naming."
        />
      </div>
    );
  }

  return (
    <div>
      <header className="mb-6 flex items-start justify-between gap-4">
        <div>
          <p className="text-eyebrow mb-1">
            {count} {count === 1 ? "person" : "people"}
          </p>
          <h1 className="font-display text-3xl font-bold tracking-tight">
            People
          </h1>
        </div>
        <div className="mt-1 shrink-0">
          <CreatePersonFromPhotos />
        </div>
      </header>
      <ReadyToReviewBanner />
      <IdentityAttentionSection />
      <MatchProgressBanner />
      <div className="mb-4">
        <ClusteringQualityCard />
      </div>
      <div className="mb-3 flex items-center justify-end">
        <ImageSizeSlider value={tile} onChange={setTile} min={110} max={280} />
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
    </div>
  );
}

export function People() {
  return (
    <MatchReviewProvider>
      <PeopleInner />
    </MatchReviewProvider>
  );
}
