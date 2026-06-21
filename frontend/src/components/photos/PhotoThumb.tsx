import type { ReferenceDetail } from "@/lib/api/models";
import { artifactUrl } from "@/lib/format";

export function PhotoThumb({ reference }: { reference: ReferenceDetail }) {
  const src = artifactUrl("reference", reference.image_sha);

  const box =
    reference.bbox && reference.image_w && reference.image_h
      ? {
          left: `${(reference.bbox[0] / reference.image_w) * 100}%`,
          top: `${(reference.bbox[1] / reference.image_h) * 100}%`,
          width: `${((reference.bbox[2] - reference.bbox[0]) / reference.image_w) * 100}%`,
          height: `${((reference.bbox[3] - reference.bbox[1]) / reference.image_h) * 100}%`,
        }
      : null;

  return (
    <div className="relative overflow-hidden rounded-lg border bg-muted">
      {src ? (
        <img
          src={src}
          alt="Reference"
          className="block w-full object-contain"
        />
      ) : (
        <div className="aspect-square w-full bg-muted" />
      )}
      {box && (
        <span
          data-testid="face-box"
          aria-hidden="true"
          className="pointer-events-none absolute rounded-sm border-2 border-primary"
          style={box}
        />
      )}
    </div>
  );
}
