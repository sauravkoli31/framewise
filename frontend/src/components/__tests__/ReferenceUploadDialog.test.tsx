/**
 * ReferenceUploadDialog — RTL tests (Task 26)
 *
 * Strategy: vi.mock the people hooks so we control async state without real
 * network. Mocked hooks read module-level variables; to drive re-renders we
 * use RTL's `rerender` after mutating those variables.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ReferenceUploadDialog } from "../ReferenceUploadDialog";

// ── Hook mocks ──────────────────────────────────────────────────────────────

const mockUploadMutate = vi.fn();
const mockCreateMutate = vi.fn();
const mockAttachMutate = vi.fn();
const mockUndoMutate = vi.fn();
const mockInvalidateQueries = vi.fn();
const mockNavigate = vi.fn();

// Capture the undo opts so tests can invoke onSuccess directly.
let capturedUndoOpts: {
  onSuccess: () => void;
  onError: (e: unknown) => void;
} | null = null;

// Module-level state; mocked hooks read these on every call so they always
// return the latest values. Change them and trigger a rerender to simulate
// poll results arriving.
let mockReferenceData: Record<string, unknown> | null = null;
let mockMatchesData: { items: unknown[] } | null = null;

vi.mock("@tanstack/react-query", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@tanstack/react-query")>();
  return {
    ...actual,
    useQueryClient: () => ({ invalidateQueries: mockInvalidateQueries }),
  };
});

vi.mock("react-router-dom", () => ({
  useNavigate: () => mockNavigate,
}));

vi.mock("../../hooks/queries/review", () => ({
  useUndoAction: (
    _cid: number,
    opts: { onSuccess: () => void; onError: (e: unknown) => void },
  ) => {
    capturedUndoOpts = opts;
    return { mutate: mockUndoMutate, isPending: false };
  },
}));

vi.mock("../../hooks/queries/people", () => ({
  peopleKeys: {
    list: ["people"] as const,
    detail: (id: number) => ["people", id] as const,
  },
  useUploadReference: () => ({
    mutate: mockUploadMutate,
    isPending: false,
  }),
  useReference: (_id: number) => ({
    data: mockReferenceData,
    isLoading: mockReferenceData === null,
  }),
  useReferenceMatches: (_id: number, _opts: unknown) => ({
    data: mockMatchesData,
    isLoading: mockMatchesData === null,
  }),
  useCreatePersonFromReference: (opts: {
    onSuccess: (r: unknown, vars: unknown) => void;
    onError: (e: unknown) => void;
  }) => ({
    mutate: (vars: unknown) => {
      mockCreateMutate(vars);
      opts.onSuccess({ id: 99, name: "Alice", undo_token: "tok-abc" }, vars);
    },
    isPending: false,
  }),
  useAttachReference: (opts: {
    onSuccess: (r: unknown, vars: unknown) => void;
    onError: (e: unknown) => void;
  }) => ({
    mutate: (vars: unknown) => {
      mockAttachMutate(vars);
      opts.onSuccess({ undo_token: "tok-xyz" }, vars);
    },
    isPending: false,
  }),
}));

// Silence sonner in jsdom; expose .success/.error so callers don't throw
vi.mock("sonner", () => ({
  toast: Object.assign(vi.fn(), {
    success: vi.fn(),
    error: vi.fn(),
    dismiss: vi.fn(),
  }),
  Toaster: () => null,
}));

// ── Fixtures ─────────────────────────────────────────────────────────────────

function makeFile(
  name = "photo.jpg",
  type = "image/jpeg",
  sizeBytes = 100_000,
): File {
  const f = new File(["x".repeat(sizeBytes)], name, { type });
  Object.defineProperty(f, "size", { value: sizeBytes });
  return f;
}

function buildMatches() {
  return {
    items: [
      {
        cluster_id: 10,
        version: 1,
        score: 0.95,
        tier: "strong",
        size: 20,
        hero_sha: "sha-s1",
        sample_crops: ["sha-s1"],
        video_count: 3,
      },
      {
        cluster_id: 11,
        version: 2,
        score: 0.91,
        tier: "strong",
        size: 8,
        hero_sha: "sha-s2",
        sample_crops: ["sha-s2"],
        video_count: 1,
      },
      {
        cluster_id: 20,
        version: 1,
        score: 0.78,
        tier: "likely",
        size: 5,
        hero_sha: "sha-l1",
        sample_crops: ["sha-l1"],
        video_count: 1,
      },
      {
        cluster_id: 30,
        version: 1,
        score: 0.6,
        tier: "possible",
        size: 3,
        hero_sha: "sha-p1",
        sample_crops: ["sha-p1"],
        video_count: 1,
      },
    ],
  };
}

const READY_REF = {
  status: "ready",
  crop_sha: "crop-sha-abc",
  faces_detected: 1,
  quality_flags: 0,
  failure_reason: null,
};

const FAILED_REF = {
  status: "failed",
  crop_sha: null,
  faces_detected: 0,
  quality_flags: null,
  failure_reason: "no_face",
};

// ── Render helpers ────────────────────────────────────────────────────────────

interface DialogProps {
  open?: boolean;
  personId?: number;
  personName?: string;
}

function renderDialog(props: DialogProps = {}) {
  const onOpenChange = vi.fn();
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });

  function makeUi(open = props.open ?? true) {
    return (
      <QueryClientProvider client={qc}>
        <ReferenceUploadDialog
          open={open}
          onOpenChange={onOpenChange}
          personId={props.personId}
          personName={props.personName}
        />
      </QueryClientProvider>
    );
  }

  const result = render(makeUi());
  // rerender helper that keeps the same QC instance alive
  const rerender = (open?: boolean) => result.rerender(makeUi(open));
  return { ...result, onOpenChange, rerender };
}

/** Fire a file-input change event through the hidden <input type="file">. */
function pickFile(file: File) {
  const input = document.querySelector(
    'input[type="file"]',
  ) as HTMLInputElement;
  fireEvent.change(input, { target: { files: [file] } });
}

/**
 * Drive the component from idle all the way to the "candidates" phase.
 *
 * The two-step async path is:
 *   pickFile → upload onSuccess (phase=embedding, refId=42) → render#1
 *   → useEffect reads refStatus="ready" → setPhase("candidates") → render#2
 *   → candidates UI visible
 *
 * We trigger render#1 via `act(pickFile)`, then poke a rerender to give
 * the phase-transition effect a chance to fire, then waitFor the section heading.
 */
async function driveToReady(result: { rerender: (open?: boolean) => void }) {
  // Wire upload to succeed synchronously
  mockUploadMutate.mockImplementation(
    (_form: FormData, opts: { onSuccess: (r: unknown) => void }) => {
      opts?.onSuccess({ reference_id: 42, status: "pending" });
    },
  );

  // Pre-load so the very next render sees "ready" reference and matches
  mockReferenceData = READY_REF;
  mockMatchesData = buildMatches();

  // Pick file → upload fires → component sets step=embedding, refId=42
  await act(async () => {
    pickFile(makeFile());
  });

  // Re-render with the same QC so the mocked useReference(42) returns READY_REF
  // and the component derives phase="candidates" synchronously.
  await act(async () => {
    result.rerender();
  });

  // Wait for the "Strong" section heading (h3, not the button text)
  await waitFor(() =>
    expect(
      screen.getByRole("heading", { name: /^strong$/i }),
    ).toBeInTheDocument(),
  );
}

// ── Setup / teardown ─────────────────────────────────────────────────────────

// RTL auto-cleanup only fires when it detects a testing framework globally.
// Register it explicitly to guarantee containers don't bleed across tests.
afterEach(cleanup);

beforeEach(() => {
  mockReferenceData = null;
  mockMatchesData = null;
  capturedUndoOpts = null;
  mockUploadMutate.mockReset();
  mockCreateMutate.mockReset();
  mockAttachMutate.mockReset();
  mockInvalidateQueries.mockReset();
  mockNavigate.mockReset();
});

// ── 1. Upload → embedding skeleton → ready shows tier sections ────────────

test("upload shows embedding skeleton while embedding, then tier sections when ready", async () => {
  // Phase 1: upload fires but ref data is not yet available → embedding skeleton.
  // We simulate this by having the upload mock call onSuccess without
  // pre-loading mockReferenceData (null = still pending/loading).
  mockUploadMutate.mockImplementation(
    (_form: FormData, opts: { onSuccess: (r: unknown) => void }) => {
      // mockReferenceData is null here → next render stays in "embedding"
      opts?.onSuccess({ reference_id: 42, status: "pending" });
    },
  );

  const result = renderDialog();

  // Idle: browse button visible
  expect(screen.getByRole("button", { name: /browse/i })).toBeInTheDocument();

  // Pick file → transitions to uploading → embedding (ref data still null)
  await act(async () => {
    pickFile(makeFile());
  });

  // Skeleton visible while waiting for ref data
  expect(screen.getByTestId("embedding-skeleton")).toBeInTheDocument();

  // Phase 2: simulate poll returning "ready". Set data then rerender so the
  // component's synchronous phase derivation picks it up in one cycle.
  mockReferenceData = READY_REF;
  mockMatchesData = buildMatches();
  await act(async () => {
    result.rerender();
  });

  // Tier section headings now visible
  await waitFor(() =>
    expect(
      screen.getByRole("heading", { name: /^strong$/i }),
    ).toBeInTheDocument(),
  );
  expect(
    screen.getByRole("heading", { name: /^likely$/i }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("heading", { name: /^possible$/i }),
  ).toBeInTheDocument();
});

// ── 2. No tile pre-selected ───────────────────────────────────────────────

test("no candidate tile is pre-selected", async () => {
  const result = renderDialog();
  await driveToReady(result);

  // All candidate buttons should be unselected
  const candidateBtns = screen.getAllByRole("button", {
    name: /select candidate|deselect candidate/i,
  });
  expect(candidateBtns.length).toBeGreaterThan(0);
  for (const btn of candidateBtns) {
    expect(btn).toHaveAttribute("aria-pressed", "false");
  }
});

// ── 3. "Select all strong" selects only strong-tier clusters ─────────────

test("Select all strong selects only strong-tier tiles", async () => {
  const result = renderDialog();
  await driveToReady(result);

  fireEvent.click(screen.getByRole("button", { name: /select all strong/i }));

  const candidateBtns = screen.getAllByRole("button", {
    name: /select candidate|deselect candidate/i,
  });
  const pressed = candidateBtns.filter(
    (b) => b.getAttribute("aria-pressed") === "true",
  );
  const unpressed = candidateBtns.filter(
    (b) => b.getAttribute("aria-pressed") === "false",
  );

  expect(pressed).toHaveLength(2); // cluster 10 + 11 (both strong)
  expect(unpressed).toHaveLength(2); // cluster 20 (likely) + 30 (possible)
});

// ── 4. Confirm (create) calls useCreatePersonFromReference ────────────────

test("confirm in create mode calls useCreatePersonFromReference with selected cluster ids and versions", async () => {
  const result = renderDialog(); // no personId → CREATE mode
  await driveToReady(result);

  // Select first candidate (cluster_id: 10, version: 1)
  const candidateBtns = screen.getAllByRole("button", {
    name: /select candidate|deselect candidate/i,
  });
  fireEvent.click(candidateBtns[0]);

  // Fill in person name
  const nameInput = screen.getByRole("textbox", { name: /person name/i });
  fireEvent.change(nameInput, { target: { value: "Alice" } });

  // Submit
  fireEvent.click(screen.getByRole("button", { name: /create person/i }));

  await waitFor(() => expect(mockCreateMutate).toHaveBeenCalledTimes(1));

  const arg = mockCreateMutate.mock.calls[0][0] as {
    name: string;
    reference_ids: number[];
    cluster_ids: number[];
    versions: number[];
    set_cover: boolean;
  };
  expect(arg.name).toBe("Alice");
  expect(arg.reference_ids).toContain(42);
  expect(arg.cluster_ids).toContain(10);
  expect(arg.versions).toContain(1);
});

// ── 5. No-face state shows the message ───────────────────────────────────

test("shows no-face message when reference status is failed", async () => {
  // Pre-load the failed reference BEFORE upload fires onSuccess, so the
  // component's synchronous phase derivation sees "failed" on the very first
  // re-render after the upload completes.
  mockReferenceData = FAILED_REF;

  mockUploadMutate.mockImplementation(
    (_form: FormData, opts: { onSuccess: (r: unknown) => void }) => {
      opts?.onSuccess({ reference_id: 42, status: "pending" });
    },
  );

  renderDialog();

  await act(async () => {
    pickFile(makeFile());
  });

  const emptyState = await screen.findByTestId("empty-state");
  expect(within(emptyState).getByText(/no face found/i)).toBeInTheDocument();
});

// ── 6. Client rejects too-large / wrong-type files ───────────────────────

test("rejects a file over 15 MB before upload", async () => {
  renderDialog();

  pickFile(makeFile("big.jpg", "image/jpeg", 16 * 1024 * 1024));

  await waitFor(() =>
    expect(screen.getByText(/15 ?mb|too large/i)).toBeInTheDocument(),
  );
  expect(mockUploadMutate).not.toHaveBeenCalled();
});

test("rejects a file with wrong MIME type before upload", async () => {
  renderDialog();

  pickFile(makeFile("photo.gif", "image/gif", 100_000));

  await waitFor(() =>
    expect(screen.getByText(/jpeg|png|image type/i)).toBeInTheDocument(),
  );
  expect(mockUploadMutate).not.toHaveBeenCalled();
});

// ── 7. aria-live region is present ──────────────────────────────────────

test("an aria-live=polite region is present in the dialog", () => {
  renderDialog();
  expect(document.querySelector("[aria-live='polite']")).toBeInTheDocument();
});

// ── 8. Undo action is called when undo is invoked ────────────────────────

test("undo token flows to useUndoAction — undo is callable on confirm success", async () => {
  const { toast: mockToast } = await import("sonner");
  const result = renderDialog(); // CREATE mode
  await driveToReady(result);

  // Fill name and confirm
  fireEvent.change(screen.getByRole("textbox", { name: /person name/i }), {
    target: { value: "Alice" },
  });
  fireEvent.click(screen.getByRole("button", { name: /create person/i }));

  await waitFor(() => expect(mockCreateMutate).toHaveBeenCalledTimes(1));

  // toast.success should have been called with an action containing an onClick
  expect(mockToast.success).toHaveBeenCalledWith(
    expect.any(String),
    expect.objectContaining({
      action: expect.objectContaining({ onClick: expect.any(Function) }),
    }),
  );

  // Invoke the undo onClick — it should call undoMut.mutate with the token
  const [[, opts]] = (mockToast.success as ReturnType<typeof vi.fn>).mock.calls;
  opts.action.onClick();
  expect(mockUndoMutate).toHaveBeenCalledWith("tok-abc");
});

// ── 9. Multi-face note ───────────────────────────────────────────────────

test("shows multi-face note when faces_detected > 1", async () => {
  mockUploadMutate.mockImplementation(
    (_form: FormData, opts: { onSuccess: (r: unknown) => void }) => {
      opts?.onSuccess({ reference_id: 42, status: "pending" });
    },
  );
  mockReferenceData = {
    ...READY_REF,
    faces_detected: 3,
  };
  mockMatchesData = { items: [] };

  const result = renderDialog();
  await act(async () => {
    pickFile(makeFile());
  });
  await act(async () => {
    result.rerender();
  });

  await waitFor(() =>
    expect(
      screen.getByText(/3 faces found, using the clearest/i),
    ).toBeInTheDocument(),
  );
});

// ── 10. Confirm in enrich mode calls useAttachReference ─────────────────

test("confirm in enrich mode calls useAttachReference", async () => {
  const result = renderDialog({ personId: 5, personName: "Bob" }); // ENRICH mode
  await driveToReady(result);

  // Click the "Attach" button (no clusters selected)
  fireEvent.click(screen.getByRole("button", { name: /^attach$/i }));

  await waitFor(() => expect(mockAttachMutate).toHaveBeenCalledTimes(1));

  expect(mockAttachMutate).toHaveBeenCalledWith({
    person_id: 5,
    ref_id: 42,
    cluster_ids: [],
    versions: [],
    set_cover: true,
  });
});

// ── 11. Low-quality warning ──────────────────────────────────────────────

test("shows low-quality warning when quality_flags is non-zero", async () => {
  mockUploadMutate.mockImplementation(
    (_form: FormData, opts: { onSuccess: (r: unknown) => void }) => {
      opts?.onSuccess({ reference_id: 42, status: "pending" });
    },
  );
  mockReferenceData = {
    ...READY_REF,
    quality_flags: 2,
  };
  mockMatchesData = { items: [] };

  const result = renderDialog();
  await act(async () => {
    pickFile(makeFile());
  });
  await act(async () => {
    result.rerender();
  });

  await waitFor(() =>
    expect(screen.getByText(/low.quality detection/i)).toBeInTheDocument(),
  );
});

// ── 12. Preview img shown during embedding phase ─────────────────────────

test("shows upload preview img during the embedding skeleton phase", async () => {
  // Wire upload to succeed but leave ref data null → stays in "embedding"
  mockUploadMutate.mockImplementation(
    (_form: FormData, opts: { onSuccess: (r: unknown) => void }) => {
      opts?.onSuccess({ reference_id: 42, status: "pending" });
    },
  );

  // Stub URL.createObjectURL so it returns a predictable value in jsdom
  const originalCreate = URL.createObjectURL;
  URL.createObjectURL = vi.fn(() => "blob:preview-url");

  renderDialog();

  await act(async () => {
    pickFile(makeFile());
  });

  // Skeleton must be visible (still embedding)
  expect(screen.getByTestId("embedding-skeleton")).toBeInTheDocument();

  // Preview img must be rendered inside the skeleton section
  const previewImg = screen.getByAltText(/preview of your upload/i);
  expect(previewImg).toBeInTheDocument();
  expect(previewImg).toHaveAttribute("src", "blob:preview-url");

  URL.createObjectURL = originalCreate;
});

// ── 13. Undo invalidates peopleKeys.list ─────────────────────────────────

test("undo onSuccess invalidates peopleKeys.list", async () => {
  const result = renderDialog(); // CREATE mode — no personId
  await driveToReady(result);

  // Confirm to trigger createMut onSuccess and wire up undoMut
  fireEvent.change(screen.getByRole("textbox", { name: /person name/i }), {
    target: { value: "Alice" },
  });
  fireEvent.click(screen.getByRole("button", { name: /create person/i }));
  await waitFor(() => expect(mockCreateMutate).toHaveBeenCalledTimes(1));

  // capturedUndoOpts is set when useUndoAction is called during render
  expect(capturedUndoOpts).not.toBeNull();

  mockInvalidateQueries.mockReset();
  capturedUndoOpts?.onSuccess();

  // peopleKeys.list === ["people"] must have been invalidated
  expect(mockInvalidateQueries).toHaveBeenCalledWith(
    expect.objectContaining({ queryKey: ["people"] }),
  );
});

// ── 14. Upload sends the file under the "file" FormData field ──────────────

test("upload posts the file under the 'file' FormData field", async () => {
  mockUploadMutate.mockImplementation(
    (_form: FormData, opts: { onSuccess: (r: unknown) => void }) => {
      opts?.onSuccess({ reference_id: 42, status: "pending" });
    },
  );

  renderDialog();

  await act(async () => {
    pickFile(makeFile("photo.jpg", "image/jpeg", 100_000));
  });

  expect(mockUploadMutate).toHaveBeenCalledTimes(1);
  const form = mockUploadMutate.mock.calls[0][0] as FormData;
  // The API reads multipart field "file"; sending "image" 400s every upload.
  expect(form.get("file")).toBeInstanceOf(File);
  expect(form.get("image")).toBeNull();
});

// ── 15. Detected-face preview uses the crops/ artifact path ────────────────

test("detected-face preview img src uses the crops/ path for crop_sha", async () => {
  const result = renderDialog();
  await driveToReady(result);

  const cropImg = screen.getByAltText(/detected face crop/i);
  // The aligned crop is stored under the CROP kind, not reference/.
  expect(cropImg).toHaveAttribute(
    "src",
    `/api/artifacts/crops/${READY_REF.crop_sha}`,
  );
});

// ── 16. Create navigates to the new person's detail page ───────────────────

test("create navigates to /people/:id on success", async () => {
  const result = renderDialog(); // CREATE mode
  await driveToReady(result);

  fireEvent.change(screen.getByRole("textbox", { name: /person name/i }), {
    target: { value: "Alice" },
  });
  fireEvent.click(screen.getByRole("button", { name: /create person/i }));

  await waitFor(() => expect(mockCreateMutate).toHaveBeenCalledTimes(1));
  // The create response returns id=99 (see useCreatePersonFromReference mock).
  expect(mockNavigate).toHaveBeenCalledWith("/people/99");
});
