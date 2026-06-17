import type { VideoCardPerson } from "../lib/api/models";
import { artifactUrl } from "../lib/format";

export function FaceDots({
  people,
  max = 3,
}: {
  people?: VideoCardPerson[];
  max?: number;
}) {
  if (!people?.length) return null;
  const shown = people.slice(0, max);
  const extra = people.length - shown.length;
  return (
    <div className="flex items-center" data-testid="face-dots">
      {shown.map((p) => (
        <img
          key={p.id}
          src={artifactUrl("crops", p.cover_sha) ?? undefined}
          alt={p.name}
          title={p.name}
          className="-ml-2 h-5 w-5 rounded-full border-2 border-card bg-muted object-cover first:ml-0"
        />
      ))}
      {extra > 0 && (
        <span className="-ml-1 pl-1.5 text-[13px] text-muted-foreground">
          +{extra}
        </span>
      )}
    </div>
  );
}
