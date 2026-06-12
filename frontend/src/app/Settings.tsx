import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { addSource, deleteSource, fetchSources, qkSources, rebuildSource, rescanSource } from "../lib/api/client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

export function Settings() {
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: qkSources, queryFn: fetchSources });
  const [subPath, setSubPath] = useState("");
  const [label, setLabel] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const add = useMutation({
    mutationFn: () => addSource(subPath, label),
    onSuccess: () => { setSubPath(""); setLabel(""); setErr(null);
      void qc.invalidateQueries({ queryKey: qkSources }); },
    onError: (e: Error) => setErr(e.message),
  });
  const rescan = useMutation({   // incremental: pick up new/deleted files
    mutationFn: (id: number) => rescanSource(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qkSources }),
    onError: (e: Error) => setErr(e.message),
  });
  const rebuild = useMutation({  // destructive: purge + scan from scratch
    mutationFn: (id: number) => rebuildSource(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qkSources }),
    onError: (e: Error) => setErr(e.message),
  });
  const del = useMutation({
    mutationFn: (id: number) => deleteSource(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qkSources }),
    onError: (e: Error) => setErr(e.message),
  });

  const sources = data?.items ?? [];
  return (
    <div className="max-w-2xl space-y-6">
      <section>
        <h1 className="text-xl font-bold mb-3">Sources</h1>
        <ul className="space-y-2">
          {sources.map((s) => (
            <li key={s.id} className="flex items-center justify-between rounded-lg border bg-card px-4 py-3">
              <div>
                <p className="font-medium">{s.label}</p>
                <p className="text-xs opacity-60">{s.root_path} · {s.status}</p>
              </div>
              <div className="flex gap-2">
                <Button type="button" variant="outline" size="sm"
                  onClick={() => rescan.mutate(s.id)}
                  title="Pick up newly added or removed files (keeps existing data)">
                  Rescan
                </Button>
                <Button type="button" variant="outline" size="sm"
                  onClick={() => { if (window.confirm(`Rebuild "${s.label}" from scratch? This purges all of its indexed data and re-processes every file.`)) rebuild.mutate(s.id); }}
                  title="Purge all indexed data and re-process from scratch">
                  Rebuild
                </Button>
                <Button type="button" variant="destructive" size="sm"
                  onClick={() => { if (window.confirm(`Delete "${s.label}"? This removes all indexed data (your video files are NOT touched).`)) del.mutate(s.id); }}>
                  Delete
                </Button>
              </div>
            </li>
          ))}
          {sources.length === 0 && <li className="opacity-60 text-sm">No sources yet.</li>}
        </ul>
      </section>

      <section>
        <h2 className="font-semibold mb-2">Add a source</h2>
        <form onSubmit={(e) => { e.preventDefault(); add.mutate(); }} className="space-y-2">
          <label htmlFor="source-path" className="block text-sm">Folder (under the configured media roots)
            <Input id="source-path" value={subPath} onChange={(e) => setSubPath(e.target.value)}
              className="mt-1" placeholder="home/2024" />
          </label>
          <label htmlFor="source-label" className="block text-sm">Label
            <Input id="source-label" value={label} onChange={(e) => setLabel(e.target.value)}
              className="mt-1" placeholder="Home videos" />
          </label>
          {err && <p className="text-sm text-red-400">{err}</p>}
          <Button type="submit" disabled={add.isPending || !subPath || !label}>Add source</Button>
        </form>
      </section>
    </div>
  );
}
