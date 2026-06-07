import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { addSource, deleteSource, fetchSources, qkSources, rebuildSource, rescanSource } from "../lib/api/client";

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
            <li key={s.id} className="flex items-center justify-between bg-surface rounded p-3">
              <div>
                <p className="font-medium">{s.label}</p>
                <p className="text-xs opacity-60">{s.root_path} · {s.status}</p>
              </div>
              <div className="flex gap-2">
                <button type="button" onClick={() => rescan.mutate(s.id)}
                  title="Pick up newly added or removed files (keeps existing data)"
                  className="px-3 py-1 text-sm bg-bg border border-white/15 rounded hover:ring-1 hover:ring-accent">
                  Rescan
                </button>
                <button type="button"
                  onClick={() => { if (window.confirm(`Rebuild "${s.label}" from scratch? This purges all of its indexed data and re-processes every file.`)) rebuild.mutate(s.id); }}
                  title="Purge all indexed data and re-process from scratch"
                  className="px-3 py-1 text-sm bg-bg border border-white/15 rounded hover:ring-1 hover:ring-accent">
                  Rebuild
                </button>
                <button type="button"
                  onClick={() => { if (window.confirm(`Delete "${s.label}"? This removes all indexed data (your video files are NOT touched).`)) del.mutate(s.id); }}
                  className="px-3 py-1 text-sm bg-bg border border-red-500/40 text-red-300 rounded hover:ring-1 hover:ring-red-400">
                  Delete
                </button>
              </div>
            </li>
          ))}
          {sources.length === 0 && <li className="opacity-60 text-sm">No sources yet.</li>}
        </ul>
      </section>

      <section>
        <h2 className="font-semibold mb-2">Add a source</h2>
        <form onSubmit={(e) => { e.preventDefault(); add.mutate(); }} className="space-y-2">
          <label className="block text-sm">Folder (under the configured media roots)
            <input value={subPath} onChange={(e) => setSubPath(e.target.value)}
              className="mt-1 w-full bg-bg border border-white/15 rounded px-2 py-1" placeholder="home/2024" />
          </label>
          <label className="block text-sm">Label
            <input value={label} onChange={(e) => setLabel(e.target.value)}
              className="mt-1 w-full bg-bg border border-white/15 rounded px-2 py-1" placeholder="Home videos" />
          </label>
          {err && <p className="text-sm text-red-400">{err}</p>}
          <button type="submit" disabled={add.isPending || !subPath || !label}
            className="px-4 py-2 bg-accent text-black rounded disabled:opacity-40">Add source</button>
        </form>
      </section>
    </div>
  );
}
