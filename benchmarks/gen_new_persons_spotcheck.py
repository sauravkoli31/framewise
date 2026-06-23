"""Post-consolidation spot-check: render the LARGEST new provisional (auto)
persons as rows of sample face crops, so a human can eyeball whether the lenient
intra-video stage merged two different people into one. Read-only.

A healthy result: every row is visibly one person (possibly many looks). A red
flag: a row clearly contains two different faces -> a false merge to investigate.

Run (from backend/, env loaded):
    python ../benchmarks/gen_new_persons_spotcheck.py
Writes: results/new-persons-spotcheck.html
"""
from __future__ import annotations

import base64
import html
import io
import os
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT / "backend"))

from PIL import Image
from sqlalchemy import create_engine, text

from framewise.config import get_settings

CROPS = Path(os.environ.get("FRAMEWISE_DATA_DIR",
                            "/Users/sauravkoli/.framewise/data")) / "crops"
THUMB, N_PERSONS, PER_PERSON = 96, 24, 14


def thumb(sha: str) -> str | None:
    fp = CROPS / f"{sha}.jpg"
    if not fp.exists():
        return None
    try:
        im = Image.open(fp).convert("RGB")
        im.thumbnail((THUMB, THUMB))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=70)
        return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()
    except Exception:
        return None


def main():
    eng = create_engine(get_settings().database_url)
    rows_html = []
    with eng.connect() as c:
        top = c.execute(text("""
            SELECT p.id, p.name, count(f.id) n
            FROM people p JOIN faces f ON f.person_id=p.id
            WHERE p.name ~ '^Person [0-9]+$'
            GROUP BY p.id, p.name ORDER BY n DESC LIMIT :lim
        """), {"lim": N_PERSONS}).fetchall()
        for pid, name, n in top:
            # sample crops spread across the person's videos (distinct crops)
            shas = c.execute(text("""
                SELECT DISTINCT ON (f.crop_sha) f.crop_sha, f.video_id
                FROM faces f WHERE f.person_id=:pid AND f.crop_sha IS NOT NULL
                ORDER BY f.crop_sha, f.video_id
            """), {"pid": pid}).fetchall()
            nv = c.execute(text("SELECT count(DISTINCT video_id) FROM faces WHERE person_id=:pid"),
                           {"pid": pid}).scalar()
            cells = []
            for sha, _vid in shas:
                u = thumb(sha)
                if u:
                    cells.append(f'<img src="{u}">')
                if len(cells) >= PER_PERSON:
                    break
            rows_html.append(
                f'<div class=row><div class=meta><b>{html.escape(name)}</b>'
                f'<span>{n:,} faces · {nv} videos</span></div>'
                f'<div class=imgs>{"".join(cells)}</div></div>')

    doc = f"""<!doctype html><meta charset=utf-8><title>New persons spot-check</title>
<style>
body{{font:14px -apple-system,Segoe UI,sans-serif;max-width:1100px;margin:0 auto;padding:24px;color:#0f172a}}
h1{{font-size:22px}} .lede{{color:#64748b}}
.row{{display:flex;gap:14px;align-items:center;padding:10px 0;border-bottom:1px solid #e2e8f0}}
.meta{{width:150px;flex:none;display:flex;flex-direction:column}}
.meta span{{color:#64748b;font-size:12px;margin-top:2px}}
.imgs{{display:flex;flex-wrap:wrap;gap:4px}}
.imgs img{{width:{THUMB//2}px;height:{THUMB//2}px;object-fit:cover;border-radius:5px;border:1px solid #e2e8f0}}
</style>
<h1>Largest new provisional persons — false-merge spot-check</h1>
<p class=lede>Each row is one new auto-person after the two-stage consolidation.
Every row should look like ONE person (across different looks/videos). A row mixing
two clearly different faces would be a false merge worth investigating.</p>
{"".join(rows_html)}
"""
    out = _REPO_ROOT / "results" / "new-persons-spotcheck.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(doc, encoding="utf-8")
    print(f"Wrote {out} ({out.stat().st_size/1024:.0f} KB) — {len(rows_html)} persons")


if __name__ == "__main__":
    main()
