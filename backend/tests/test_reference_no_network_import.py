"""Invariant guard: the reference cores sit on the ml-free API import path, so
importing them must NOT pull in any ML/network dependency (httpx, cv2,
onnxruntime, insightface).

Checked in a FRESH interpreter (subprocess) because the in-process sys.modules is
polluted by other tests that legitimately load cv2/etc. Mirrors the pattern in
test_faces_core.py::test_core_module_stays_pure.
"""
import subprocess
import sys

_FORBIDDEN = ("httpx", "cv2", "onnxruntime", "insightface")

_MODULES = (
    "framewise.faces.reference",
    "framewise.faces.reference_match",
    "framewise.faces.reference_candidates",
)


def test_reference_cores_import_no_ml_or_network():
    imports = "; ".join(f"import {m}" for m in _MODULES)
    forbidden = repr(_FORBIDDEN)
    out = subprocess.run(
        [sys.executable, "-c",
         f"import sys; {imports}; "
         f"print(sorted(m for m in sys.modules "
         f"if m.split('.')[0] in set({forbidden})))"],
        capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]", (
        f"reference cores pulled in forbidden deps: {out.stdout.strip()}\n"
        f"stderr: {out.stderr}")
