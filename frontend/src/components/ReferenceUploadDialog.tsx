import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import {
  peopleKeys,
  useAttachReference,
  useCreatePersonFromReference,
  useReference,
  useReferenceMatches,
  useUploadReference,
} from "../hooks/queries/people";
import { useUndoAction } from "../hooks/queries/review";
import type { ReferenceMatch } from "../lib/api/models";
import { artifactUrl } from "../lib/format";
import { CandidateTile } from "./CandidateTile";
import { EmptyState } from "./EmptyState";

const MAX_FILE_BYTES = 15 * 1024 * 1024; // 15 MB
const ALLOWED_TYPES = ["image/jpeg", "image/png"];

export interface ReferenceUploadDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Set when enriching an existing person; absent for create mode. */
  personId?: number;
  personName?: string;
}

/**
 * Upload flow step tracked in state. `embedding` means the reference has been
 * created server-side but we haven't seen `status=ready|failed` yet. The
 * *displayed* phase is derived synchronously each render by checking the live
 * query data — this avoids a lagging useEffect and makes the component
 * directly testable with mocked hooks.
 *
 * Note: there is no `confirming` step here. When the user clicks "Attach" /
 * "Create person" the mutation fires immediately; `isPending` on the mutation
 * handles the in-flight visual state.
 */
type UploadStep = "idle" | "uploading" | "embedding" | "done";

const TIER_ORDER = ["strong", "likely", "possible"] as const;
type Tier = (typeof TIER_ORDER)[number];

const TIER_LABEL: Record<Tier, string> = {
  strong: "Strong",
  likely: "Likely",
  possible: "Possible",
};

/** Selection key: `cluster_id-version` */
function selKey(m: ReferenceMatch) {
  return `${m.cluster_id}-${m.version}`;
}

function groupByTier(items: ReferenceMatch[]): Record<Tier, ReferenceMatch[]> {
  const out: Record<Tier, ReferenceMatch[]> = {
    strong: [],
    likely: [],
    possible: [],
  };
  for (const m of items) {
    const t = m.tier as Tier;
    if (t in out) out[t].push(m);
  }
  return out;
}

export function ReferenceUploadDialog({
  open,
  onOpenChange,
  personId,
  personName,
}: ReferenceUploadDialogProps) {
  const isEnrich = personId != null;
  const navigate = useNavigate();

  // ── State ────────────────────────────────────────────────────────────────
  const [step, setStep] = useState<UploadStep>("idle");
  const [refId, setRefId] = useState<number>(0);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [selectedKeys, setSelectedKeys] = useState<Set<string>>(new Set());
  const [name, setName] = useState(personName ?? "");
  const [setCover, setSetCover] = useState(true);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const browseButtonRef = useRef<HTMLButtonElement>(null);
  const statusId = useId();
  const selectedCountId = useId();

  // ── Cleanup preview URL on unmount ────────────────────────────────────────
  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  // ── Reset on close ────────────────────────────────────────────────────────
  useEffect(() => {
    if (!open) {
      setStep("idle");
      setRefId(0);
      setValidationError(null);
      setPreviewUrl(null); // triggers [previewUrl] cleanup to revoke the URL
      setSelectedKeys(new Set());
      setName(personName ?? "");
      setSetCover(true);
    }
  }, [open, personName]);

  // ── Data queries ──────────────────────────────────────────────────────────
  const uploadMut = useUploadReference();

  const refQuery = useReference(refId, {
    enabled: refId > 0 && step === "embedding",
  });
  const refData = refQuery.data;
  const refStatus = refData?.status;

  // Derive effective display phase synchronously from live query data.
  // This avoids a lagging useEffect and makes the component react in one render.
  type DisplayPhase =
    | "idle"
    | "uploading"
    | "embedding"
    | "candidates"
    | "error"
    | "done";
  let phase: DisplayPhase = step;
  if (step === "embedding") {
    if (refStatus === "ready") phase = "candidates";
    else if (refStatus === "failed") phase = "error";
    // else stay "embedding"
  }

  const matchesQuery = useReferenceMatches(refId, {
    personId,
    enabled: phase === "candidates",
  });

  const matches = matchesQuery.data?.items ?? [];
  const byTier = groupByTier(matches);

  const qc = useQueryClient();

  // Undo mutation: cid=0 — cluster-specific invalidations inside useUndoAction
  // are no-ops, but reviewKeys.queue is covered. We add people + videos here so
  // the People list and person detail reflect the reverted state immediately.
  const undoMut = useUndoAction(0, {
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: peopleKeys.list });
      void qc.invalidateQueries({
        queryKey:
          personId != null ? peopleKeys.detail(personId) : peopleKeys.list,
      });
      void qc.invalidateQueries({ queryKey: ["videos"] });
    },
    onError: () => {
      toast.error("Couldn't undo — the action may have already been reversed.");
    },
  });

  const createMut = useCreatePersonFromReference({
    onSuccess: (r, _vars) => {
      setStep("done");
      onOpenChange(false);
      // Navigate to the new person's detail page. A reference-only person (no
      // selected clusters) would otherwise be unreachable from the dialog.
      navigate(`/people/${r.id}`);
      toast.success(`Person "${r.name}" created.`, {
        action: {
          label: "Undo",
          onClick: () => undoMut.mutate(r.undo_token),
        },
      });
    },
    onError: (_e) => {
      setStep("idle");
    },
  });

  const attachMut = useAttachReference({
    onSuccess: (r, _vars) => {
      setStep("done");
      onOpenChange(false);
      toast.success(
        `Reference attached${personName ? ` to ${personName}` : ""}.`,
        {
          action: {
            label: "Undo",
            onClick: () => undoMut.mutate(r.undo_token),
          },
        },
      );
    },
    onError: (_e) => {
      setStep("idle");
    },
  });

  // ── File validation + upload ───────────────────────────────────────────────
  const handleFiles = useCallback(
    (files: FileList | null) => {
      if (!files || files.length === 0) return;
      const file = files[0];

      // client-side validation
      if (!ALLOWED_TYPES.includes(file.type)) {
        setValidationError(
          "Unsupported image type. Please use a JPEG or PNG photo.",
        );
        return;
      }
      if (file.size > MAX_FILE_BYTES) {
        setValidationError("File is too large. Maximum size is 15 MB.");
        return;
      }

      setValidationError(null);

      // object-URL preview (revoke old one first)
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      setPreviewUrl(URL.createObjectURL(file));

      const form = new FormData();
      form.append("file", file);

      setStep("uploading");
      uploadMut.mutate(form, {
        onSuccess: (data) => {
          setRefId(data.reference_id);
          setStep("embedding");
        },
        onError: () => {
          setStep("idle");
        },
      });
    },
    [previewUrl, uploadMut],
  );

  const handleFileInputChange = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      handleFiles(e.target.files);
      // reset so the same file can be picked again
      e.target.value = "";
    },
    [handleFiles],
  );

  const handleDrop = useCallback(
    (e: React.DragEvent<HTMLDivElement>) => {
      e.preventDefault();
      handleFiles(e.dataTransfer.files);
    },
    [handleFiles],
  );

  // ── Selection helpers ─────────────────────────────────────────────────────
  const toggleKey = (key: string) => {
    setSelectedKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const selectAllStrong = () => {
    setSelectedKeys((prev) => {
      const next = new Set(prev);
      for (const m of byTier.strong) next.add(selKey(m));
      return next;
    });
  };

  // ── Confirm ───────────────────────────────────────────────────────────────
  const handleConfirm = () => {
    const selectedMatches = matches.filter((m) => selectedKeys.has(selKey(m)));
    const cluster_ids = selectedMatches.map((m) => m.cluster_id);
    const versions = selectedMatches.map((m) => m.version);

    if (isEnrich && personId != null) {
      attachMut.mutate({
        person_id: personId,
        ref_id: refId,
        cluster_ids,
        versions,
        set_cover: setCover,
      });
    } else {
      createMut.mutate({
        name: name.trim(),
        reference_ids: [refId],
        cluster_ids,
        versions,
        set_cover: setCover,
      });
    }
  };

  // ── Live region status text ───────────────────────────────────────────────
  let liveText = "";
  if (phase === "uploading") liveText = "Uploading photo…";
  else if (phase === "embedding") liveText = "Analyzing photo…";
  else if (phase === "candidates" && matches.length > 0)
    liveText = `${matches.length} match${matches.length === 1 ? "" : "es"} found`;
  else if (phase === "candidates" && matches.length === 0)
    liveText = "No matches found";
  else if (phase === "error" && refStatus === "failed")
    liveText = "No face found";
  else if (phase === "error") liveText = "An error occurred";

  const isPending = createMut.isPending || attachMut.isPending;
  const dialogTitle = isEnrich
    ? `Add photo for ${personName ?? "person"}`
    : "Add person from photo";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className="max-w-3xl"
        onOpenAutoFocus={(e) => {
          e.preventDefault();
          browseButtonRef.current?.focus();
        }}
      >
        <DialogHeader>
          <DialogTitle>{dialogTitle}</DialogTitle>
        </DialogHeader>

        {/* Aria-live status */}
        <span
          id={statusId}
          role="status"
          aria-live="polite"
          aria-atomic="true"
          className="sr-only"
        >
          {liveText}
        </span>

        {/* Drop zone / file picker — shown in idle, or when a validation error occurs */}
        {(phase === "idle" || validationError) && (
          <section
            aria-label="Photo drop zone"
            className="flex flex-col items-center gap-3 rounded-lg border-2 border-dashed border-border p-8 text-center"
            onDrop={handleDrop}
            onDragOver={(e) => e.preventDefault()}
          >
            <p className="text-sm text-muted-foreground">
              Drag a photo here, or
            </p>
            <Button
              ref={browseButtonRef}
              type="button"
              variant="outline"
              aria-label="Browse for photo"
              onClick={() => fileInputRef.current?.click()}
            >
              Browse
            </Button>
            {validationError && (
              <p role="alert" className="text-sm font-medium text-destructive">
                {validationError}
              </p>
            )}
            <input
              ref={fileInputRef}
              type="file"
              accept="image/jpeg,image/png"
              className="sr-only"
              tabIndex={-1}
              aria-hidden="true"
              onChange={handleFileInputChange}
            />
          </section>
        )}

        {/* Uploading / embedding skeleton */}
        {(phase === "uploading" || phase === "embedding") && (
          <div className="space-y-3" data-testid="embedding-skeleton">
            {previewUrl && (
              <img
                src={previewUrl}
                alt="Preview of your upload"
                className="size-20 rounded-md object-cover ring-2 ring-border"
              />
            )}
            <Skeleton className="h-4 w-1/3" />
            <Skeleton className="h-32 w-full" />
            <Skeleton className="h-4 w-1/2" />
          </div>
        )}

        {/* Error: no face */}
        {phase === "error" && refStatus === "failed" && (
          <EmptyState
            title="No face found — try a clearer, front-facing photo."
            hint="The photo must contain at least one clearly visible face."
          />
        )}

        {/* Error: other */}
        {phase === "error" && refStatus !== "failed" && (
          <EmptyState title="Something went wrong. Please try again." />
        )}

        {/* Candidates phase */}
        {phase === "candidates" && (
          <div className="space-y-4">
            {/* Detected face preview */}
            {refData?.crop_sha && (
              <div className="flex items-start gap-4">
                <img
                  src={artifactUrl("crops", refData.crop_sha) ?? undefined}
                  alt="Detected face crop"
                  className="size-20 rounded-md object-cover ring-2 ring-border"
                />
                <div className="space-y-1 text-sm">
                  {(refData.faces_detected ?? 1) > 1 && (
                    <p className="text-muted-foreground">
                      {refData.faces_detected} faces found, using the clearest
                    </p>
                  )}
                  {(refData.quality_flags ?? 0) !== 0 && (
                    <p className="text-yellow-600 dark:text-yellow-400">
                      Low-quality detection — results may be less accurate.
                    </p>
                  )}
                </div>
              </div>
            )}

            {/* Controls row */}
            <div className="flex items-center justify-between gap-2">
              <p className="text-sm text-muted-foreground">
                Select clusters to assign to this person.
              </p>
              {byTier.strong.length > 0 && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={selectAllStrong}
                  aria-label="Select all strong matches"
                >
                  Select all strong
                </Button>
              )}
            </div>

            {/* Selected count live region */}
            <span
              id={selectedCountId}
              role="status"
              aria-live="polite"
              aria-atomic="true"
              className="sr-only"
            >
              {selectedKeys.size > 0
                ? `${selectedKeys.size} cluster${selectedKeys.size === 1 ? "" : "s"} selected`
                : "No clusters selected"}
            </span>

            {/* Scrollable candidate list */}
            {matches.length === 0 ? (
              <EmptyState title="No matches found yet." />
            ) : (
              <div className="max-h-96 overflow-y-auto space-y-4 pr-1">
                {TIER_ORDER.map((tier) => {
                  const tierItems = byTier[tier];
                  if (tierItems.length === 0) return null;
                  return (
                    <section
                      key={tier}
                      aria-label={`${TIER_LABEL[tier]} matches`}
                    >
                      <h3 className="mb-2 text-sm font-semibold capitalize text-muted-foreground">
                        {TIER_LABEL[tier]}
                      </h3>
                      <div className="grid grid-cols-4 gap-2 sm:grid-cols-6">
                        {tierItems.map((m) => {
                          const key = selKey(m);
                          const sha = m.hero_sha ?? m.sample_crops[0] ?? null;
                          return sha ? (
                            <CandidateTile
                              key={key}
                              imgSha={sha}
                              kind={m.hero_sha ? "hero_crops" : "crops"}
                              count={m.size}
                              selected={selectedKeys.has(key)}
                              onToggle={() => toggleKey(key)}
                              aria-label={
                                selectedKeys.has(key)
                                  ? "Deselect candidate"
                                  : "Select candidate"
                              }
                              data-testid={`candidate-${m.cluster_id}`}
                            />
                          ) : null;
                        })}
                      </div>
                    </section>
                  );
                })}
              </div>
            )}

            {/* Name input (create mode only) */}
            {!isEnrich && (
              <div className="space-y-1">
                <label
                  htmlFor="person-name"
                  className="text-sm font-medium leading-none"
                >
                  Person name
                </label>
                <Input
                  id="person-name"
                  aria-label="Person name"
                  placeholder="Enter a name…"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </div>
            )}

            {/* Set cover checkbox */}
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={setCover}
                onChange={(e) => setSetCover(e.target.checked)}
                className="rounded border-input"
              />
              Set as cover photo
            </label>
          </div>
        )}

        {/* Footer: confirm or try-again */}
        {phase === "candidates" && (
          <DialogFooter showCloseButton>
            <Button
              type="button"
              disabled={isPending || (!isEnrich && name.trim().length === 0)}
              onClick={handleConfirm}
            >
              {isEnrich ? "Attach" : "Create person"}
            </Button>
          </DialogFooter>
        )}

        {phase === "error" && (
          <DialogFooter showCloseButton>
            <Button
              type="button"
              variant="outline"
              onClick={() => {
                setStep("idle");
                setRefId(0);
              }}
            >
              Try another photo
            </Button>
          </DialogFooter>
        )}
      </DialogContent>
    </Dialog>
  );
}
