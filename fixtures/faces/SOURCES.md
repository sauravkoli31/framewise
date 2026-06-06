# Face Fixture Sources

All images are official NASA portraits, which are in the **public domain** in the United
States under the PD-USGov-NASA designation. NASA's copyright policy states: "NASA material
is not protected by copyright unless noted." Works created solely by a U.S. federal agency
cannot be copyrighted (17 U.S.C. § 105).

---

## Identity A — José M. Hernández (NASA Astronaut)

Both images are **genuinely-different official NASA portrait photographs** of the same person
(not derived variants). This gives real same-identity embedding closeness.

### personA_1.jpg
- **Commons file page:** https://commons.wikimedia.org/wiki/File:Jose_Hernandez_astronaut.jpg
- **Original download URL:** https://upload.wikimedia.org/wikipedia/commons/2/22/Jose_Hernandez_astronaut.jpg
- **License:** PD-USGov-NASA (public domain — solely created by NASA)
- **Description:** Official NASA astronaut portrait of José M. Hernández
- **Resized to:** 409×511 px, ~31 KB (original: 2400×2999 px, ~1.2 MB)
- **Processing:** Resized to max 512px with INTER_AREA, JPEG quality 85

### personA_2.jpg
- **Commons file page:** https://commons.wikimedia.org/wiki/File:Jose_Hernandez_v2.jpg
- **Original download URL:** https://upload.wikimedia.org/wikipedia/commons/3/34/Jose_Hernandez_v2.jpg
- **License:** PD-USGov-NASA (public domain — solely created by NASA)
- **Description:** Second official NASA portrait of José M. Hernández (different pose/session)
- **Resized to:** 409×512 px, ~40 KB (original: 2400×3000 px, ~720 KB)
- **Processing:** Resized to max 512px with INTER_AREA, JPEG quality 85
- **Note:** Genuinely different photograph, NOT a derived variant of personA_1.jpg

---

## Identity B — Kalpana Chawla (NASA Astronaut)

Both images are **genuinely-different official NASA portrait photographs** of the same person
(not derived variants). This gives real same-identity embedding closeness.

### personB_1.jpg
- **Commons file page:** https://commons.wikimedia.org/wiki/File:Kalpana_Chawla,_NASA_photo_portrait_in_orange_suit.jpg
- **Original download URL:** https://upload.wikimedia.org/wikipedia/commons/9/9c/Kalpana_Chawla%2C_NASA_photo_portrait_in_orange_suit.jpg
- **License:** PD-USGov-NASA (public domain — solely created by NASA; NASA Photo ID JSC2002-E-25323)
- **Description:** Official NASA photo portrait of Kalpana Chawla in orange pressure suit (2002)
- **Resized to:** 409×512 px, ~42 KB (original: 2400×3000 px, ~4.5 MB)
- **Processing:** Resized to max 512px with INTER_AREA, JPEG quality 85

### personB_2.jpg
- **Commons file page:** https://commons.wikimedia.org/wiki/File:Kalpana_Chawla,_official_portrait.jpg
- **Original download URL:** https://upload.wikimedia.org/wikipedia/commons/7/79/Kalpana_Chawla%2C_official_portrait.jpg
- **License:** PD-USGov-NASA (public domain — solely created by NASA; NASA Photo ID S95-07647)
- **Description:** Official NASA portrait of Kalpana Chawla (March 16, 1995)
- **Resized to:** 409×512 px, ~36 KB (original: 2400×3000 px, ~5.5 MB)
- **Processing:** Resized to max 512px with INTER_AREA, JPEG quality 85
- **Note:** Genuinely different photograph (different year/session), NOT a derived variant of personB_1.jpg

---

## Verification

All 4 images were verified with InsightFace buffalo_l (RetinaFace detector):

| File | Faces detected | Identity |
|------|---------------|---------|
| personA_1.jpg | 1 | A |
| personA_2.jpg | 1 | A |
| personB_1.jpg | 1 | B |
| personB_2.jpg | 1 | B |

ArcFace cosine similarity sanity check:
- A_1 · A_2 (same person): **0.7594** ✓ (> 0.3 threshold)
- A_1 · B_1 (different person): **0.0324**
- same > different: **True** ✓

No images are derived/transformed variants — all 4 are distinct original NASA photographs.
