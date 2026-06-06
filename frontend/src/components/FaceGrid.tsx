import type { ClusterFace } from "../lib/api/models";
import { artifactUrl } from "../lib/format";

export function FaceGrid({ faces, selected, onToggle }: {
  faces: ClusterFace[]; selected: Set<number>; onToggle: (id: number) => void;
}) {
  return (
    <div data-testid="face-grid" className="grid grid-cols-4 sm:grid-cols-6 lg:grid-cols-8 gap-2">
      {faces.map((f) => {
        const on = selected.has(f.id);
        return (
          <button key={f.id} type="button" aria-pressed={on} onClick={() => onToggle(f.id)}
            className={`relative aspect-square rounded overflow-hidden border-2 ${
              on ? "border-accent" : "border-transparent hover:border-white/30"}`}>
            <img src={artifactUrl("crops", f.crop_sha) ?? ""} alt={`face ${f.id}`} loading="lazy"
              className="w-full h-full object-cover" />
            {on && <span className="absolute top-0.5 right-0.5 text-[10px] bg-accent text-black px-1 rounded">✓</span>}
          </button>
        );
      })}
    </div>
  );
}
