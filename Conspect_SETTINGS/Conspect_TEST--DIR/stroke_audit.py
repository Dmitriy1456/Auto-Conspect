import glob
import json
import math
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
import pymupdf

DPI_AUDIT = 300.0
PX_PER_PT_AUDIT = DPI_AUDIT / 72.0

MAIN_KINDS = {"line", "axis", "curve", "ray", "vector", "arrow_barb", "circle", "arc",
              "box_edge", "uline", "strike", "bracket", "bar", "radical", "table_outer", "glyph"}
AUX_KINDS = {"dash", "hatch", "tick", "grid", "leader", "table_inner", "aux"}
BOLD_KINDS = {"bold", "accent"}


def _zhang_suen_thin(binary: np.ndarray) -> np.ndarray:
    img = binary.astype(np.uint8).copy()
    changing = True
    while changing:
        changing = False
        for step in (0, 1):
            p2 = img[:-2, 1:-1]
            p3 = img[:-2, 2:]
            p4 = img[1:-1, 2:]
            p5 = img[2:, 2:]
            p6 = img[2:, 1:-1]
            p7 = img[2:, :-2]
            p8 = img[1:-1, :-2]
            p9 = img[:-2, :-2]
            c = img[1:-1, 1:-1]
            nb = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
            A = (
                ((p2 == 0) & (p3 == 1)).astype(np.uint8)
                + ((p3 == 0) & (p4 == 1)).astype(np.uint8)
                + ((p4 == 0) & (p5 == 1)).astype(np.uint8)
                + ((p5 == 0) & (p6 == 1)).astype(np.uint8)
                + ((p6 == 0) & (p7 == 1)).astype(np.uint8)
                + ((p7 == 0) & (p8 == 1)).astype(np.uint8)
                + ((p8 == 0) & (p9 == 1)).astype(np.uint8)
                + ((p9 == 0) & (p2 == 1)).astype(np.uint8)
            )
            if step == 0:
                cond = (c == 1) & (nb >= 2) & (nb <= 6) & (A == 1) & ((p2 * p4 * p6) == 0) & ((p4 * p6 * p8) == 0)
            else:
                cond = (c == 1) & (nb >= 2) & (nb <= 6) & (A == 1) & ((p2 * p4 * p8) == 0) & ((p2 * p6 * p8) == 0)
            if cond.any():
                img[1:-1, 1:-1][cond] = 0
                changing = True
    return img.astype(bool)


def _edt_at_points(fg_mask: np.ndarray, ys: np.ndarray, xs: np.ndarray, max_r: int = 16) -> np.ndarray:
    """Computes exact 2D Euclidean distance to nearest background pixel at (ys, xs) in O(|skel|)."""
    bg = ~np.pad(fg_mask, max_r, mode="constant", constant_values=False)
    yy, xx = np.mgrid[-max_r:max_r + 1, -max_r:max_r + 1]
    r2_grid = (yy * yy + xx * xx).astype(np.float64)
    out = np.empty(len(ys), dtype=np.float64)
    for i, (y, x) in enumerate(zip(ys, xs)):
        patch = bg[y:y + 2 * max_r + 1, x:x + 2 * max_r + 1]
        if patch.any():
            out[i] = math.sqrt(float(r2_grid[patch].min()))
        else:
            out[i] = float(max_r)
    return out


def measure_stroke_on_gray(gray_crop: np.ndarray, dpi: float = DPI_AUDIT, roi_mask: np.ndarray = None):
    """
    Measures stroke thickness (in pt) at 300 DPI using Zhang-Suen skeleton + exact 2D EDT
    and calibrated normal ink integration. Returns None if insufficient skeleton pixels.
    """
    if gray_crop.size == 0 or gray_crop.shape[0] < 3 or gray_crop.shape[1] < 3:
        return None
    px_per_pt = dpi / 72.0
    mask = gray_crop < 128
    if roi_mask is not None:
        mask = mask & roi_mask.astype(bool)
    if mask.sum() < 10:
        return None

    sub = np.pad(mask, 3, mode="constant", constant_values=False)
    gpad = np.pad(gray_crop.astype(np.float64), 3, mode="constant", constant_values=255.0)
    skel = _zhang_suen_thin(sub)
    s_u8 = skel.astype(np.uint8)
    sp = np.pad(s_u8, 1, mode="constant", constant_values=0)
    nb = (sp[:-2, :-2] + sp[:-2, 1:-1] + sp[:-2, 2:] +
          sp[1:-1, :-2] + sp[1:-1, 2:] +
          sp[2:, :-2] + sp[2:, 1:-1] + sp[2:, 2:])
    ej = skel & ((nb == 1) | (nb >= 3))
    for _ in range(3):
        ep = np.pad(ej, 1, mode="constant", constant_values=False)
        ej = (ep[:-2, :-2] | ep[:-2, 1:-1] | ep[:-2, 2:] |
              ep[1:-1, :-2] | ep[1:-1, 1:-1] | ep[1:-1, 2:] |
              ep[2:, :-2] | ep[2:, 1:-1] | ep[2:, 2:])
    clean = skel & (nb == 2) & (~ej)
    if clean.sum() < 4:
        clean = skel & (nb == 2)
    if clean.sum() < 2:
        clean = skel
    if not clean.any():
        return None

    ys, xs = np.where(clean)
    d_px = _edt_at_points(sub, ys, xs, max_r=16)
    edt_2d_pt = (2.0 * d_px) / px_per_pt

    ink = (255.0 - gpad) / 255.0
    h, w = sub.shape
    ts = np.arange(-10.0, 10.01, 0.25)
    mid = len(ts) // 2
    norm_px = []
    for idx_pt, (y, x) in enumerate(zip(ys, xs)):
        win_y, win_x = np.where(skel[max(0, y - 2):min(h, y + 3), max(0, x - 2):min(w, x + 3)])
        if len(win_y) < 2:
            continue
        dy = win_y - (y - max(0, y - 2))
        dx = win_x - (x - max(0, x - 2))
        cov = np.cov(np.vstack([dx, dy]))
        _, eigvecs = np.linalg.eigh(cov)
        tx, ty = eigvecs[:, -1]
        nx, ny = -ty, tx
        fx = np.clip(x + nx * ts, 0, w - 1.001)
        fy = np.clip(y + ny * ts, 0, h - 1.001)
        x0 = np.floor(fx).astype(int)
        y0 = np.floor(fy).astype(int)
        wx = fx - x0
        wy = fy - y0
        prof = (ink[y0, x0] * (1 - wx) * (1 - wy) + ink[y0, x0 + 1] * wx * (1 - wy) +
                ink[y0 + 1, x0] * (1 - wx) * wy + ink[y0 + 1, x0 + 1] * wx * wy)
        l_idx = mid
        while l_idx > 0 and prof[l_idx - 1] > 0.05:
            l_idx -= 1
        r_idx = mid
        while r_idx < len(ts) - 1 and prof[r_idx + 1] > 0.05:
            r_idx += 1
        w_val = float(np.sum(prof[l_idx:r_idx + 1]) * 0.25)
        if w_val <= 1.8 * (2.0 * d_px[idx_pt]) + 1.5:
            norm_px.append(w_val)

    norm_pt = np.array(norm_px) / px_per_pt if norm_px else edt_2d_pt
    return {
        "n_skel": int(clean.sum()),
        "edt_p50": float(np.median(edt_2d_pt)),
        "edt_p90": float(np.percentile(edt_2d_pt, 90)),
        "p10": float(np.percentile(norm_pt, 10)),
        "p50": float(np.median(norm_pt)),
        "p90": float(np.percentile(norm_pt, 90)),
        "max": float(np.max(norm_pt)),
    }


def measure_pdf_text_stroke_ref(doc: pymupdf.Document, dpi: float = DPI_AUDIT, max_pages: int = 3):
    """Measures median and p90 stroke width (pt) of 34pt BOCHKAS letters across up to 3 pages at 300 DPI."""
    px_per_pt = dpi / 72.0
    samples = []
    for pi in range(min(max_pages, len(doc))):
        page = doc[pi]
        pix = page.get_pixmap(dpi=int(dpi))
        arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, 0]
        cands = []
        for b in page.get_text("rawdict")["blocks"]:
            if b["type"] != 0:
                continue
            for l in b["lines"]:
                for s in l["spans"]:
                    if 32.5 <= s["size"] <= 35.5:
                        for c in s["chars"]:
                            if c["c"].isalpha() and (c["bbox"][2] - c["bbox"][0]) >= 5.0:
                                cands.append((c["c"], c["bbox"]))
        if not cands:
            continue
        step = max(1, len(cands) // 11)
        picked = 0
        for idx in range(0, len(cands), step):
            _, bb = cands[idx]
            x0 = max(0, int(math.floor(bb[0] * px_per_pt)) - 2)
            y0 = max(0, int(math.floor(bb[1] * px_per_pt)) - 2)
            x1 = min(arr.shape[1], int(math.ceil(bb[2] * px_per_pt)) + 2)
            y1 = min(arr.shape[0], int(math.ceil(bb[3] * px_per_pt)) + 2)
            r = measure_stroke_on_gray(arr[y0:y1, x0:x1], dpi=dpi)
            if r and r["n_skel"] >= 10:
                samples.append(r)
                picked += 1
                if picked >= 10:
                    break
    if not samples:
        return {"n_letters": 0, "p50": 1.42, "p90": 1.56, "edt_p50": 1.44}
    return {
        "n_letters": len(samples),
        "p50": float(np.median([s["p50"] for s in samples])),
        "p90": float(np.percentile([s["p90"] for s in samples], 90)),
        "edt_p50": float(np.median([s["edt_p50"] for s in samples])),
    }


def _match_img_meta_map(img_dir: Path):
    by_size = {}
    if not img_dir or not img_dir.exists():
        return by_size
    for fp in sorted(glob.glob(str(img_dir / "*.png"))):
        p = Path(fp)
        with Image.open(p) as im:
            sz = im.size
        jpath = p.with_suffix(".json")
        meta = json.loads(jpath.read_text(encoding="utf-8")) if jpath.exists() else None
        by_size.setdefault(sz, []).append({"path": p, "name": p.name, "meta": meta})
    return by_size


def _build_class_masks(crop_shape, meta, pdf_w_pt, pdf_h_pt, dpi=DPI_AUDIT):
    h_c, w_c = crop_shape
    w_canvas = float(meta["width_px"])
    h_canvas = float(meta["height_px"])
    sx = w_c / w_canvas
    sy = h_c / h_canvas

    text_mask = Image.new("L", (w_c, h_c), 0)
    td = ImageDraw.Draw(text_mask)
    for tb in meta.get("text_boxes", []):
        bx1, by1, bx2, by2 = tb["box"]
        pad = 2
        td.rectangle(
            [max(0, int(bx1 * sx) - pad), max(0, int(by1 * sy) - pad),
             min(w_c, int(bx2 * sx) + pad), min(h_c, int(by2 * sy) + pad)],
            fill=255,
        )
    text_arr = np.array(text_mask) > 0

    strokes = meta.get("strokes", [])
    has_pts = any("ideal_pts_pt" in s for s in strokes)
    if not has_pts:
        return {"geom_all": ~text_arr}, text_arr

    scale_canvas = float(meta.get("scale", 8.0))
    px_per_pt = dpi / 72.0

    cls_imgs = {
        "main": Image.new("L", (w_c, h_c), 0),
        "aux": Image.new("L", (w_c, h_c), 0),
        "bold": Image.new("L", (w_c, h_c), 0),
    }
    cls_draws = {k: ImageDraw.Draw(v) for k, v in cls_imgs.items()}

    for s in strokes:
        pts_pt = s.get("ideal_pts_pt")
        if not pts_pt or len(pts_pt) < 2:
            continue
        s_cls = s.get("stroke_class")
        if not s_cls:
            kind = s.get("kind", "line")
            if kind in BOLD_KINDS:
                s_cls = "bold"
            elif kind in AUX_KINDS:
                s_cls = "aux"
            else:
                s_cls = "main"
        if s_cls not in cls_draws:
            s_cls = "main"
        pts_crop = [(x * scale_canvas * sx, y * scale_canvas * sy) for x, y in pts_pt]
        band_w = max(8, int(round(4.0 * px_per_pt)))
        cls_draws[s_cls].line(pts_crop, fill=255, width=band_w)

    masks = {k: (np.array(v) > 0) & (~text_arr) for k, v in cls_imgs.items()}
    m_main, m_aux, m_bold = masks["main"], masks["aux"], masks["bold"]
    masks["main"] = m_main & (~m_aux) & (~m_bold)
    masks["aux"] = m_aux & (~m_main) & (~m_bold)
    masks["bold"] = m_bold & (~m_main) & (~m_aux)
    return {k: v for k, v in masks.items() if v.any()}, text_arr


def audit_pdf_strokes_300dpi(pdf_path: Path, img_dir: Path, ref_override: float = None):
    doc = pymupdf.open(pdf_path)
    try:
        text_ref = measure_pdf_text_stroke_ref(doc, dpi=DPI_AUDIT)
        if ref_override is not None:
            text_ref["p50"] = float(ref_override)
        by_size = _match_img_meta_map(img_dir)
        used_names = set()
        records = []

        for pi, page in enumerate(doc):
            pix = page.get_pixmap(dpi=int(DPI_AUDIT))
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, 0]
            for im in page.get_image_info():
                bb = im["bbox"]
                w_pt = bb[2] - bb[0]
                h_pt = bb[3] - bb[1]
                w_px, h_px = int(im.get("width", 0)), int(im.get("height", 0))
                x0 = max(0, int(math.floor(bb[0] * PX_PER_PT_AUDIT)))
                y0 = max(0, int(math.floor(bb[1] * PX_PER_PT_AUDIT)))
                x1 = min(arr.shape[1], int(math.ceil(bb[2] * PX_PER_PT_AUDIT)))
                y1 = min(arr.shape[0], int(math.ceil(bb[3] * PX_PER_PT_AUDIT)))
                crop = arr[y0:y1, x0:x1]

                matched = None
                cands = by_size.get((w_px, h_px), [])
                for c in cands:
                    if c["name"] not in used_names:
                        matched = c
                        used_names.add(c["name"])
                        break
                if matched is None and cands:
                    matched = cands[0]

                name = matched["name"] if matched else f"img_{w_px}x{h_px}"
                meta = matched["meta"] if matched else None

                if name.startswith("trace_uline_"):
                    ul_crop = crop[int(crop.shape[0] * 0.84):, :]
                    r = measure_stroke_on_gray(ul_crop, dpi=DPI_AUDIT)
                    if r:
                        records.append({"page": pi + 1, "name": name, "class": "main", "subclass": "uline", **r})
                elif name.startswith("trace_strike_"):
                    r = measure_stroke_on_gray(crop[:, :max(6, int(crop.shape[1] * 0.48))], dpi=DPI_AUDIT)
                    if r:
                        records.append({"page": pi + 1, "name": name, "class": "strike", "subclass": "strike", **r})
                elif w_pt > 140 and h_pt > 50:
                    if meta is not None:
                        cls_masks, _ = _build_class_masks(crop.shape, meta, w_pt, h_pt, dpi=DPI_AUDIT)
                        for cls_key, cmask in cls_masks.items():
                            r = measure_stroke_on_gray(crop, dpi=DPI_AUDIT, roi_mask=cmask)
                            if r:
                                mapped_cls = "main" if cls_key == "geom_all" else cls_key
                                records.append({"page": pi + 1, "name": name, "class": mapped_cls, "subclass": cls_key, **r})
                    else:
                        r = measure_stroke_on_gray(crop, dpi=DPI_AUDIT)
                        if r:
                            records.append({"page": pi + 1, "name": name, "class": "main", "subclass": "diagram_raw", **r})
        return text_ref, records
    finally:
        doc.close()
