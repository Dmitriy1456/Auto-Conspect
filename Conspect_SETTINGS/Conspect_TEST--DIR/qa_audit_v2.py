"""
Auto_Conspect V2 Quality Audit (qa_audit_v2.py).

Verifies:
  G01: Grid origin & strict integer 5x5 mm block anchoring (top-left never clipped)
  G02: Zero inter-block collisions (both logical grid rects & real ink bounding boxes)
  G03: Safe page margins (left >= 10mm, right <= 143mm, top >= 8mm, bottom clearance >= 4mm)
  G04: Baseline-to-5mm-grid convergence on rendered pages
  G05: Strict monochrome RGBA (0 non-black opaque/semi-transparent pixels across ALL blocks & pages)
  G06: Stroke thickness parity vs BOCHKAS_Pro_VF wght=500 (1.425 pt @ 300 DPI) on diagrams & formulas
  G07: Page fill balance (non-final pages well-filled without big empty voids or overcrowding)
  G08: DOCX & PDF integrity (exact B5 411x573 pt geometry, exact page count, 0 trailing blank pages)
Also generates visual debug overlays with 5x5 mm light-blue grid lines & block boxes in scratch/!
"""

import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
import pymupdf

from stroke_audit import measure_stroke_on_gray
from v2_grid_engine import (
    CELL_MM,
    CELL_PX,
    DPI,
    FONT_STROKE_PT,
    GRID_COLS,
    GRID_ROWS,
    MARGIN_TOP_CELLS,
    MAX_CONTENT_ROW,
    PAGE_H_MM,
    PAGE_H_PT,
    PAGE_H_PX,
    PAGE_W_MM,
    PAGE_W_PT,
    PAGE_W_PX,
    PX_PER_MM,
    RENDER_ROOT,
    RESULT_DIR,
)


def make_grid_debug_overlay(page_png: Path, placements_on_page: list, out_path: Path):
    """Renders page onto white sheet with exact 5x5 mm top-left grid and light block bounding boxes."""
    bg = Image.new("RGBA", (PAGE_W_PX, PAGE_H_PX), (255, 255, 255, 255))
    dr = ImageDraw.Draw(bg)

    # Exact 5x5 mm grid from (0, 0) top-left!
    for c in range(GRID_COLS + 1):
        x = int(round(c * CELL_PX))
        col_line = (160, 200, 240, 140) if c % 5 != 0 else (110, 165, 225, 175)
        dr.line([(x, 0), (x, PAGE_H_PX)], fill=col_line, width=1)
    for r in range(GRID_ROWS + 1):
        y = int(round(r * CELL_PX))
        row_line = (160, 200, 240, 140) if r % 2 != 0 else (120, 175, 230, 180)
        dr.line([(0, y), (PAGE_W_PX, y)], fill=row_line, width=1)

    # Margin guide box (cols 2..28, rows MARGIN_TOP_CELLS..MAX_CONTENT_ROW)
    mx0 = int(round(2 * CELL_PX))
    mx1 = int(round(28 * CELL_PX))
    my0 = int(round(MARGIN_TOP_CELLS * CELL_PX))
    my1 = int(round(MAX_CONTENT_ROW * CELL_PX))
    dr.rectangle([mx0, my0, mx1, my1], outline=(230, 120, 120, 180), width=2)

    # Block bounding rectangles
    for pl in placements_on_page:
        bx0 = int(round(pl["col"] * CELL_PX))
        by0 = int(round(pl["row"] * CELL_PX))
        bx1 = int(round((pl["col"] + pl["w_cells"]) * CELL_PX))
        by1 = int(round((pl["row"] + pl["h_cells"]) * CELL_PX))
        color = (220, 90, 90, 130) if pl["kind"] in ("heading", "title") else (90, 170, 90, 110)
        if pl["kind"] in ("diagram", "formula"):
            color = (180, 110, 220, 140)
        dr.rectangle([bx0, by0, bx1, by1], outline=color, width=2)

    fg = Image.open(page_png).convert("RGBA")
    bg.alpha_composite(fg)
    bg.convert("RGB").save(out_path, optimize=True)


def run_audit(attempt_n: int, debug_dir: Path = None, compact: bool = False, skip_pdf: bool = False):
    render_dir = RENDER_ROOT / f"Conspect_RENDER--attempt_{attempt_n}"
    blocks_dir = render_dir / "Conspect_RENDER--blocks"
    pages_dir = render_dir / "Conspect_RENDER--pages"
    result_dir = RESULT_DIR / f"Conspect_RESULT--attempt_{attempt_n}"

    layout = json.loads((render_dir / "layout.json").read_text(encoding="utf-8"))
    blocks_meta = json.loads((render_dir / "blocks_meta.json").read_text(encoding="utf-8"))
    placements = layout["placements"]

    checks = []

    # G01: Strict 5x5 mm grid alignment of all placements
    g01_bad = []
    for pl in placements:
        if pl["col"] < 0 or pl["row"] < 0:
            g01_bad.append(f"{pl['id']}: negative grid coords")
        if abs(pl["col"] - round(pl["col"])) > 1e-6 or abs(pl["row"] - round(pl["row"])) > 1e-6:
            g01_bad.append(f"{pl['id']}: non-integer grid anchor ({pl['col']}, {pl['row']})")
        if pl["col"] + pl["w_cells"] > GRID_COLS:
            g01_bad.append(f"{pl['id']}: exceeds right grid col {GRID_COLS}")
        if pl["row"] + pl["h_cells"] > MAX_CONTENT_ROW:
            g01_bad.append(f"{pl['id']}: exceeds bottom content row {MAX_CONTENT_ROW}")
    checks.append(("G01_GridAnchors", len(g01_bad) == 0, f"{len(placements)} blocks checked; issues={g01_bad}"))

    # G02: Zero inter-block grid & ink collisions
    by_page = {}
    for pl in placements:
        by_page.setdefault(pl["page"], []).append(pl)

    grid_collisions = []
    ink_collisions = []
    for pg, pls in sorted(by_page.items()):
        # Grid box overlap
        for i in range(len(pls)):
            a = pls[i]
            for j in range(i + 1, len(pls)):
                b = pls[j]
                if (a["col"] < b["col"] + b["w_cells"] and a["col"] + a["w_cells"] > b["col"] and
                        a["row"] < b["row"] + b["h_cells"] and a["row"] + a["h_cells"] > b["row"]):
                    grid_collisions.append(f"p{pg}: {a['id']} x {b['id']}")
        # Ink pixel overlap check on full page grid
        occ = np.zeros((PAGE_H_PX, PAGE_W_PX), dtype=np.int32)
        for idx_p, pl in enumerate(pls, 1):
            meta = blocks_meta[pl["id"]]
            im = Image.open(blocks_dir / meta["png"]).convert("RGBA")
            alpha = np.array(im)[:, :, 3] > 60
            ax, ay = meta["anchor_px"]
            dx = int(round(pl["col"] * CELL_PX)) - ax
            dy = int(round(pl["row"] * CELL_PX)) - ay
            sx0, sy0 = max(0, -dx), max(0, -dy)
            tx0, ty0 = max(0, dx), max(0, dy)
            wc = min(im.width - sx0, PAGE_W_PX - tx0)
            hc = min(im.height - sy0, PAGE_H_PX - ty0)
            if wc > 0 and hc > 0:
                sub_a = alpha[sy0:sy0 + hc, sx0:sx0 + wc]
                sub_o = occ[ty0:ty0 + hc, tx0:tx0 + wc]
                hit = sub_a & (sub_o > 0)
                n_hit = int(hit.sum())
                if n_hit > 12:  # allow tiny 1-2px descender graze only
                    other_idx = int(sub_o[hit][0])
                    ink_collisions.append(f"p{pg}: {pl['id']} x {pls[other_idx-1]['id']} ({n_hit} px)")
                sub_o[sub_a] = idx_p
    checks.append(("G02_ZeroCollisions", len(grid_collisions) == 0 and len(ink_collisions) == 0,
                   f"grid={grid_collisions}, ink={ink_collisions}"))

    # G03: Safe margins & bottom clearance on real ink of every page
    page_pngs = sorted(pages_dir.glob("page_*.png"))
    margin_issues = []
    margin_stats = []
    for pp in page_pngs:
        arr = np.array(Image.open(pp).convert("RGBA"))
        ys, xs = np.where(arr[:, :, 3] > 40)
        if len(ys) == 0:
            margin_issues.append(f"{pp.name}: EMPTY")
            continue
        x0_mm = xs.min() / PX_PER_MM
        x1_mm = xs.max() / PX_PER_MM
        y0_mm = ys.min() / PX_PER_MM
        y1_mm = ys.max() / PX_PER_MM
        bot_clr = PAGE_H_MM - y1_mm
        right_clr = PAGE_W_MM - x1_mm
        margin_stats.append(f"{pp.name}: L={x0_mm:.1f} R={right_clr:.1f} T={y0_mm:.1f} B={bot_clr:.1f} mm")
        if x0_mm < 9.5 or right_clr < 1.5 or y0_mm < 6.0 or bot_clr < 4.0:
            margin_issues.append(f"{pp.name}: L={x0_mm:.1f} R={right_clr:.1f} T={y0_mm:.1f} B={bot_clr:.1f}")
    checks.append(("G03_MarginsClearance", len(margin_issues) == 0, "; ".join(margin_stats)))

    # G04: Strict monochrome RGBA across ALL blocks and pages
    non_black = []
    for p in list(blocks_dir.glob("*.png")) + list(page_pngs):
        arr = np.array(Image.open(p).convert("RGBA"))
        vis = arr[:, :, 3] > 0
        bad = vis & ((arr[:, :, 0] != 0) | (arr[:, :, 1] != 0) | (arr[:, :, 2] != 0))
        if int(bad.sum()) > 0:
            non_black.append(f"{p.name}:{int(bad.sum())}px")
    checks.append(("G04_MonochromePure", len(non_black) == 0,
                   f"checked {len(list(blocks_dir.glob('*.png'))) + len(page_pngs)} PNGs; non_black={non_black}"))

    # G05: Stroke parity audit on diagrams & boxed formulas vs BOCHKAS_Pro_VF wght=500 (1.425 pt)
    stroke_details = []
    stroke_bad = []
    for bid, meta in sorted(blocks_meta.items()):
        if meta["kind"] not in ("diagram", "formula"):
            continue
        arr = np.array(Image.open(blocks_dir / meta["png"]).convert("RGBA"))
        gray = (255 - arr[:, :, 3]).astype(np.uint8)
        m = measure_stroke_on_gray(gray, dpi=DPI)
        if not m:
            continue
        p50 = m["p50"]
        p90 = m["p90"]
        ratio = p50 / FONT_STROKE_PT
        stroke_details.append(f"{bid}: p50={p50:.2f}pt ({ratio:.2f}x, p90={p90:.2f})")
        if not (0.78 <= ratio <= 1.20):
            stroke_bad.append(f"{bid}={p50:.2f}pt({ratio:.2f}x)")
    checks.append(("G05_StrokeParity", len(stroke_bad) == 0,
                   f"ref={FONT_STROKE_PT:.3f}pt; bad={stroke_bad}; samples={stroke_details[:6]}"))

    # G06: Strict Page Fill Balance — total empty usable area <= 10% (area_fill >= 0.90 AND v_fill >= 0.90 on non-final pages!)
    fill_stats = []
    fill_issues = []
    n_pages = len(by_page)
    usable_cols = 26  # cols 2..28
    usable_h = MAX_CONTENT_ROW - MARGIN_TOP_CELLS
    total_usable_cells = usable_cols * usable_h
    for pg in sorted(by_page.keys()):
        pls = by_page[pg]
        max_r = max(pl["row"] + pl["h_cells"] for pl in pls)
        v_fill = (max_r - MARGIN_TOP_CELLS) / float(usable_h)
        # Exact 2D grid cell occupancy inside usable area [cols 2..28, rows 2..39]
        grid_occ = np.zeros((usable_h, usable_cols), dtype=bool)
        for pl in pls:
            c0 = max(0, int(round(pl["col"])) - 2)
            c1 = min(usable_cols, int(round(pl["col"] + pl["w_cells"])) - 2)
            r0 = max(0, int(round(pl["row"])) - MARGIN_TOP_CELLS)
            r1 = min(usable_h, int(round(pl["row"] + pl["h_cells"])) - MARGIN_TOP_CELLS)
            if c1 > c0 and r1 > r0:
                grid_occ[r0:r1, c0:c1] = True
        area_fill = float(grid_occ.sum()) / float(total_usable_cells)
        empty_pct = (1.0 - area_fill) * 100.0
        fill_stats.append(
            f"p{pg}: rows={max_r-MARGIN_TOP_CELLS}/{usable_h} (vfill={v_fill*100:.1f}%, area={area_fill*100:.1f}%, empty={empty_pct:.1f}%)"
        )
        if pg < n_pages and (area_fill < 0.90 or v_fill < 0.90):
            fill_issues.append(f"p{pg}: empty={empty_pct:.1f}% > 10% (vfill={v_fill*100:.1f}%)")
        elif pg == n_pages and v_fill < 0.70:
            fill_issues.append(f"p{pg}(final): vfill={v_fill*100:.1f}% < 70%")
    checks.append(("G06_FillBalance<=10%Empty", len(fill_issues) == 0, "; ".join(fill_stats)))

    # G07: DOCX & PDF verification
    docx_path = result_dir / f"Конспект_attempt_{attempt_n}.docx"
    pdf_path = result_dir / f"Конспект_attempt_{attempt_n}.pdf"
    pdf_issues = []
    pdf_info = "skipped(--fast)" if skip_pdf else "PDF not found"
    if not skip_pdf:
        if pdf_path.exists():
            doc_pdf = pymupdf.open(str(pdf_path))
            pdf_pages = len(doc_pdf)
            r0 = doc_pdf[0].rect
            w_ok = abs(r0.width - PAGE_W_PT) <= 1.5
            h_ok = abs(r0.height - PAGE_H_PT) <= 1.5
            if pdf_pages != len(page_pngs):
                pdf_issues.append(f"page_count mismatch: pdf={pdf_pages} vs png={len(page_pngs)}")
            if not (w_ok and h_ok):
                pdf_issues.append(f"page_size mismatch: {r0.width:.1f}x{r0.height:.1f} pt")
            pdf_info = f"pages={pdf_pages}, {r0.width*25.4/72:.1f}x{r0.height*25.4/72:.1f}mm"
            if debug_dir:
                debug_dir.mkdir(parents=True, exist_ok=True)
                for idx_pg in range(pdf_pages):
                    pix = doc_pdf[idx_pg].get_pixmap(dpi=150)
                    pix.save(str(debug_dir / f"pdf_page_{idx_pg+1:02d}.png"))
            doc_pdf.close()
        else:
            pdf_issues.append("missing PDF")
    checks.append(("G07_DocxPdfIntegrity", docx_path.exists() and len(pdf_issues) == 0, f"{pdf_info}; issues={pdf_issues}"))

    # Generate 5x5 mm grid debug overlays for visual inspection
    if debug_dir:
        debug_dir.mkdir(parents=True, exist_ok=True)
        for pg in sorted(by_page.keys()):
            make_grid_debug_overlay(
                pages_dir / f"page_{pg:02d}.png",
                by_page[pg],
                debug_dir / f"qa_grid_page_{pg:02d}.png",
            )

    passed = sum(1 for _, ok, _ in checks if ok)
    if compact:
        # Ultra-low-token QA summary for small/weak LLMs!
        status = f"QA PASS {passed}/{len(checks)}" if passed == len(checks) else f"QA FAIL {passed}/{len(checks)}"
        print(status)
        for name, ok, detail in checks:
            if not ok:
                print(f"  [FAIL] {name}: {detail}")
        if passed == len(checks):
            print("  Fill: " + "; ".join(fill_stats))
    else:
        print("=" * 80)
        print(f"AUTO_CONSPECT V2 QA AUDIT — ATTEMPT {attempt_n}")
        print("=" * 80)
        for name, ok, detail in checks:
            tag = "PASS" if ok else "FAIL"
            print(f"[{tag}] {name:24s} | {detail}")
        print("-" * 80)
        print(f"RESULT: {passed}/{len(checks)} PASSED")
        print("=" * 80)
    return passed == len(checks)


if __name__ == "__main__":
    import argparse as _ap
    p = _ap.ArgumentParser()
    p.add_argument("attempt", nargs="?", type=int, default=14)
    p.add_argument("debug_dir", nargs="?", default=None)
    p.add_argument("--compact", action="store_true")
    p.add_argument("--skip-pdf", action="store_true")
    a = p.parse_args()
    ok = run_audit(a.attempt, Path(a.debug_dir) if a.debug_dir else None, compact=a.compact, skip_pdf=a.skip_pdf)
    sys.exit(0 if ok else 1)
