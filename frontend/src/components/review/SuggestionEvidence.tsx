import { Badge } from "@/components/ui/badge";
import type { Suggestion } from "../../lib/api/models";

const FACE_LABEL: Record<Suggestion["confidence"], string> = {
  strong: "Very likely",
  likely: "Likely",
  possible: "Maybe",
};

export function SuggestionEvidence({
  suggestion,
  compact = false,
}: {
  suggestion: Suggestion;
  compact?: boolean;
}) {
  return (
    <span className="flex flex-wrap items-center gap-1">
      <Badge
        variant="outline"
        className={compact ? "px-1.5 text-[11px]" : undefined}
      >
        Face match · {FACE_LABEL[suggestion.confidence]}
      </Badge>
      {suggestion.match_reasons?.includes("path_name") && (
        <Badge
          variant="secondary"
          className={compact ? "px-1.5 text-[11px]" : undefined}
        >
          Path name match
        </Badge>
      )}
    </span>
  );
}
