import { useLibraryStats } from "../hooks/queries/library";

function Stat({ n, label, accent = false }: { n?: number; label: string; accent?: boolean }) {
  return (
    <div>
      <div className={`font-display text-3xl font-bold tracking-tight tabular-nums ${accent ? "text-primary" : ""}`}>
        {n != null ? n.toLocaleString() : "—"}
      </div>
      <div className="text-eyebrow mt-1">{label}</div>
    </div>
  );
}

export function LibraryStats() {
  const { data } = useLibraryStats();
  return (
    <div className="flex gap-9" data-testid="library-stats">
      <Stat n={data?.videos} label="Videos" />
      <Stat n={data?.faces} label="Faces found" accent />
      <Stat n={data?.people} label="People" />
    </div>
  );
}
