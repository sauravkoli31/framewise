import { HttpResponse, http } from "msw";

const card = (id: number, over: Record<string, unknown> = {}) => ({
  id,
  filename: `video-${id}.mp4`,
  thumb_sha: null,
  status: "ready",
  playable: true,
  duration: 42,
  size: id * 1_000_000,
  fs_created: `2026-01-0${(id % 9) + 1}T00:00:00Z`,
  ...over,
});

export const handlers = [
  http.get("/api/activity", () =>
    HttpResponse.json({
      ok: true,
      data: {
        totals: { queued: 1, running: 1, done: 3, failed: 0 },
        running: [
          {
            id: 9,
            type: "detect_faces",
            status: "running",
            attempts: 1,
            error: null,
            video_id: 1,
            filename: "clip.mp4",
            created_at: null,
            started_at: null,
            finished_at: null,
          },
        ],
        recent: [
          {
            id: 8,
            type: "probe",
            status: "done",
            attempts: 1,
            error: null,
            video_id: 1,
            filename: "clip.mp4",
            created_at: null,
            started_at: null,
            finished_at: "x",
          },
        ],
        logs: [
          {
            id: 1,
            job_id: 9,
            video_id: 1,
            kind: "detect_faces",
            level: "info",
            message: "detected 5 face(s)",
            created_at: null,
          },
        ],
        last_log_id: 1,
      },
    }),
  ),

  http.get("/api/jobs/summary", () =>
    HttpResponse.json({
      ok: true,
      data: { totals: { queued: 0, running: 0, done: 0, failed: 0 }, jobs: [] },
    }),
  ),
  http.post("/api/jobs/noop", () =>
    HttpResponse.json({ ok: true, data: { queued: true } }),
  ),

  http.get("/api/discovery/feed", () =>
    HttpResponse.json({
      ok: true,
      data: {
        rows: [
          {
            key: "recently_added",
            title: "Recently added",
            videos: [card(1), card(2)],
          },
          { key: "unwatched", title: "Unwatched", videos: [card(3)] },
        ],
      },
    }),
  ),

  http.get("/api/videos", ({ request }) => {
    const url = new URL(request.url);
    const sp = url.searchParams;
    if (sp.get("ids")) {
      const ids = (sp.get("ids") ?? "").split(",").map(Number);
      return HttpResponse.json({
        ok: true,
        data: { items: ids.map((i) => card(i)), next_cursor: null },
      });
    }

    // Base set; the new query params are honored minimally so feature-agent
    // tests can exercise them. Existing default behavior (no params) is intact.
    let items = [card(1), card(2), card(3)];

    const q = sp.get("q");
    if (q)
      items = items.filter((c) =>
        c.filename.toLowerCase().includes(q.toLowerCase()),
      );

    const filetype = sp.get("filetype");
    if (filetype) {
      const exts = filetype.split(",").map((s) => s.trim().toLowerCase());
      items = items.filter((c) =>
        exts.some((ext) => c.filename.toLowerCase().endsWith(`.${ext}`)),
      );
    }

    const sizeMin = sp.get("size_min");
    if (sizeMin) items = items.filter((c) => c.size >= Number(sizeMin));
    const sizeMax = sp.get("size_max");
    if (sizeMax) items = items.filter((c) => c.size <= Number(sizeMax));

    // clusters filter: presence narrows to a single representative card so
    // multi-select group flows have something deterministic to assert on.
    if (sp.get("clusters")) {
      const first = Number((sp.get("clusters") ?? "").split(",")[0]);
      const matched = items.filter((c) => c.id === first);
      items = matched.length ? matched : [card(first)];
    }

    const sort = sp.get("sort");
    if (sort === "oldest") items = [...items].sort((a, b) => a.id - b.id);
    else if (sort === "largest")
      items = [...items].sort((a, b) => b.size - a.size);
    else if (sort === "longest")
      items = [...items].sort((a, b) => (b.duration ?? 0) - (a.duration ?? 0));
    else if (sort === "newest") items = [...items].sort((a, b) => b.id - a.id);

    return HttpResponse.json({
      ok: true,
      data: {
        items,
        next_cursor: null,
        total: items.length,
        page: 1,
        pages: 1,
      },
    });
  }),

  http.get("/api/people", () =>
    HttpResponse.json({
      ok: true,
      data: {
        items: [
          {
            id: 1,
            name: "Mom",
            cover_face_id: 10,
            face_count: 12,
            video_count: 4,
            cover_crop_sha: "aa",
          },
          {
            id: 2,
            name: "Dad",
            cover_face_id: 11,
            face_count: 8,
            video_count: 3,
            cover_crop_sha: null,
          },
        ],
      },
    }),
  ),

  http.get("/api/identity/attention", () =>
    HttpResponse.json({
      ok: true,
      data: {
        summary: {
          review_total: 2,
          confident_total: 1,
          people_missing_references: 1,
        },
        likely_people: [
          {
            person_id: 1,
            name: "Mom",
            cover_crop_sha: "aa",
            group_count: 1,
            top_confidence: "strong",
          },
        ],
        missing_references: [
          {
            person_id: 2,
            name: "Dad",
            cover_crop_sha: null,
            video_count: 3,
          },
        ],
      },
    }),
  ),

  http.get("/api/clusters/review", () =>
    HttpResponse.json({
      ok: true,
      data: {
        items: [
          {
            cluster_id: 1,
            version: 1,
            size: 5,
            faces: 5,
            status: "unreviewed",
            sample_crops: ["aa", "bb"],
            hero_sha:
              "abababababababababababababababababababababababababababababababab",
            videos: 3,
          },
          {
            cluster_id: 2,
            version: 1,
            size: 2,
            faces: 2,
            status: "unreviewed",
            sample_crops: ["cc"],
            hero_sha: null,
            videos: 1,
          },
        ],
        next_cursor: null,
        total: 2,
      },
    }),
  ),
  http.get("/api/clusters/:cid/hero", () =>
    HttpResponse.json({
      ok: true,
      data: {
        face_id: 1,
        hero_sha:
          "abababababababababababababababababababababababababababababababab",
      },
    }),
  ),
  http.get("/api/clusters/:cid/faces", () =>
    HttpResponse.json({
      ok: true,
      data: {
        faces: [
          { id: 1, crop_sha: "aa", det_score: 0.9 },
          { id: 2, crop_sha: "bb", det_score: 0.8 },
        ],
        next_cursor: null,
      },
    }),
  ),
  http.get("/api/clusters/:cid/videos", () =>
    HttpResponse.json({
      ok: true,
      data: {
        videos: [
          {
            id: 1,
            filename: "beach.mp4",
            thumb_sha: "aa",
            status: "ready",
            playable: true,
            duration: 120,
            size: 1_000_000,
          },
          {
            id: 2,
            filename: "park.mp4",
            thumb_sha: null,
            status: "ready",
            playable: true,
            duration: 60,
            size: 500_000,
          },
        ],
      },
    }),
  ),
  http.post("/api/people/:id/rename", async ({ request, params }) => {
    const body = (await request.json()) as { name: string };
    return HttpResponse.json({
      ok: true,
      data: { id: Number(params.id), name: body.name },
    });
  }),

  http.get("/api/videos/:id", ({ params }) => {
    const id = Number(params.id);
    return HttpResponse.json({
      ok: true,
      data: {
        id,
        filename: `video-${id}.mp4`,
        duration: 42,
        width: 1920,
        height: 1080,
        fps: 30,
        container: "mp4",
        video_codec: "h264",
        audio_codec: "aac",
        size: 1000,
        thumb_sha: null,
        playable: true,
        status: "ready",
        people: [
          { id: 1, name: "Mom", cover_face_id: 10, cover_crop_sha: "aa" },
        ],
        same_folder: [2],
        similar: [3],
        watch_position_s: null,
      },
    });
  }),

  http.post("/api/videos/:id/watch", () =>
    HttpResponse.json({ ok: true, data: { saved: true } }),
  ),

  http.get("/api/videos/:id/people", () =>
    HttpResponse.json({
      ok: true,
      data: {
        items: [
          {
            kind: "person",
            person_id: 1,
            cluster_id: null,
            name: "Mom",
            cover_crop_sha: "aa",
            face_count: 3,
            version: null,
          },
          {
            kind: "group",
            person_id: null,
            cluster_id: 9,
            name: null,
            cover_crop_sha: "bb",
            face_count: 2,
            version: 1,
          },
        ],
      },
    }),
  ),
  http.get("/api/videos/:id/group-faces", () =>
    HttpResponse.json({
      ok: true,
      data: {
        faces: [
          { id: 1, crop_sha: "aa", det_score: 0.9 },
          { id: 2, crop_sha: "bb", det_score: 0.8 },
        ],
      },
    }),
  ),
  http.post("/api/videos/:id/untag", () =>
    HttpResponse.json({ ok: true, data: { undo_token: "ut1", untagged: 2 } }),
  ),

  http.get("/api/sources", () =>
    HttpResponse.json({
      ok: true,
      data: {
        items: [
          {
            id: 1,
            label: "Home videos",
            root_path: "/media/home",
            type: "local",
            status: "ready",
          },
        ],
      },
    }),
  ),
  http.post("/api/sources", async ({ request }) => {
    const b = (await request.json()) as { sub_path: string; label: string };
    return HttpResponse.json({
      ok: true,
      data: {
        id: 2,
        label: b.label,
        root_path: `/media/${b.sub_path}`,
        type: "local",
        status: "pending",
      },
    });
  }),
  http.post("/api/sources/:id/rescan", () =>
    HttpResponse.json({ ok: true, data: { queued: true } }),
  ),
  http.post("/api/sources/:id/rebuild", () =>
    HttpResponse.json({
      ok: true,
      data: { job_id: 1, status: "rebuild_purging" },
    }),
  ),
  http.get("/api/sources/:id/rebuild", () =>
    HttpResponse.json({
      ok: true,
      data: {
        status: "idle",
        op_job_id: null,
        videos_total: 0,
        videos_ready: 0,
        paused_reason: null,
      },
    }),
  ),
  http.delete("/api/sources/:id", () =>
    HttpResponse.json({ ok: true, data: { deleted: true } }),
  ),

  http.post("/api/clusters/:cid/name", () =>
    HttpResponse.json({
      ok: true,
      data: { undo_token: "tok-name", person_id: 1, cluster_version: 2 },
    }),
  ),
  http.post("/api/clusters/:cid/not-a-person", () =>
    HttpResponse.json({ ok: true, data: { undo_token: "tok-nap" } }),
  ),
  http.post("/api/clusters/:cid/eject", () =>
    HttpResponse.json({
      ok: true,
      data: { undo_token: "tok-eject", ejected: 1 },
    }),
  ),
  http.post("/api/actions/undo", () =>
    HttpResponse.json({ ok: true, data: { undone: "name" } }),
  ),

  http.get("/api/system/hardware", () =>
    HttpResponse.json({
      ok: true,
      data: {
        accelerator: {
          active: "CoreMLExecutionProvider",
          active_label: "Apple GPU / Neural Engine (CoreML)",
          using_gpu: true,
          selected_providers: [
            "CoreMLExecutionProvider",
            "CPUExecutionProvider",
          ],
          available: [
            {
              provider: "CoreMLExecutionProvider",
              label: "Apple GPU / Neural Engine (CoreML)",
              accelerator: true,
            },
            {
              provider: "CPUExecutionProvider",
              label: "CPU",
              accelerator: false,
            },
          ],
        },
        metrics: {
          system: {
            cpu_percent: 67.8,
            cpu_count: 12,
            ram_used_bytes: 15475752960,
            ram_total_bytes: 34359738368,
            ram_percent: 63.4,
            load_avg: [9.72, 7.66, 6.74],
          },
          gpu: {
            vendor: "apple",
            utilization_percent: 17,
            memory_in_use_bytes: 894582784,
          },
          temperature_available: false,
        },
      },
    }),
  ),

  http.get("/api/system/storage", () =>
    HttpResponse.json({
      ok: true,
      data: {
        status: "ready",
        refreshed_at: "2026-09-01T12:00:00+00:00",
        snapshot: {
          storage: {
            total_bytes: 5_368_709_120,
            data_directory_bytes: 1_073_741_824,
            database_bytes: 4_294_967_296,
            categories: {
              thumbnails: 104_857_600,
              face_crops: 209_715_200,
              preview_frames: 314_572_800,
              detection_frames: 157_286_400,
              preview_cache: 125_829_120,
              hero_crops: 52_428_800,
              reference_images: 41_943_040,
              pending_uploads: 10_485_760,
              other: 56_623_104,
            },
          },
          library: {
            videos: {
              active: 120,
              ready: 111,
              processing: 7,
              failed: 2,
              deleted: 4,
              source_bytes: 536_870_912_000,
            },
            named_people: 38,
            faces: 12_400,
            unreviewed_groups: 17,
            sources: 3,
            reference_images: 22,
          },
          jobs: { queued: 5, running: 2, failed: 1 },
        },
      },
    }),
  ),

  http.get("/api/clustering/quality", () =>
    HttpResponse.json({
      ok: true,
      data: {
        persons_total: 29,
        single_video_persons: 25,
        cross_video_pairs: 10,
        genuine_cross_video: { n: 10, p5: 0.37, p50: 0.47, p95: 0.58 },
        impostor: { n: 29, p5: 0.14, p50: 0.39, p95: 0.48 },
        operating_points: {
          far_1pct: 0.475,
          far_0_1pct: 0.475,
          eer: 0.44,
          genuine_recall_at_far_1pct: 0.5,
          distributions_overlap: true,
          suggested_merge_cos: 0.475,
        },
        noise_faces: 54,
        size2_clusters: 3,
        caveat:
          "genuine is survivorship-biased (measured on already-merged pairs)",
        verdict: {
          level: "poor",
          headline: "Grouping is unreliable on this footage",
          detail:
            "Same-person and different-person faces look about equally similar.",
        },
      },
    }),
  ),

  http.get("/api/library/stats", () =>
    HttpResponse.json({ ok: true, data: { videos: 12, faces: 47, people: 3 } }),
  ),

  http.get("/api/library/continue", () =>
    HttpResponse.json({ ok: true, data: { item: null } }),
  ),

  http.get("/api/ml-config", () =>
    HttpResponse.json({
      ok: true,
      data: {
        mode: "local",
        remote_uri: "",
        token_set: false,
        timeout_seconds: 60,
        batch_size: 16,
      },
    }),
  ),
  http.put("/api/ml-config", async ({ request }) => {
    const b = (await request.json()) as { mode: string; remote_uri: string };
    return HttpResponse.json({
      ok: true,
      data: {
        mode: b.mode,
        remote_uri: b.remote_uri,
        token_set: true,
        timeout_seconds: 60,
        batch_size: 16,
      },
    });
  }),
  http.post("/api/ml-config/test", () =>
    HttpResponse.json({
      ok: true,
      data: {
        ok: true,
        hardware: { active: "CUDAExecutionProvider" },
        error: null,
      },
    }),
  ),

  http.get("/api/progress", () =>
    HttpResponse.json({
      ok: true,
      data: {
        updated_at: "2026-06-12T12:00:00Z",
        rates: {
          detect_per_frame_s: 0.4,
          sample_per_frame_s: 0.3,
          probe_s: 1,
          thumbnail_s: 1,
          recluster_s: 2,
          calibrated: true,
        },
        totals: {
          sources: 1,
          videos: 2,
          done: 0,
          in_progress: 1,
          pending: 0,
          invalid: 1,
          detected: 0,
          detect_total: 1,
          clustering_active: false,
          percent_done: 30,
          eta_seconds: 90,
        },
        sources: [
          {
            id: 1,
            label: "Movies",
            counts: {
              discovered: 2,
              valid: 1,
              invalid: 1,
              pending: 0,
              detected: 0,
              done: 0,
            },
            percent_done: 30,
            eta_seconds: 90,
            invalid_files: [{ filename: "bad.mkv", reason: "no video stream" }],
            videos: [
              {
                id: 1,
                filename: "mid.mp4",
                valid: true,
                current_step: "DETECT_FACES",
                eta_seconds: 90,
                thumbnail_sha: "thumbsha1",
                steps: [
                  { name: "PROBE", state: "done", duration_s: 1 },
                  { name: "DETECT_FACES", state: "running", duration_s: null },
                ],
              },
            ],
          },
        ],
      },
    }),
  ),
];
