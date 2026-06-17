import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  useMlConfig,
  useTestMlConfig,
  useUpdateMlConfig,
} from "../hooks/queries/mlConfig";

export function MlProcessingPanel() {
  const { data } = useMlConfig();
  const update = useUpdateMlConfig({
    onSuccess: () => toast.success("ML settings saved"),
    onError: (e) => toast.error(`Save failed: ${(e as Error).message}`),
  });
  const test = useTestMlConfig();

  const [hydrated, setHydrated] = useState(false);
  const [mode, setMode] = useState<"local" | "remote">("local");
  const [uri, setUri] = useState("");
  const [token, setToken] = useState("");

  // Hydrate from the loaded config once (on first data arrival only).
  useEffect(() => {
    if (data && !hydrated) {
      setMode(data.mode);
      setUri(data.remote_uri);
      setHydrated(true);
    }
  }, [data, hydrated]);

  const save = () =>
    update.mutate({
      mode,
      remote_uri: uri,
      // empty token field = leave the stored token unchanged
      remote_token: token === "" ? null : token,
      timeout_seconds: data?.timeout_seconds ?? 60,
      batch_size: data?.batch_size ?? 16,
    });

  const hw = test.data?.ok
    ? (test.data.hardware as { active_label?: string } | null)?.active_label
    : null;

  return (
    <section className="bg-card border border-border rounded-[10px] p-5 space-y-4">
      <div>
        <p className="text-eyebrow mb-0.5">Processing</p>
        <h2 className="font-display text-lg font-bold tracking-tight">
          ML Processing
        </h2>
      </div>

      <div className="flex gap-2" data-hydrated={hydrated ? "true" : undefined}>
        <Button
          type="button"
          variant={mode === "local" ? "default" : "outline"}
          size="sm"
          onClick={() => setMode("local")}
        >
          Local
        </Button>
        <Button
          type="button"
          variant={mode === "remote" ? "default" : "outline"}
          size="sm"
          onClick={() => setMode("remote")}
        >
          Remote
        </Button>
      </div>

      {mode === "remote" && (
        <div className="space-y-2">
          <Input
            placeholder="http://gpu-box:8001"
            value={uri}
            onChange={(e) => setUri(e.target.value)}
          />
          <Input
            type="password"
            placeholder={
              data?.token_set
                ? "•••••• (set — leave blank to keep)"
                : "shared token"
            }
            value={token}
            onChange={(e) => setToken(e.target.value)}
          />
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={test.isPending}
              onClick={() =>
                test.mutate({
                  remote_uri: uri,
                  remote_token: token === "" ? null : token,
                })
              }
            >
              {test.isPending ? "Testing…" : "Test connection"}
            </Button>
            {hw && <span className="text-meta">Connected · {hw}</span>}
            {test.data && !test.data.ok && (
              <span className="text-meta text-destructive">
                {test.data.error}
              </span>
            )}
          </div>
        </div>
      )}

      <Button
        type="button"
        size="sm"
        disabled={update.isPending}
        onClick={save}
      >
        {update.isPending ? "Saving…" : "Save"}
      </Button>
    </section>
  );
}
