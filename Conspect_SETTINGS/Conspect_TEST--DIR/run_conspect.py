#!/usr/bin/env python3
"""
Auto_Conspect V2 Universal CLI Runner (run_conspect.py).

Single command pipeline for any LLM (including small/fast models):
  1. --next           : prints next attempt number & creates Conspect_RENDER--attempt_N/
  2. --attempt N      : reads manifest.json -> preflight -> renders ONLY changed/new blocks ->
                        packs onto 5x5 mm B5 grid (auto-splitting paragraphs for <=10% empty) ->
                        composes 300 DPI pages -> builds DOCX + Apple Pages PDF -> runs compact QA!
  3. --only id1 id2   : re-renders ONLY specific blocks (reuses cached blocks in ~5s!)
  4. --fast           : skips Apple Pages PDF export during draft layout tweaks
  5. --archive        : moves Conspect_REFERENCES/* -> Conspect_OUTDATED_REFERENCES--attempt_N/ (only on QA PASS)
  6. --debug-grid DIR : saves 5x5 mm grid debug overlays + rendered PDF PNGs into DIR
"""

import argparse
import json
import sys
import time
from pathlib import Path

from stroke_engine import make_seed
from v2_grid_engine import (
    CELL_MM,
    FONT_SIZE_PT,
    GRID_COLS,
    GRID_ROWS,
    LINE_CELLS,
    MARGIN_LEFT_CELLS,
    MARGIN_RIGHT_CELLS,
    MARGIN_TOP_CELLS,
    MAX_CONTENT_ROW,
    RENDER_ROOT,
    ChromeBlockRenderer,
    GridConspectPipeline,
    RunManagerV2,
    normalize_manifest,
)
from v2_graphics import DIAGRAM_BUILDERS, render_diagram_spec, render_table_block
from qa_audit_v2 import run_audit


def iter_leaf_blocks(manifest: list):
    for item in manifest:
        if item["kind"] == "row_pair":
            for b in item["left"]:
                yield b
            for b in item["right"]:
                yield b
        else:
            yield item


def preflight_manifest(manifest: list) -> list:
    """Fast structural validation of manifest.json before launching Chrome."""
    errors = []
    seen_ids = set()
    valid_kinds = {"title", "heading", "paragraph", "formula", "diagram", "table"}
    forbidden_unicode = ("₀", "₁", "₂", "₃", "₄", "₅", "₆", "₇", "₈", "₉", "⁰", "¹", "²", "³", "⁴", "⁵", "⁶", "⁷", "⁸", "⁹")

    for blk in iter_leaf_blocks(manifest):
        bid = blk["id"]
        if bid in seen_ids:
            errors.append(f"Duplicate block id: {bid}")
        seen_ids.add(bid)

        kind = blk["kind"]
        if kind not in valid_kinds:
            errors.append(f"{bid}: invalid kind '{kind}'")
            continue

        if blk["col"] < 0 or blk["col"] + blk["w_cells"] > GRID_COLS:
            errors.append(f"{bid}: col={blk['col']} + w={blk['w_cells']} exceeds grid width {GRID_COLS}")

        text_field = blk.get("text") or blk.get("expr") or ""
        for ch in forbidden_unicode:
            if ch in text_field:
                errors.append(f"{bid}: forbidden Unicode sub/sup '{ch}' — use _{{...}} or ^{{...}}")
        if "{sym:" in text_field:
            errors.append(f"{bid}: legacy {{sym:...}} token not allowed in V2 — use native BOCHKAS_Pro_VF Unicode")
        if text_field.count("{") != text_field.count("}"):
            errors.append(f"{bid}: unbalanced '{{' / '}}' braces in '{text_field[:50]}'")
        if kind == "diagram" and "spec" not in blk and blk.get("builder") not in DIAGRAM_BUILDERS:
            errors.append(f"{bid}: diagram needs 'spec' JSON or registered 'builder'")
    return errors


def render_single_block(renderer: ChromeBlockRenderer, blk: dict, attempt_n: int) -> dict:
    bid = blk["id"]
    seed = make_seed(f"attempt{attempt_n}_v2", bid)
    kind = blk["kind"]
    if kind in ("title", "heading", "paragraph"):
        return renderer.render_text_block_autofit(blk, seed=seed)
    elif kind == "formula":
        return renderer.render_formula_block(
            expr=blk["expr"],
            w_cells=blk["w_cells"],
            seed=seed,
            boxed=blk.get("boxed", False),
            align=blk.get("align", "center"),
            font_size_pt=blk.get("font_size_pt", FONT_SIZE_PT),
            underbrace_target=blk.get("underbrace_target"),
            underbrace_label=blk.get("underbrace_label"),
            min_h_cells=blk.get("min_h_cells", 4),
        )
    elif kind == "diagram":
        if "spec" in blk:
            return render_diagram_spec(renderer, blk["spec"], seed=seed)
        fn = DIAGRAM_BUILDERS[blk["builder"]]
        return fn(renderer, seed=seed)
    elif kind == "table":
        return render_table_block(renderer, blk, seed=seed)
    else:
        raise ValueError(f"Unknown block kind: {kind}")


def _split_words_safe(text: str):
    tokens = []
    cur = []
    depth = 0
    for ch in text:
        if ch == "{":
            depth += 1
            cur.append(ch)
        elif ch == "}":
            depth = max(0, depth - 1)
            cur.append(ch)
        elif ch.isspace() and depth == 0:
            if cur:
                tokens.append("".join(cur))
                cur = []
        else:
            cur.append(ch)
    if cur:
        tokens.append("".join(cur))
    return tokens


def compute_grid_layout_with_split(manifest: list, blocks_meta: dict, pipe: GridConspectPipeline, renderer_fn):
    def item_height(item):
        if item["kind"] == "row_pair":
            lh = sum(blocks_meta[b["id"]]["h_cells"] + b.get("gap_after", 0) for b in item["left"])
            if item["left"]:
                lh -= item["left"][-1].get("gap_after", 0)
            rh = sum(blocks_meta[b["id"]]["h_cells"] + b.get("gap_after", 0) for b in item["right"])
            if item["right"]:
                rh -= item["right"][-1].get("gap_after", 0)
            return max(lh, rh)
        return blocks_meta[item["id"]]["h_cells"]

    items = list(manifest)
    placements = []
    page = 1
    row = MARGIN_TOP_CELLS
    i = 0

    while i < len(items):
        item = items[i]
        h = item_height(item)

        needed_h = h
        j = i
        chain_len = 0
        while items[j].get("keep_with_next") and j + 1 < len(items) and chain_len < 3:
            needed_h += items[j].get("gap_after", 0) + item_height(items[j + 1])
            j += 1
            chain_len += 1

        rem = MAX_CONTENT_ROW - row

        if (
            row > MARGIN_TOP_CELLS
            and row + needed_h > MAX_CONTENT_ROW
            and item["kind"] == "paragraph"
            and not item.get("keep_with_next")
            and h >= 6
            and rem >= 4
            and not item["id"].endswith("_p2")
        ):
            toks = _split_words_safe(item["text"])
            if len(toks) >= 6:
                best_k = None
                lo, hi = 3, len(toks) - 3
                while lo <= hi:
                    mid = (lo + hi) // 2
                    cand_blk = dict(item, id=f"{item['id']}_p1", text=" ".join(toks[:mid]))
                    res_c = renderer_fn(cand_blk)
                    if res_c["h_cells"] <= rem:
                        best_k = (mid, cand_blk, res_c)
                        lo = mid + 1
                    else:
                        hi = mid - 1
                if best_k is not None:
                    mid, blk1, res1 = best_k
                    blk2 = dict(item, id=f"{item['id']}_p2", text=" ".join(toks[mid:]))
                    res2 = renderer_fn(blk2)
                    for sb, sres in ((blk1, res1), (blk2, res2)):
                        smeta = {k: v for k, v in sres.items() if k != "image"}
                        smeta["hash"] = pipe._spec_hash(sb)
                        smeta["kind"] = sb["kind"]
                        smeta["png"] = f"{sb['id']}.png"
                        smeta["px_size"] = [sres["image"].width, sres["image"].height]
                        pipe.save_block(sb["id"], sres["image"], smeta)
                        blocks_meta[sb["id"]] = smeta
                    blk1["gap_after"] = 0
                    items[i:i + 1] = [blk1, blk2]
                    continue

        if row > MARGIN_TOP_CELLS and row + needed_h > MAX_CONTENT_ROW:
            page += 1
            row = MARGIN_TOP_CELLS

        if item["kind"] == "row_pair":
            l_row = row
            for b in item["left"]:
                bh = blocks_meta[b["id"]]["h_cells"]
                placements.append({
                    "id": b["id"], "kind": b["kind"], "page": page,
                    "col": b["col"], "row": l_row, "w_cells": b["w_cells"], "h_cells": bh,
                })
                l_row += bh + b.get("gap_after", 0)
            r_row = row
            for b in item["right"]:
                bh = blocks_meta[b["id"]]["h_cells"]
                placements.append({
                    "id": b["id"], "kind": b["kind"], "page": page,
                    "col": b["col"], "row": r_row, "w_cells": b["w_cells"], "h_cells": bh,
                })
                r_row += bh + b.get("gap_after", 0)
            row += h + item.get("gap_after", 0)
        else:
            placements.append({
                "id": item["id"], "kind": item["kind"], "page": page,
                "col": item["col"], "row": row, "w_cells": item["w_cells"], "h_cells": h,
            })
            row += h + item.get("gap_after", 0)
        i += 1

    return placements


def main():
    parser = argparse.ArgumentParser(description="Auto_Conspect V2 Universal Modular Grid Runner")
    parser.add_argument("--next", action="store_true", help="Print next attempt number and initialize render folder")
    parser.add_argument("--attempt", type=int, help="Attempt number to build (defaults to next)")
    parser.add_argument("--manifest", type=str, help="Optional path to manifest.json (default: render_dir/manifest.json)")
    parser.add_argument("--only", nargs="*", help="Force re-render only specified block IDs")
    parser.add_argument("--force", action="store_true", help="Force re-render all blocks ignoring cache")
    parser.add_argument("--fast", action="store_true", help="Skip Apple Pages PDF export (quick draft pass)")
    parser.add_argument("--archive", action="store_true", help="Archive Conspect_REFERENCES after QA PASS")
    parser.add_argument("--debug-grid", type=str, help="Save 5x5 mm grid debug overlays to directory")
    parser.add_argument("--verbose", action="store_true", help="Print full per-block render log and verbose QA")
    args = parser.parse_args()

    attempt_n = args.attempt if args.attempt is not None else RunManagerV2.get_next_attempt()
    pipe = GridConspectPipeline(attempt_n)

    if args.next:
        print(f"ATTEMPT={attempt_n}")
        print(f"MANIFEST={pipe.manifest_path}")
        print(f"BLOCKS={pipe.blocks_dir}")
        print(f"PAGES={pipe.pages_dir}")
        print(f"RESULT={pipe.result_dir}")
        return

    manifest_src = Path(args.manifest) if args.manifest else pipe.manifest_path
    if not manifest_src.exists():
        print(f"ERROR: manifest not found at {manifest_src}", file=sys.stderr)
        sys.exit(2)

    t0 = time.time()
    raw_manifest = json.loads(manifest_src.read_text(encoding="utf-8"))
    manifest = normalize_manifest(raw_manifest)

    # Preflight validation
    errs = preflight_manifest(manifest)
    if errs:
        print("PREFLIGHT FAILED:")
        for e in errs:
            print(f"  - {e}")
        sys.exit(1)

    blocks_meta = {}
    if pipe.blocks_meta_path.exists() and not args.force:
        blocks_meta = json.loads(pipe.blocks_meta_path.read_text(encoding="utf-8"))

    if args.force:
        for old in pipe.blocks_dir.glob("*.png"):
            old.unlink()

    leaf_blocks = list(iter_leaf_blocks(manifest))
    to_render = []
    for blk in leaf_blocks:
        bid = blk["id"]
        h = pipe._spec_hash(blk)
        cached = blocks_meta.get(bid)
        png_ok = cached and (pipe.blocks_dir / cached["png"]).exists()
        if args.only:
            if bid in args.only or not png_ok:
                to_render.append((blk, h))
        elif args.force or not png_ok or cached.get("hash") != h:
            to_render.append((blk, h))

    # Only launch Chrome if we actually have blocks to render or splits to compute
    renderer_ctx = None
    def get_renderer():
        nonlocal renderer_ctx
        if renderer_ctx is None:
            renderer_ctx = ChromeBlockRenderer()
        return renderer_ctx

    try:
        for blk, h in to_render:
            bid = blk["id"]
            res = render_single_block(get_renderer(), blk, attempt_n)
            meta = {k: v for k, v in res.items() if k != "image"}
            meta["hash"] = h
            meta["kind"] = blk["kind"]
            meta["png"] = f"{bid}.png"
            meta["px_size"] = [res["image"].width, res["image"].height]
            pipe.save_block(bid, res["image"], meta)
            blocks_meta[bid] = meta
            if args.verbose:
                print(f"  rendered {bid:24s} {meta['w_cells']:4.1f}x{meta['h_cells']:<2d} cells")

        # Keep clean normalized manifest only if loaded externally; preserve user manifest otherwise
        if manifest_src.resolve() != pipe.manifest_path.resolve():
            pipe.manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

        placements = compute_grid_layout_with_split(
            manifest, blocks_meta, pipe, lambda b: render_single_block(get_renderer(), b, attempt_n)
        )
    finally:
        if renderer_ctx is not None:
            renderer_ctx.close()

    pipe.blocks_meta_path.write_text(json.dumps(blocks_meta, ensure_ascii=False, indent=2), encoding="utf-8")
    layout_info = {
        "attempt": attempt_n,
        "grid": {
            "cell_mm": CELL_MM, "cols": GRID_COLS, "rows": GRID_ROWS,
            "margin_left_cells": MARGIN_LEFT_CELLS, "margin_right_cells": MARGIN_RIGHT_CELLS,
            "margin_top_cells": MARGIN_TOP_CELLS, "max_content_row": MAX_CONTENT_ROW,
        },
        "placements": placements,
    }
    pipe.layout_path.write_text(json.dumps(layout_info, ensure_ascii=False, indent=2), encoding="utf-8")

    page_paths = pipe.compose_pages(placements, blocks_meta)
    docx_path = pipe.build_docx(page_paths)
    pdf_path = None
    if not args.fast:
        pdf_path = pipe.export_pdf_via_pages(docx_path)

    dt = time.time() - t0
    print(f"BUILD OK: attempt={attempt_n} blocks={len(leaf_blocks)} (rendered={len(to_render)}, cached={len(leaf_blocks)-len(to_render)}) pages={len(page_paths)} time={dt:.1f}s")
    print(f"DOCX: {docx_path}")
    if pdf_path:
        print(f"PDF : {pdf_path}")

    dbg = Path(args.debug_grid) if args.debug_grid else None
    qa_ok = run_audit(attempt_n, debug_dir=dbg, compact=not args.verbose, skip_pdf=args.fast)

    if args.archive:
        if qa_ok and not args.fast:
            moved = RunManagerV2.archive_references(attempt_n)
            print(f"ARCHIVED: {moved} files -> Conspect_OUTDATED_REFERENCES--attempt_{attempt_n}")
        else:
            print("ARCHIVE SKIPPED: run full build without --fast and pass QA first.")

    sys.exit(0 if qa_ok else 1)


if __name__ == "__main__":
    main()
