import { ImagePlus } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { PhotosPanel } from "../photos/PhotosPanel";
import { ReviewMatchesModal } from "../photos/ReviewMatchesModal";

function PhotoSurface({
  existingReferenceIds,
  label,
}: {
  existingReferenceIds?: number[];
  label: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button
        type="button"
        variant="outline"
        data-testid="add-photos-toggle"
        onClick={() => setOpen(true)}
      >
        <ImagePlus aria-hidden="true" className="size-4" />
        {label}
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-h-[90vh] overflow-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{label}</DialogTitle>
            <DialogDescription>
              Upload clear photos, then review any matching face groups.
            </DialogDescription>
          </DialogHeader>
          <PhotosPanel existingReferenceIds={existingReferenceIds} />
        </DialogContent>
      </Dialog>
      <ReviewMatchesModal />
    </>
  );
}

export function CreatePersonFromPhotos({
  existingReferenceIds,
  label = "Add person from photos",
}: {
  existingReferenceIds?: number[];
  label?: string;
}) {
  return (
    <PhotoSurface existingReferenceIds={existingReferenceIds} label={label} />
  );
}
