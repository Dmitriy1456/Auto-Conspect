import glob
import hashlib
import json
import math
import os
import re
import statistics
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image
import pymupdf

import stroke_audit
from conspect_engine import (
    CORE_DOCX,
    HUMANIZE_LEVEL,
    IMG_ROOT,
    RESULT_DIR,
    SYMBOL_BANK,
)
from generate_illustrations import DiagramBuilder, STROKE_MIN, font_label, font_sub_lbl
from stroke_engine import RULES_LOCK, SCALE


def _zhang_suen_thin(binary):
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


def _measure_geom_strokes(mask):
    ys0, xs0 = np.where(mask)
    if len(ys0) == 0:
        return {"min_px": 0.0, "mean_px": 0.0, "std_px": 0.0, "cv_pct": 0.0}
    y1, y2 = max(0, int(ys0.min()) - 4), min(mask.shape[0], int(ys0.max()) + 5)
    x1, x2 = max(0, int(xs0.min()) - 4), min(mask.shape[1], int(xs0.max()) + 5)
    sub = mask[y1:y2, x1:x2]
    h, w = sub.shape

    dist = np.zeros((h, w), dtype=np.float32)
    cur = sub.copy()
    step = 0
    while cur.any() and step < 25:
        step += 1
        dist[cur] = step
        p = np.pad(cur, 1, mode='constant', constant_values=False)
        if step % 2 == 1:
            cur = p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
        else:
            cur = (p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:] &
                   p[:-2, :-2] & p[:-2, 2:] & p[2:, :-2] & p[2:, 2:])

    skel = _zhang_suen_thin(sub)
    s_u8 = skel.astype(np.uint8)
    sp = np.pad(s_u8, 1, mode='constant', constant_values=0)
    nb = (sp[:-2, :-2] + sp[:-2, 1:-1] + sp[:-2, 2:] +
          sp[1:-1, :-2] + sp[1:-1, 2:] +
          sp[2:, :-2] + sp[2:, 1:-1] + sp[2:, 2:])
    ej = skel & ((nb == 1) | (nb >= 3))
    for _ in range(10):
        ep = np.pad(ej, 1, mode='constant', constant_values=False)
        ej = (ep[:-2, :-2] | ep[:-2, 1:-1] | ep[:-2, 2:] |
              ep[1:-1, :-2] | ep[1:-1, 1:-1] | ep[1:-1, 2:] |
              ep[2:, :-2] | ep[2:, 1:-1] | ep[2:, 2:])

    clean_skel = skel & (nb == 2) & (~ej) & (dist >= 5.0) & (dist <= 12.0)
    ys, xs = np.where(clean_skel)
    dirs = [(1, 0), (0, 1), (1, 1), (1, -1), (2, 1), (2, -1), (1, 2), (1, -2)]
    widths = []
    for y, x in zip(ys[::2], xs[::2]):
        best = 999.0
        for dx, dy in dirs:
            cnt = 1.0
            dstep = math.hypot(dx, dy)
            for sgn in (1, -1):
                k = 1
                while k < 28:
                    nx = int(round(x + sgn * k * dx / dstep))
                    ny = int(round(y + sgn * k * dy / dstep))
                    if 0 <= nx < w and 0 <= ny < h and sub[ny, nx]:
                        cnt += 1.0
                        k += 1
                    else:
                        break
            if cnt < best:
                best = cnt
        if 10.0 <= best <= 24.0:
            widths.append(best)
    if not widths:
        return {"min_px": 0.0, "mean_px": 0.0, "std_px": 0.0, "cv_pct": 0.0}
    widths = np.array(widths)
    return {
        "min_px": round(float(widths.min()), 2),
        "mean_px": round(float(widths.mean()), 2),
        "std_px": round(float(widths.std()), 2),
        "cv_pct": round(float(widths.std() / widths.mean() * 100.0), 2),
    }


def _crofton_width_pt(bin_mask, scale=SCALE):
    if bin_mask.sum() < 200:
        return None
    h_t = np.abs(np.diff(bin_mask.astype(np.int8), axis=1)).sum()
    v_t = np.abs(np.diff(bin_mask.astype(np.int8), axis=0)).sum()
    perim = (h_t + v_t) * (math.pi / 4.0)
    if perim <= 0:
        return None
    return float((2.0 * bin_mask.sum() / perim) / scale)


def _extract_pdf_context(doc, img_dir):
    """Collects per-page visual lines, chars, images, and gaps from the PDF."""
    pages_ctx = []
    space_gaps = []
    all_visual_lines_txt = []
    by_size = stroke_audit._match_img_meta_map(Path(img_dir)) if img_dir and Path(img_dir).exists() else {}
    used_table_imgs = set()

    for pi, page in enumerate(doc):
        all_imgs = page.get_image_info()
        all_bboxes = [im["bbox"] for im in all_imgs]
        large_imgs = [im for im in all_imgs if (im["bbox"][2] - im["bbox"][0]) > 150 and (im["bbox"][3] - im["bbox"][1]) > 55]
        inline_imgs = [im for im in all_imgs if not ((im["bbox"][2] - im["bbox"][0]) > 150 and (im["bbox"][3] - im["bbox"][1]) > 55)]
        raw_blocks = page.get_text("rawdict")["blocks"]
        text_lines = []
        page_spans = []
        page_chars = []
        line_word_stds = []

        for b in raw_blocks:
            if b["type"] != 0:
                continue
            for l in b["lines"]:
                chars = [c for s in l["spans"] for c in s["chars"]]
                line_txt = "".join(c["c"] for c in chars).strip()
                for s in l["spans"]:
                    page_spans.append(s)
                page_chars.extend(chars)
                if not line_txt:
                    continue
                l_bb = l["bbox"]
                text_lines.append((l_bb, line_txt, chars))

                reg_chars = [c for s in l["spans"] if 32.5 <= s["size"] <= 35.5 for c in s["chars"]]
                words_y, cur_y, cur_x = [], [], []
                prev_end_x = None
                last_sp = False
                sp_cnt = 0
                for c in reg_chars:
                    ch = c["c"]
                    if ch in (" ", "\u00A0"):
                        if cur_y:
                            words_y.append(float(np.median(cur_y)))
                            prev_end_x = max(cur_x)
                            cur_y, cur_x = [], []
                        sp_cnt += 1
                        last_sp = True
                    else:
                        if last_sp and prev_end_x is not None and sp_cnt == 1:
                            gap = c["bbox"][0] - prev_end_x
                            if 3.0 <= gap <= 14.5:
                                space_gaps.append(gap)
                        last_sp = False
                        sp_cnt = 0
                        cur_y.append(c["origin"][1])
                        cur_x.append(c["bbox"][2])
                if cur_y:
                    words_y.append(float(np.median(cur_y)))
                if len(words_y) >= 3:
                    line_word_stds.append(float(np.std(words_y)))

        items = [(bb, txt) for bb, txt, _ in text_lines]
        for im in inline_imgs:
            items.append((im["bbox"], "[IMG]"))
        items.sort(key=lambda item: ((item[0][1] + item[0][3]) / 2.0, item[0][0]))

        # Group text segments into visual lines first, then attach inline_imgs on the same horizontal band
        # so an inline PNG whose bbox ymid sits slightly above its line's text ymid is never dropped.
        visual_lines = []
        for bb, txt, _ in sorted(text_lines, key=lambda x: ((x[0][1] + x[0][3]) / 2.0, x[0][0])):
            ymid = (bb[1] + bb[3]) / 2.0
            if visual_lines and abs(ymid - visual_lines[-1]["ymid"]) <= 12.0:
                vl = visual_lines[-1]
                vl["segs"].append((bb, txt))
                vl["text_bbox"] = (
                    min(vl["text_bbox"][0], bb[0]), min(vl["text_bbox"][1], bb[1]),
                    max(vl["text_bbox"][2], bb[2]), max(vl["text_bbox"][3], bb[3]),
                )
                vl["ymid"] = (vl["text_bbox"][1] + vl["text_bbox"][3]) / 2.0
            else:
                visual_lines.append({"text_bbox": bb, "ymid": ymid, "segs": [(bb, txt)]})

        for im in inline_imgs:
            bb = im["bbox"]
            ymid = (bb[1] + bb[3]) / 2.0
            best_vl = None
            best_dist = 14.0
            for vl in visual_lines:
                d = abs(ymid - vl["ymid"])
                if d <= best_dist:
                    best_dist = d
                    best_vl = vl
            if best_vl is not None:
                best_vl["segs"].append((bb, "[IMG]"))

        for vl in visual_lines:
            vl["segs"].sort(key=lambda s: s[0][0])
            vl["text"] = " ".join(s[1] for s in vl["segs"]).strip()
            all_visual_lines_txt.append(vl["text"])

        # Full line bboxes including inline/standalone formula PNGs (for D30-D32 left drift & slack audit)
        all_lines = []
        for bb, txt in items:
            ymid = (bb[1] + bb[3]) / 2.0
            merged = False
            if all_lines:
                prev_ln = all_lines[-1]
                pbb = prev_ln["bbox"]
                tol = 14.0 if (txt == "[IMG]" or prev_ln["is_only_img"]) else 12.0
                if abs(ymid - prev_ln["ymid"]) <= tol:
                    prev_ln["segs"].append((bb, txt))
                    prev_ln["bbox"] = (
                        min(pbb[0], bb[0]), min(pbb[1], bb[1]),
                        max(pbb[2], bb[2]), max(pbb[3], bb[3]),
                    )
                    if txt != "[IMG]":
                        if prev_ln["text_bbox"] is None:
                            prev_ln["text_bbox"] = bb
                        else:
                            tbb = prev_ln["text_bbox"]
                            prev_ln["text_bbox"] = (
                                min(tbb[0], bb[0]), min(tbb[1], bb[1]),
                                max(tbb[2], bb[2]), max(tbb[3], bb[3]),
                            )
                        prev_ln["ymid"] = (prev_ln["text_bbox"][1] + prev_ln["text_bbox"][3]) / 2.0
                        prev_ln["is_only_img"] = False
                    else:
                        prev_ln["has_img"] = True
                    merged = True
            if not merged:
                all_lines.append({
                    "bbox": bb,
                    "text_bbox": None if txt == "[IMG]" else bb,
                    "ymid": ymid,
                    "segs": [(bb, txt)],
                    "has_img": (txt == "[IMG]"),
                    "is_only_img": (txt == "[IMG]"),
                })
        for ln in all_lines:
            ln["segs"].sort(key=lambda s: s[0][0])
            ln["text"] = " ".join(s[1] for s in ln["segs"]).strip()
            ln["is_only_img"] = all(s[1] == "[IMG]" for s in ln["segs"])
            # Centered lines sit far to the right of max left drift (42.5 + 4.5mm = 55.3 pt)
            ln["is_centered"] = (ln["bbox"][0] > 75.0)

        table_visual_lines = 0
        for im in large_imgs:
            w_px, h_px = int(im.get("width", 0)), int(im.get("height", 0))
            cands = by_size.get((w_px, h_px), [])
            matched = next((c for c in cands if c["name"] not in used_table_imgs), cands[0] if cands else None)
            if matched and matched.get("meta"):
                used_table_imgs.add(matched["name"])
                extra = matched["meta"].get("extra", {})
                if extra.get("is_table"):
                    y_bands = {int(c["text_box"][1] // 80) for c in extra.get("cell_checks", []) if c.get("role") != "annotation"}
                    table_visual_lines += len(y_bands)

        pages_ctx.append({
            "page_num": pi + 1,
            "page": page,
            "all_imgs": all_imgs,
            "all_bboxes": all_bboxes,
            "large_imgs": large_imgs,
            "inline_imgs": inline_imgs,
            "text_lines": text_lines,
            "visual_lines": visual_lines,
            "table_visual_lines": table_visual_lines,
            "all_lines": all_lines,
            "spans": page_spans,
            "chars": page_chars,
            "line_word_stds": line_word_stds,
        })

    mean_space_gap = float(np.mean(space_gaps)) if space_gaps else 7.65
    return {
        "pages": pages_ctx,
        "space_gaps": space_gaps,
        "mean_space_gap": mean_space_gap,
        "all_visual_lines_txt": all_visual_lines_txt,
    }


# ------------------------------------------------------------------
# Individual checks D01..D24 (1 function per defect)
# ------------------------------------------------------------------

def check_D01(ctx):
    bad = []
    for pc in ctx["pages"]:
        for vl in pc["visual_lines"]:
            t = vl["text"]
            # Broken equality / formula ending with '=' or lone operator or lone '| : c' or orphaned '»'
            if re.search(r'(?:^|\s)[A-Za-zα-ωΑ-Ω0-9_"\'\)\]]+\s*(?:=|·|\+|\[)\s*$', t) and not t.endswith("—"):
                bad.append(f"стр. {pc['page_num']}, строка {t!r}")
            if re.fullmatch(r'\|\s*:\s*[A-Za-z0-9()·\s]+', t):
                bad.append(f"стр. {pc['page_num']}, оторванный делитель {t!r}")
            if re.match(r'^»', t) or re.search(r'«e-\s*$', t):
                bad.append(f"стр. {pc['page_num']}, разрыв перед '»' в {t!r}")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D02(ctx):
    bad = []
    heading_re = re.compile(r'^(?:[А-Я]\.\s|[0-9]+\)\s|[0-9]+\.\s)')
    for pc in ctx["pages"]:
        vls = pc["visual_lines"]
        if not vls:
            continue
        last_vl = vls[-1]
        last_txt = last_vl["text"]
        has_diag_below = any(im["bbox"][1] >= last_vl["text_bbox"][1] for im in pc["large_imgs"])
        if not has_diag_below:
            if heading_re.match(last_txt) or last_txt.endswith(("ствия:", "маятник:", "колебаний:", "Комптона:", "Резерфорда:", "импульса:")):
                bad.append(f"стр. {pc['page_num']}, строка {last_txt!r}")
        for idx_v, vl in enumerate(vls):
            if "Вывод формулы Комптона:" in vl["text"] and len(vls) - 1 - idx_v < 2:
                bad.append(f"стр. {pc['page_num']}, 'Вывод формулы Комптона:' без 2 строк формулы ниже")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D03(ctx):
    min_lines = int(RULES_LOCK["qa"]["min_lines_per_page"])
    bad = []
    for pc in ctx["pages"]:
        eff_lines = len(pc["visual_lines"]) + int(pc.get("table_visual_lines", 0))
        if eff_lines < min_lines:
            bad.append(f"стр. {pc['page_num']}: {eff_lines} строк (< {min_lines})")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D04(ctx):
    raw_tokens = RULES_LOCK["qa"]["raw_tokens"]
    bad = []
    for pc in ctx["pages"]:
        for _, line_txt, _ in pc["text_lines"]:
            found = [tok for tok in raw_tokens if tok in line_txt]
            if found:
                bad.append(f"стр. {pc['page_num']}, токены {found} в {line_txt!r}")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D05(ctx, docx_path, img_dir):
    bad = []
    for pc in ctx["pages"]:
        for _, line_txt, _ in pc["text_lines"]:
            if "^" in line_txt:
                bad.append(f"стр. {pc['page_num']}, '^' в {line_txt!r}")
    with zipfile.ZipFile(docx_path) as zd:
        d_xml = ET.fromstring(zd.read("word/document.xml"))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        for t_el in d_xml.findall(".//w:t", ns):
            if t_el.text and "^" in t_el.text:
                bad.append(f"DOCX raw '^' в {t_el.text!r}")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D06(ctx, img_dir):
    tol_pct = float(RULES_LOCK["qa"]["formula_scale_tol_pct"])
    bad = []
    for pc in ctx["pages"]:
        for im in pc["inline_imgs"]:
            w_px, h_px = im.get("width", 0), im.get("height", 0)
            if w_px <= 0:
                continue
            ideal_w_pt = w_px / SCALE
            bb = im["bbox"]
            pdf_w_pt = bb[2] - bb[0]
            # Inline formula PNGs >= 18 pt wide shouldn't shrink > 5%
            if ideal_w_pt >= 18.0:
                diff_pct = abs(pdf_w_pt - ideal_w_pt) / ideal_w_pt * 100.0
                if diff_pct > tol_pct:
                    bad.append(f"стр. {pc['page_num']}, формула {pdf_w_pt:.1f}pt vs {ideal_w_pt:.1f}pt ({diff_pct:.1f}%)")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D07(ctx):
    bad = []
    for pc in ctx["pages"]:
        for vl in pc["visual_lines"]:
            t = vl["text"]
            if t.startswith(("= ", "+ ", "· ")):
                # Intentional continuation line starting with '=' or '+' after multi-line equation split is allowed only if not orphaned;
                # Wait: check D07 strictly: line should NOT end with math operator '=', '·', '+' or '-' (standalone operator, not word hyphen!)
                pass
            if re.search(r'(?:^|\s)[=·+]\s*$', t) or re.search(r'\s-\s*$', t):
                bad.append(f"стр. {pc['page_num']}, оборвана на операторе: {t!r}")
            if re.match(r'^·\s+', t):
                bad.append(f"стр. {pc['page_num']}, начинается с оператора '·': {t!r}")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D08(ctx):
    max_gap = float(RULES_LOCK["qa"]["max_punct_gap_ratio"]) * ctx["mean_space_gap"]
    bad = []
    for pc in ctx["pages"]:
        prev_line_txt = ""
        for _, line_txt, chars in pc["text_lines"]:
            # Exclude integer lists like '1, 2, 3'
            cleaned = re.sub(r'\b\d+(?:,\s+\d+){2,}', 'LIST', line_txt)
            if re.search(r'\d,\s+\d', cleaned):
                bad.append(f"стр. {pc['page_num']}, пробел после запятой в {line_txt!r}")
            if re.search(r'\d,$', prev_line_txt) and re.match(r'^\d', line_txt):
                bad.append(f"стр. {pc['page_num']}, разорвана дробь {prev_line_txt!r} / {line_txt!r}")
            for i in range(1, len(chars) - 1):
                if chars[i]["c"] == "," and chars[i - 1]["c"].isdigit() and chars[i + 1]["c"].isdigit():
                    gap_after = chars[i + 1]["bbox"][0] - chars[i]["bbox"][2]
                    if gap_after > max_gap:
                        bad.append(f"стр. {pc['page_num']}, щель {gap_after:.2f}pt после ',' в числе")
            prev_line_txt = line_txt
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D09(ctx):
    max_gap = float(RULES_LOCK["qa"]["max_punct_gap_ratio"]) * ctx["mean_space_gap"]
    bad = []
    punct_set = set(",.;:)»")
    for pc in ctx["pages"]:
        inline_bbs = [im["bbox"] for im in pc["inline_imgs"]]
        for _, line_txt, chars in pc["text_lines"]:
            raw_line = "".join(c["c"] for c in chars)
            if raw_line.startswith("\u00A0") and raw_line.strip():
                # Check if leading NBSP is real (not spanning an inline image)
                c0 = chars[0]["bbox"]
                spans_img = any(min(c0[2], ib[2]) - max(c0[0], ib[0]) > 2.0 and min(c0[3], ib[3]) - max(c0[1], ib[1]) > 2.0 for ib in inline_bbs)
                if not spans_img:
                    bad.append(f"стр. {pc['page_num']}, ведущий NBSP в {raw_line!r}")
            if re.search(r'\.\s+-(?:м\.|ся)', line_txt):
                bad.append(f"стр. {pc['page_num']}, пробел перед -м./-ся в {line_txt!r}")
            for i in range(1, len(chars)):
                ch = chars[i]["c"]
                if ch in punct_set:
                    prev_c = chars[i - 1]
                    if prev_c["c"] in (" ", "\u00A0"):
                        # Skip synthetic PyMuPDF space spanning an inline image
                        pbb = prev_c["bbox"]
                        spans_img = any(min(pbb[2], ib[2]) - max(pbb[0], ib[0]) > 2.0 and min(pbb[3], ib[3]) - max(pbb[1], ib[1]) > 2.0 for ib in inline_bbs)
                        prev_prev = chars[i - 2]["c"] if i >= 2 else ""
                        if not spans_img and not (ch == ":" and prev_prev == "|") and not (ch == "." and prev_prev == ","):
                            bad.append(f"стр. {pc['page_num']}, пробел перед {ch!r} в {line_txt!r}")
                    else:
                        gap = chars[i]["bbox"][0] - prev_c["bbox"][2]
                        if gap > max_gap and not (ch == "," and prev_c["c"].isdigit()):
                            # Allow ')' after superscript/subscript or ellipsis '...'
                            is_ellipsis = (ch == "." and ((i + 1 < len(chars) and chars[i + 1]["c"] == ".") or prev_c["c"] == "."))
                            if not is_ellipsis and not (ch == ")" and chars[i - 1]["origin"][1] != chars[0]["origin"][1]):
                                bad.append(f"стр. {pc['page_num']}, зазор {gap:.2f}pt перед {ch!r} в {line_txt!r}")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D10(ctx):
    min_fill = float(RULES_LOCK["qa"]["fill_ratio_min"])
    p_h = float(RULES_LOCK["page"]["height_pt"])
    top_m = float(RULES_LOCK["page"]["top_margin_pt"])
    bot_min_pt = float(RULES_LOCK["page"]["bottom_margin_min_mm"]) / 25.4 * 72.0
    usable_h = p_h - top_m - bot_min_pt
    bad = []
    pages = ctx["pages"]
    for pc in pages[:-1]:  # All non-final pages
        all_b = pc["all_bboxes"] + [l[0] for l in pc["text_lines"]]
        if not all_b:
            bad.append(f"стр. {pc['page_num']}: пустая")
            continue
        fill = (max(b[3] for b in all_b) - min(b[1] for b in all_b)) / usable_h
        if fill < min_fill:
            bad.append(f"стр. {pc['page_num']}: fill_ratio={fill:.2f} (< {min_fill})")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D11(ctx, img_dir):
    min_lbl = float(RULES_LOCK["images"]["diagram_label_min_pt"])
    min_sub = float(RULES_LOCK["images"]["diagram_sub_min_pt"])
    wide_thr = float(RULES_LOCK["images"]["wide_aspect_threshold"])
    full_w_pt = float(RULES_LOCK["images"]["insert_width_pt"])
    bad = []
    for p in sorted(glob.glob(str(img_dir / "[0-9]*.png"))):
        with Image.open(p) as im:
            w_px, h_px = im.size
        if w_px != int(RULES_LOCK["images"]["canvas_w"]):
            bad.append(f"{os.path.basename(p)}: width {w_px} != {RULES_LOCK['images']['canvas_w']}")
    for pc in ctx["pages"]:
        for im in pc["large_imgs"]:
            w_px, h_px = im.get("width", 0), im.get("height", 0)
            bb = im["bbox"]
            pdf_w = bb[2] - bb[0]
            if w_px > 0 and pdf_w > 0:
                px_per_pt = w_px / pdf_w
                lbl_pt = font_label.size / px_per_pt
                sub_pt = font_sub_lbl.size / px_per_pt
                if lbl_pt < min_lbl:
                    bad.append(f"стр. {pc['page_num']}, подпись {lbl_pt:.1f}pt < {min_lbl}pt")
                if sub_pt < min_sub:
                    bad.append(f"стр. {pc['page_num']}, индекс {sub_pt:.1f}pt < {min_sub}pt")
                if (w_px / float(max(1, h_px))) >= wide_thr and pdf_w < full_w_pt * 0.98:
                    bad.append(f"стр. {pc['page_num']}, широкая схема вставлена на {pdf_w:.1f}pt (< 98% от {full_w_pt}pt)")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D12(img_dir):
    bad = []
    for p in sorted(glob.glob(str(img_dir / "trace_strike_*.png"))):
        arr = np.array(Image.open(p).convert("RGBA"))[:, :, 3] > 128
        # Verify strike PNG isn't a solid opaque rectangle (>75% fill on left half)
        left_half = arr[:, :max(1, arr.shape[1] // 2)]
        fill_frac = float(left_half.mean())
        if fill_frac > 0.70:
            bad.append(f"{os.path.basename(p)}: плотная заливка {fill_frac:.2f}")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D13(docx_path):
    bad = []
    with zipfile.ZipFile(docx_path) as zd:
        d_xml = ET.fromstring(zd.read("word/document.xml"))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        for r in d_xml.findall(".//w:r", ns):
            t_el = r.find("./w:t", ns)
            if t_el is not None and t_el.text and re.search(r'[А-ЯЁ]{2,}', t_el.text):
                sp_el = r.find("./w:rPr/w:spacing", ns)
                if sp_el is not None:
                    val = int(sp_el.attrib.get(f"{{{ns['w']}}}val", "0"))
                    if val < 0:
                        bad.append(f"DOCX аббревиатура {t_el.text!r} с w:spacing={val}")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D14(ctx):
    audit_json = json.loads((SYMBOL_BANK / "bochkas_glyph_audit.json").read_text(encoding="utf-8"))
    supported_chars = set(audit_json["supported_chars_set"]) | {"\u00A0", "\n", "\r", "\t"}
    bad = []
    for pc in ctx["pages"]:
        for _, line_txt, _ in pc["text_lines"]:
            if re.search(r'(?<![A-Za-z])n(?![A-Za-z])', line_txt):
                bad.append(f"стр. {pc['page_num']}: текстовый 'n' в {line_txt!r} (нужен sym_n PNG)")
        for s in pc["spans"]:
            if s["size"] < 10:
                continue
            for c in s["chars"]:
                ch = c["c"]
                if ch == "α":
                    bad.append(f"стр. {pc['page_num']}: текстовый 'α' (нужен sym_alpha PNG)")
                if ch == "ρ":
                    bad.append(f"стр. {pc['page_num']}: текстовый 'ρ' (нужен sym_rho PNG)")
                if ch not in supported_chars and ord(ch) > 31:
                    bad.append(f"стр. {pc['page_num']}: нет глифа {ch!r} ({hex(ord(ch))})")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D15(ctx, docx_path):
    bad = []
    with zipfile.ZipFile(docx_path) as zd:
        d_xml = ET.fromstring(zd.read("word/document.xml"))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        full_txt = "".join(t.text or "" for t in d_xml.findall(".//w:t", ns))
        if "''" in full_txt:
            bad.append("DOCX содержит двойной апостроф ''")
    for pc in ctx["pages"]:
        for _, line_txt, _ in pc["text_lines"]:
            if "''" in line_txt:
                bad.append(f"стр. {pc['page_num']}: '' в {line_txt!r}")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D16(ctx, docx_path):
    floor_pt = float(RULES_LOCK["page"]["left_margin_floor_pt"])
    bad = []
    with zipfile.ZipFile(docx_path) as zd:
        d_xml = ET.fromstring(zd.read("word/document.xml"))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        inds = []
        for p in d_xml.findall(".//w:body/w:p", ns):
            ind = p.find("./w:pPr/w:ind", ns)
            if ind is not None and f"{{{ns['w']}}}left" in ind.attrib:
                lv = int(ind.attrib[f"{{{ns['w']}}}left"])
                if lv < 0:
                    bad.append(f"отрицательный w:left={lv}")
                txt = "".join(t.text or "" for t in p.findall(".//w:t", ns)).strip()
                if txt:
                    inds.append((txt[:20], lv))
        if HUMANIZE_LEVEL > 0:
            for i in range(len(inds) - 1):
                if inds[i][1] == inds[i + 1][1]:
                    bad.append(f"повтор w:left={inds[i][1]} подряд ({inds[i][0]!r})")
    for pc in ctx["pages"]:
        for bb, line_txt, _ in pc["text_lines"]:
            if bb[0] < floor_pt:
                bad.append(f"стр. {pc['page_num']}: x0={bb[0]:.1f}pt < {floor_pt}pt ({line_txt!r})")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D17(ctx):
    p_h = float(RULES_LOCK["page"]["height_pt"])
    min_mm = float(RULES_LOCK["page"]["bottom_margin_min_mm"])
    bad = []
    for pc in ctx["pages"]:
        all_b = pc["all_bboxes"] + [l[0] for l in pc["text_lines"]]
        if not all_b:
            continue
        max_y = max(b[3] for b in all_b)
        bot_mm = (p_h - max_y) / 72.0 * 25.4
        if bot_mm < min_mm:
            bad.append(f"стр. {pc['page_num']}: нижний край {bot_mm:.1f}мм < {min_mm}мм")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D18(img_dir):
    bad = []
    for p in sorted(glob.glob(str(img_dir / "*.png"))):
        arr = np.array(Image.open(p).convert("RGBA"))
        m = arr[:, :, 3] > 0
        if m.any() and np.any(arr[m][:, :3] != 0):
            bad.append(os.path.basename(p))
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D19(img_dir):
    bad = []
    for pat, label in (("formula_*.png", "формулы"), ("trace_uline_*.png", "подчёркивания"), ("trace_strike_*.png", "зачёркивания")):
        hashes = {}
        for fp in sorted(glob.glob(str(img_dir / pat))):
            h = hashlib.md5(Path(fp).read_bytes()).hexdigest()[:12]
            hashes.setdefault(h, []).append(os.path.basename(fp))
        dups = [v for v in hashes.values() if len(v) > 1]
        if HUMANIZE_LEVEL > 0 and dups:
            bad.append(f"{label}: {dups}")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D20(docx_path, img_dir):
    bad = []
    dev_lo, dev_hi = RULES_LOCK["qa"]["straightness_dev_pt_range"]
    with zipfile.ZipFile(docx_path) as zd:
        d_xml = ET.fromstring(zd.read("word/document.xml"))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        if d_xml.findall(".//w:u", ns):
            bad.append("DOCX содержит стандартное подчёркивание w:u")
    for jf in sorted(glob.glob(str(img_dir / "[0-9]*.json"))):
        meta = json.loads(Path(jf).read_text(encoding="utf-8"))
        fid = meta["figure_id"]
        devs = [
            s["max_perp_dev_pt"] for s in meta.get("strokes", [])
            if s["kind"] in ("line", "axis", "box_edge") and s.get("ideal_len_pt", 0) >= 18.0
        ]
        if HUMANIZE_LEVEL > 0 and devs:
            if min(devs) < dev_lo or max(devs) > dev_hi:
                bad.append(f"{fid}: max_perp_dev_pt={min(devs):.2f}..{max(devs):.2f} вне [{dev_lo}, {dev_hi}]")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D21(docx_path):
    bad = []
    with zipfile.ZipFile(docx_path) as zd:
        d_xml = ET.fromstring(zd.read("word/document.xml"))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        chain = 0
        for p in d_xml.findall(".//w:body/w:p", ns):
            has_kn = p.find("./w:pPr/w:keepNext", ns) is not None
            txt = "".join(t.text or "" for t in p.findall(".//w:t", ns)).strip()
            if has_kn:
                chain += 1
                if len(txt) > 200:
                    bad.append(f"keepNext на длинном абзаце ({len(txt)} симв.): {txt[:24]!r}")
                if chain > 4:
                    bad.append(f"длинная цепочка keepNext ({chain} подряд)")
            else:
                chain = 0
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D22(ctx, img_dir):
    """D22: Page-raster stroke parity (+-15% of measured BOCHKAS text stroke on page raster)."""
    tol = float(RULES_LOCK["qa"]["pdf_scale_parity_tol_frac"])
    if not ctx["pages"]:
        return ("PASS", "")
    pdf_path = Path(ctx["pages"][0]["page"].parent.name)
    text_ref, records = stroke_audit.audit_pdf_strokes_300dpi(pdf_path, Path(img_dir))
    ref_pt = float(text_ref["p50"])
    bad = []
    for r in records:
        if r["class"] == "main":
            p50 = r["p50"]
            if not (ref_pt * (1.0 - tol) <= p50 <= ref_pt * (1.0 + tol)):
                bad.append(f"стр. {r['page']} {r['name']}: штрих {p50:.2f}pt вне {ref_pt:.2f}pt±{int(tol*100)}%")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D23(ctx, docx_path):
    pdf_substr = RULES_LOCK["typography"]["pdf_font_substr"]
    bad = []
    for pc in ctx["pages"]:
        for f in pc["page"].get_fonts():
            if pdf_substr not in f[3]:
                bad.append(f"стр. {pc['page_num']}: шрифт {f[3]}")
        for s in pc["spans"]:
            if pdf_substr not in s["font"] and any(c["c"].strip() for c in s["chars"]):
                bad.append(f"стр. {pc['page_num']}: спан {s['font']}")
    with zipfile.ZipFile(docx_path) as zd, zipfile.ZipFile(CORE_DOCX) as zc:
        d_xml = ET.fromstring(zd.read("word/document.xml"))
        c_xml = ET.fromstring(zc.read("word/document.xml"))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        if d_xml.find(".//w:pgSz", ns).attrib != c_xml.find(".//w:pgSz", ns).attrib:
            bad.append("изменён w:pgSz")
        if d_xml.find(".//w:pgMar", ns).attrib != c_xml.find(".//w:pgMar", ns).attrib:
            bad.append("изменён w:pgMar")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D24(docx_path, img_dir):
    bad = []
    with zipfile.ZipFile(docx_path) as zd:
        d_xml = ET.fromstring(zd.read("word/document.xml"))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        for p in d_xml.findall(".//w:body/w:p", ns):
            parts = []
            for r in p.findall(".//w:r", ns):
                if r.find(".//w:drawing", ns) is not None:
                    parts.append("[IMG]")
                for t in r.findall(".//w:t", ns):
                    if t.text:
                        parts.append(t.text)
            full_t = "".join(parts)
            clean_t = re.sub(r'\|[\s\u00A0]*:', '|:|', full_t)
            if re.search(r'\u00A0[,.;:]', clean_t):
                bad.append(f"DOCX '\\u00A0' перед знаком препинания в {full_t[:40]!r}")
    for jf in sorted(glob.glob(str(img_dir / "[0-9]*.json"))):
        txt = Path(jf).read_text(encoding="utf-8")
        if "\\u00a0" in txt.lower() or "\u00A0" in txt:
            bad.append(f"NBSP в JSON схемы {os.path.basename(jf)}")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def _group_multiline_paragraphs(pc):
    """Groups consecutive wrapped prose lines on a PDF page into logical paragraphs (>= 3 lines checked in D30)."""
    bullet_re = re.compile(r'^(?:[-*•]|[0-9]+[.)]\s)')
    paras = []
    cur = []
    for ln in pc.get("all_lines", []):
        if ln["is_centered"] or ln["is_only_img"]:
            if cur:
                paras.append(cur)
                cur = []
            continue
        txt = ln["text"].strip()
        if not cur:
            cur = [ln]
            continue
        prev = cur[-1]
        pbb = prev["bbox"]
        ptxt = prev["text"].strip()
        dy = ln["ymid"] - prev["ymid"]
        # New paragraph on bullet/numbering, large vertical break, or short non-hyphenated previous line
        if bullet_re.match(txt) or dy > 33.5 or (pbb[2] < 300.0 and not ptxt.endswith("-")):
            paras.append(cur)
            cur = [ln]
        else:
            cur.append(ln)
    if cur:
        paras.append(cur)
    return paras


def compute_d30_metrics(ctx):
    """Computes per-paragraph and per-page left-drift statistics for D30 inspection & reporting."""
    pt_to_mm = 25.4 / 72.0
    ld_cfg = RULES_LOCK["left_drift"]
    qa_cfg = RULES_LOCK["qa"]
    min_para_lines = int(qa_cfg["left_drift_min_para_lines"])

    multi_stats = []
    page_stats = []
    seq_seen = {}
    dup_seqs = []

    for pc in ctx["pages"]:
        lines_left = [ln for ln in pc.get("all_lines", []) if not ln["is_centered"]]
        x0_pts = [ln["bbox"][0] for ln in lines_left]
        x0_mms = [x * pt_to_mm for x in x0_pts]
        deltas_mm = [abs(x0_mms[i + 1] - x0_mms[i]) for i in range(len(x0_mms) - 1)]
        page_stats.append({
            "page_num": pc["page_num"],
            "min_x0_pt": min(x0_pts) if x0_pts else 0.0,
            "span_mm": (max(x0_mms) - min(x0_mms)) if x0_mms else 0.0,
            "max_neighbor_delta_mm": max(deltas_mm) if deltas_mm else 0.0,
        })

        for p_idx, para in enumerate(_group_multiline_paragraphs(pc)):
            if len(para) < min_para_lines:
                continue
            px_mm = [ln["bbox"][0] * pt_to_mm for ln in para]
            p_deltas = [abs(px_mm[i + 1] - px_mm[i]) for i in range(len(px_mm) - 1)]
            std_mm = float(np.std(px_mm))
            span_mm = float(max(px_mm) - min(px_mm))
            sig = tuple(round(v, 1) for v in px_mm)
            if sig in seq_seen:
                dup_seqs.append((seq_seen[sig], (pc["page_num"], p_idx + 1), sig))
            else:
                seq_seen[sig] = (pc["page_num"], p_idx + 1)
            multi_stats.append({
                "page_num": pc["page_num"],
                "lines": len(para),
                "preview": para[0]["text"][:32],
                "x0_mm": [round(v, 2) for v in px_mm],
                "std_mm": std_mm,
                "span_mm": span_mm,
                "max_delta_mm": max(p_deltas) if p_deltas else 0.0,
            })

    return {
        "multi_paras": multi_stats,
        "pages": page_stats,
        "dup_seqs": dup_seqs,
        "std_range": tuple(float(v) for v in qa_cfg["left_drift_std_mm_range"]),
        "min_span_mm": float(qa_cfg["left_drift_min_span_mm"]),
        "min_para_frac": float(qa_cfg["left_drift_min_para_frac"]),
        "neighbor_max_mm": float(ld_cfg["neighbor_delta_max_mm"]),
        "page_range_max_mm": float(ld_cfg["page_range_max_mm"]),
    }


def check_D30(ctx):
    m = compute_d30_metrics(ctx)
    floor_pt = float(RULES_LOCK["page"]["left_margin_floor_pt"])
    std_lo, std_hi = m["std_range"]
    bad = []

    for ps in m["pages"]:
        if ps["min_x0_pt"] > 0 and ps["min_x0_pt"] < floor_pt - 0.05:
            bad.append(f"стр. {ps['page_num']}: min_x0={ps['min_x0_pt']:.2f}pt < {floor_pt}pt")
        if ps["span_mm"] > m["page_range_max_mm"] + 0.01:
            bad.append(f"стр. {ps['page_num']}: размах x0={ps['span_mm']:.2f}мм > {m['page_range_max_mm']}мм")
        if ps["max_neighbor_delta_mm"] > m["neighbor_max_mm"] + 0.01:
            bad.append(f"стр. {ps['page_num']}: шаг соседних строк {ps['max_neighbor_delta_mm']:.2f}мм > {m['neighbor_max_mm']}мм")

    multis = m["multi_paras"]
    if not multis:
        bad.append("нет многострочных абзацев (>= 3 строк) для проверки дрейфа")
    else:
        span_ok = 0
        for mp in multis:
            if not (std_lo <= mp["std_mm"] <= std_hi):
                bad.append(
                    f"стр. {mp['page_num']} ({mp['preview']!r}): std={mp['std_mm']:.2f}мм вне [{std_lo}, {std_hi}]"
                )
            if mp["span_mm"] >= m["min_span_mm"]:
                span_ok += 1
        frac = span_ok / float(len(multis))
        if frac < m["min_para_frac"]:
            bad.append(f"доля абзацев с размахом >= {m['min_span_mm']}мм: {span_ok}/{len(multis)} ({frac:.0%} < {m['min_para_frac']:.0%})")

    for a, b, sig in m["dup_seqs"]:
        bad.append(f"совпали x0-последовательности абзацев {a} и {b}: {sig}")

    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def _has_large_diag_between(pc, y1, y2):
    for im in pc.get("large_imgs", []):
        imy = (im["bbox"][1] + im["bbox"][3]) / 2.0
        if y1 <= imy <= y2:
            return True
    return False


def check_D31(ctx, img_dir):
    ld_cfg = RULES_LOCK["left_drift"]
    qa_cfg = RULES_LOCK["qa"]
    p_cfg = RULES_LOCK["page"]
    right_bound_pt = float(p_cfg["width_pt"]) - float(p_cfg["pgMar"]["right"]) / 20.0
    right_safety_pt = float(ld_cfg["right_safety_mm"]) / 25.4 * 72.0
    max_x1_allowed = right_bound_pt - right_safety_pt
    fill_delta_max = float(qa_cfg["left_drift_fill_delta_max"])
    gap_ratio_max = float(qa_cfg["left_drift_gap_ratio_max"])

    bad = []
    # Measure regular text dy across pages to compute baseline step
    all_reg_dys = []
    for pc in ctx["pages"]:
        lns = pc.get("all_lines", [])
        for i in range(1, len(lns)):
            if not lns[i]["has_img"] and not lns[i - 1]["has_img"] and not lns[i]["is_centered"] and not lns[i - 1]["is_centered"]:
                dy = lns[i]["ymid"] - lns[i - 1]["ymid"]
                if 20.0 <= dy <= 34.0:
                    all_reg_dys.append(dy)
    base_dy = float(np.median(all_reg_dys)) if all_reg_dys else 26.8

    p_h = float(p_cfg["height_pt"])
    top_m = float(p_cfg["top_margin_pt"])
    bot_min_pt = float(p_cfg["bottom_margin_min_mm"]) / 25.4 * 72.0
    usable_h = p_h - top_m - bot_min_pt

    cur_fills = []
    for pc in ctx["pages"]:
        all_b = pc["all_bboxes"] + [l[0] for l in pc["text_lines"]]
        min_y = min(b[1] for b in all_b) if all_b else 0.0
        max_y = max(b[3] for b in all_b) if all_b else 0.0
        cur_fills.append((max_y - min_y) / usable_h if all_b else 0.0)

        lns = pc.get("all_lines", [])
        for ln in lns:
            x1 = ln["bbox"][2]
            if x1 > max_x1_allowed + 0.05:
                bad.append(f"стр. {pc['page_num']}: x1={x1:.1f}pt > {max_x1_allowed:.1f}pt ({ln['text'][:24]!r})")
        for i in range(1, len(lns)):
            # Check vertical gaps between consecutive non-formula lines inside text runs
            if not lns[i]["has_img"] and not lns[i - 1]["has_img"] and not lns[i]["is_centered"] and not lns[i - 1]["is_centered"]:
                if _has_large_diag_between(pc, lns[i - 1]["ymid"], lns[i]["ymid"]):
                    continue
                near_formula = (i + 1 < len(lns) and lns[i + 1]["has_img"]) or (i >= 2 and lns[i - 2]["has_img"])
                dy = lns[i]["ymid"] - lns[i - 1]["ymid"]
                if dy > gap_ratio_max * base_dy and not (near_formula and dy <= 40.0):
                    bad.append(f"стр. {pc['page_num']}: разрыв dy={dy:.1f}pt > {gap_ratio_max}×{base_dy:.1f}pt перед {lns[i]['text'][:24]!r}")

    meta_path = Path(img_dir) / "left_drift_meta.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if len(ctx["pages"]) != int(meta["baseline_page_count"]):
            bad.append(f"число страниц {len(ctx['pages'])} != baseline {meta['baseline_page_count']}")
        for idx, b_fill in enumerate(meta.get("baseline_fills", [])):
            if idx < len(cur_fills):
                diff = abs(cur_fills[idx] - float(b_fill))
                if diff > fill_delta_max + 1e-4:
                    bad.append(f"стр. {idx + 1}: fill_ratio={cur_fills[idx]:.3f} vs baseline={b_fill:.3f} (Δ={diff:.3f} > {fill_delta_max})")
        cur_total_lines = sum(len(pc.get("all_lines", [])) for pc in ctx["pages"])
        if cur_total_lines != int(meta["baseline_total_lines"]):
            bad.append(f"всего строк {cur_total_lines} != baseline {meta['baseline_total_lines']}")
        # Verify paragraph line counts and no new 1-2 word tail lines
        cur_all_lines = [ln for pc in ctx["pages"] for ln in pc.get("all_lines", [])]
        b_counts = meta.get("baseline_para_line_counts", [])
        b_short_tails = meta.get("baseline_short_tails", [])
        if sum(b_counts) == len(cur_all_lines):
            cursor = 0
            for p_i, cnt in enumerate(b_counts):
                seg = cur_all_lines[cursor:cursor + cnt]
                cursor += cnt
                last_words = [w for w in seg[-1]["text"].split() if w != "[IMG]"]
                if len(last_words) <= 2 and p_i not in b_short_tails and not seg[-1]["is_only_img"]:
                    # Check if word count shrank from baseline
                    b_tail_wc = meta.get("baseline_tail_word_counts", [])
                    if p_i < len(b_tail_wc) and len(last_words) < b_tail_wc[p_i]:
                        bad.append(f"абзац {p_i}: новый хвост из {len(last_words)} слов ({seg[-1]['text']!r})")

    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D32(ctx, docx_path, img_dir):
    pdf_substr = RULES_LOCK["typography"]["pdf_font_substr"]
    bad = []
    for pc in ctx["pages"]:
        for f in pc["page"].get_fonts():
            if pdf_substr not in f[3]:
                bad.append(f"стр. {pc['page_num']}: сторонний шрифт {f[3]}")
        for s in pc["spans"]:
            if pdf_substr not in s["font"] and any(c["c"].strip() for c in s["chars"]):
                bad.append(f"стр. {pc['page_num']}: спан {s['font']}")
        lns = pc.get("all_lines", [])
        for i in range(1, len(lns)):
            if _has_large_diag_between(pc, lns[i - 1]["ymid"], lns[i]["ymid"]):
                continue
            dy = lns[i]["ymid"] - lns[i - 1]["ymid"]
            if dy < 14.0:
                bad.append(f"стр. {pc['page_num']}: схлопнутый интерлиньяж dy={dy:.1f}pt")
            if not lns[i]["has_img"] and not lns[i - 1]["has_img"] and dy > 38.0:
                bad.append(f"стр. {pc['page_num']}: аномальный интерлиньяж dy={dy:.1f}pt")

    max_chain = 0
    with zipfile.ZipFile(docx_path) as zd:
        d_xml = ET.fromstring(zd.read("word/document.xml"))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        chain = 0
        for p in d_xml.findall(".//w:body/w:p", ns):
            if p.find("./w:pPr/w:keepNext", ns) is not None:
                chain += 1
                max_chain = max(max_chain, chain)
            else:
                chain = 0
    if max_chain > 4:
        bad.append(f"цепочка keepNext={max_chain} > 4")

    meta_path = Path(img_dir) / "left_drift_meta.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        b_chain = int(meta.get("baseline_max_keepnext_chain", 4))
        if max_chain > b_chain:
            bad.append(f"цепочка keepNext выросла: {max_chain} > baseline {b_chain}")

    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D33(ctx, img_dir, pdf_path=None):
    """D33: Stroke thickness per class on 300 DPI page raster vs BOCHKAS text stroke + scale parity & print floor."""
    if pdf_path is None:
        pdf_path = Path(ctx["pages"][0]["page"].parent.name)
    text_ref, records = stroke_audit.audit_pdf_strokes_300dpi(Path(pdf_path), Path(img_dir))
    ref_pt = float(text_ref["p50"])
    tol = float(RULES_LOCK["qa"].get("pdf_scale_parity_tol_frac", 0.15))
    min_print_pt = float(RULES_LOCK["qa"].get("stroke_print_min_pt", 0.90))
    aux_lo_mult = float(RULES_LOCK["qa"].get("stroke_aux_min_mult", 0.60))
    aux_hi_mult = float(RULES_LOCK["qa"].get("stroke_aux_max_mult", 0.85))
    main_max_mult = float(RULES_LOCK["qa"].get("stroke_main_max_mult", 1.20))
    bold_max_mult = float(RULES_LOCK["qa"].get("stroke_bold_max_mult", 1.25))

    bad = []
    if not records:
        return ("PASS", f"нет графических штрихов (ref={ref_pt:.2f}pt)")

    for r in records:
        cls = r["class"]
        name = r["name"]
        pg = r["page"]
        p10, p50, p90, mx = r["p10"], r["p50"], r["p90"], r["max"]
        if p50 < min_print_pt or p10 < min_print_pt * 0.90:
            bad.append(f"стр. {pg} {name} [{cls}]: штрих {p50:.2f}pt (p10={p10:.2f}pt) < порога печати {min_print_pt:.2f}pt")
        if cls == "main":
            lo, hi = ref_pt * (1.0 - tol), ref_pt * (1.0 + tol)
            if not (lo <= p50 <= hi):
                bad.append(f"стр. {pg} {name}: основной штрих {p50:.2f}pt ({p50/ref_pt:.2f}×) вне {ref_pt:.2f}pt±{int(tol*100)}%")
            if p90 > ref_pt * main_max_mult:
                bad.append(f"стр. {pg} {name}: p90={p90:.2f}pt > {main_max_mult:.2f}× текста ({ref_pt*main_max_mult:.2f}pt)")
            if r.get("subclass") == "uline" and mx > ref_pt * (main_max_mult + 0.02):
                bad.append(f"стр. {pg} {name}: пик нажима {mx:.2f}pt > {main_max_mult:.2f}× текста ({ref_pt*main_max_mult:.2f}pt)")
        elif cls == "aux":
            lo = max(min_print_pt, ref_pt * aux_lo_mult)
            hi = ref_pt * aux_hi_mult
            if not (lo <= p50 <= hi):
                bad.append(f"стр. {pg} {name}: вспомогательный штрих {p50:.2f}pt ({p50/ref_pt:.2f}×) вне [{lo:.2f}, {hi:.2f}]pt")
        elif cls == "bold":
            if p50 > ref_pt * bold_max_mult:
                bad.append(f"стр. {pg} {name}: акцентный штрих {p50:.2f}pt > {bold_max_mult:.2f}× текста")
            if p50 < ref_pt * (1.0 - tol):
                bad.append(f"стр. {pg} {name}: акцентный штрих {p50:.2f}pt < {ref_pt*(1-tol):.2f}pt")
        elif cls == "strike":
            if p50 > ref_pt * (1.0 + tol):
                bad.append(f"стр. {pg} {name}: зачёркивание {p50:.2f}pt ({p50/ref_pt:.2f}×) > {ref_pt*(1+tol):.2f}pt")

    for jf in sorted(glob.glob(str(Path(img_dir) / "[0-9]*.json"))):
        meta = json.loads(Path(jf).read_text(encoding="utf-8"))
        pcfg = meta.get("extra", {}).get("pressure")
        if pcfg:
            if float(pcfg.get("start_boost", 0.0)) > 0.06 + 1e-6:
                bad.append(f"{meta['figure_id']}: start_boost={pcfg['start_boost']} > 0.06")
            if float(pcfg.get("end_taper", 0.0)) > 0.10 + 1e-6:
                bad.append(f"{meta['figure_id']}: end_taper={pcfg['end_taper']} > 0.10 (до 90%)")

    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D34(ctx, img_dir):
    """D34: Diagram/plot geometry & digitization fidelity (<= 1.0 pt curve error, 0 clipping, valid physics)."""
    bad = []
    img_dir = Path(img_dir)
    for jf in sorted(glob.glob(str(img_dir / "[0-9]*.json"))):
        meta = json.loads(Path(jf).read_text(encoding="utf-8"))
        fid = meta["figure_id"]
        if meta.get("physics_violations"):
            bad.append(f"{fid}: physics_violations={meta['physics_violations']}")
        w_pt = float(meta["width_px"]) / float(meta.get("scale", SCALE))
        h_pt = float(meta["height_px"]) / float(meta.get("scale", SCALE))
        for s in meta.get("strokes", []):
            for x, y in s.get("ideal_pts_pt", []):
                if x < 0 or x > w_pt + 1.0 or y < 0 or y > h_pt + 1.0:
                    bad.append(f"{fid}: штрих за границами холста ({x:.1f}, {y:.1f})")
                    break

        dig = meta.get("extra", {}).get("digitized_curves")
        if dig:
            png_path = Path(jf).with_suffix(".png")
            if not png_path.exists():
                bad.append(f"{fid}: отсутствует PNG {png_path.name}")
                continue
            arr = np.array(Image.open(png_path).convert("RGBA"))[:, :, 3] > 128
            ys_all, xs_all = np.where(arr)
            if len(xs_all) == 0:
                bad.append(f"{fid}: пустой PNG")
                continue
            sc = float(meta.get("scale", SCALE))
            for cname, pts_px in dig.items():
                devs_pt = []
                for px, py in pts_px:
                    ix, iy = int(round(px)), int(round(py))
                    y0, y1 = max(0, iy - 30), min(arr.shape[0], iy + 31)
                    x0, x1 = max(0, ix - 30), min(arr.shape[1], ix + 31)
                    py_sub, px_sub = np.where(arr[y0:y1, x0:x1])
                    if len(px_sub) == 0:
                        devs_pt.append(99.0)
                    else:
                        d_min = float(np.sqrt(((px_sub + x0 - px) ** 2 + (py_sub + y0 - py) ** 2).min())) / sc
                        devs_pt.append(d_min)
                if devs_pt and float(np.median(devs_pt)) > 1.0:
                    bad.append(f"{fid} ({cname}): отклонение кривой {np.median(devs_pt):.2f}pt > 1.0pt")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D35(ctx, img_dir):
    """D35: Diagram label & tick number legibility (>= 24pt labels, >= 20pt ticks, >= 18pt subs, 0 text overlaps)."""
    min_lbl = float(RULES_LOCK["images"]["diagram_label_min_pt"])
    min_sub = float(RULES_LOCK["images"]["diagram_sub_min_pt"])
    min_tick = float(RULES_LOCK["images"].get("diagram_tick_min_pt", 20.0))
    bad = []
    by_size = stroke_audit._match_img_meta_map(Path(img_dir))
    used = set()

    for pc in ctx["pages"]:
        for im in pc["large_imgs"]:
            w_px, h_px = int(im.get("width", 0)), int(im.get("height", 0))
            pdf_w = im["bbox"][2] - im["bbox"][0]
            if w_px <= 0 or pdf_w <= 0:
                continue
            eff_sc = w_px / pdf_w
            cands = by_size.get((w_px, h_px), [])
            matched = next((c for c in cands if c["name"] not in used), cands[0] if cands else None)
            if not matched or not matched["meta"]:
                continue
            used.add(matched["name"])
            meta = matched["meta"]
            tbs = meta.get("text_boxes", [])
            for tb in tbs:
                role = tb.get("role", "label")
                f_px = tb.get("font_px")
                if f_px is not None:
                    pt_sz = float(f_px) / eff_sc
                    if role == "tick" and pt_sz < min_tick:
                        bad.append(f"стр. {pc['page_num']} {matched['name']}: число на засечке {tb['label']!r} {pt_sz:.1f}pt < {min_tick}pt")
                    elif role == "sub" and pt_sz < min_sub:
                        bad.append(f"стр. {pc['page_num']} {matched['name']}: индекс {tb['label']!r} {pt_sz:.1f}pt < {min_sub}pt")
                    elif role not in ("tick", "sub", "annotation") and pt_sz < min_lbl:
                        bad.append(f"стр. {pc['page_num']} {matched['name']}: подпись {tb['label']!r} {pt_sz:.1f}pt < {min_lbl}pt")
            for i in range(len(tbs)):
                b1 = tbs[i]["box"]
                for j in range(i + 1, len(tbs)):
                    b2 = tbs[j]["box"]
                    if min(b1[2], b2[2]) > max(b1[0], b2[0]) + 2 and min(b1[3], b2[3]) > max(b1[1], b2[1]) + 2:
                        bad.append(f"{matched['name']}: пересечение подписей {tbs[i]['label']!r} и {tbs[j]['label']!r}")
    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def check_D36(ctx, img_dir):
    """D36: Tables & value/brace blocks (no cell clipping/overflow, >=38pt table text, natural cell alignment, StrokeEngine borders & braces)."""
    table_min_pt = float(RULES_LOCK["images"].get("table_cell_min_pt", 38.0))
    table_sub_min_pt = float(RULES_LOCK["images"].get("table_sub_min_pt", 28.8))
    min_x_std = float(RULES_LOCK.get("humanize", {}).get("table", {}).get("min_x_offset_std_px", 6.0))
    bad = []
    by_size = stroke_audit._match_img_meta_map(Path(img_dir))
    used = set()

    for pc in ctx["pages"]:
        for im in pc["large_imgs"]:
            w_px, h_px = int(im.get("width", 0)), int(im.get("height", 0))
            pdf_w = im["bbox"][2] - im["bbox"][0]
            if w_px <= 0 or pdf_w <= 0:
                continue
            eff_sc = w_px / pdf_w
            cands = by_size.get((w_px, h_px), [])
            matched = next((c for c in cands if c["name"] not in used), cands[0] if cands else None)
            if not matched or not matched["meta"]:
                continue
            used.add(matched["name"])
            meta = matched["meta"]
            extra = meta.get("extra", {})

            if extra.get("is_table"):
                if pdf_w < float(RULES_LOCK["images"]["insert_width_pt"]) * 0.98:
                    bad.append(f"стр. {pc['page_num']} {matched['name']}: таблица не на 100% ширины ({pdf_w:.1f}pt)")
                dxs = []
                for cell in extra.get("cell_checks", []):
                    cb = cell["cell_box"]
                    tb = cell["text_box"]
                    if tb[0] < cb[0] - 2 or tb[1] < cb[1] - 2 or tb[2] > cb[2] + 2 or tb[3] > cb[3] + 2:
                        bad.append(f"{matched['name']}: переполнение ячейки {cell.get('label','')!r} {tb} вне {cb}")
                    if cell.get("font_px"):
                        pt_sz = float(cell["font_px"]) / eff_sc
                        req_pt = table_sub_min_pt if cell.get("role") == "annotation" else table_min_pt
                        if pt_sz < req_pt:
                            bad.append(f"{matched['name']}: шрифт ячейки {pt_sz:.1f}pt < {req_pt}pt")
                    h_slack = (cb[2] - cb[0]) - (tb[2] - tb[0])
                    if h_slack >= 60:
                        dxs.append(float(tb[0] - cb[0]))
                if len(dxs) >= 6:
                    x_std = statistics.pstdev(dxs)
                    if x_std < min_x_std:
                        bad.append(
                            f"{matched['name']}: механическое выравнивание ячеек (std dx={x_std:.1f}px < {min_x_std}px)"
                        )
                part_idx = int(extra.get("table_part_index", 1))
                if part_idx > 1:
                    if not extra.get("repeats_header"):
                        bad.append(f"{matched['name']}: часть {part_idx} таблицы без повтора шапки")
                    if not extra.get("split_on_row_boundary"):
                        bad.append(f"{matched['name']}: разрыв таблицы не по границе строки")
                kinds = {s.get("kind") for s in meta.get("strokes", [])}
                if not (kinds & {"table_outer", "table_inner", "line"}):
                    bad.append(f"{matched['name']}: линии таблицы не через StrokeEngine")

            if extra.get("has_brace"):
                for tb in meta.get("text_boxes", []):
                    # Strip valid markup tags like {vec:...}, {sym:...}, {frac:...} before checking for literal braces
                    stripped_lbl = tb["label"]
                    for _ in range(4):
                        new_s = re.sub(r'\{(?:vec|sym|frac|sqrt|sqrtfrac|expr|box|uline|strike):[^{}]*\}', '', stripped_lbl)
                        if new_s == stripped_lbl:
                            break
                        stripped_lbl = new_s
                    if "{" in stripped_lbl or "}" in stripped_lbl:
                        bad.append(f"{matched['name']}: фигурная скобка в тексте вместо StrokeEngine ({tb['label']!r})")
                brace_strokes = [s for s in meta.get("strokes", []) if s.get("kind") in ("bracket", "curve")]
                if not brace_strokes:
                    bad.append(f"{matched['name']}: отсутствует штрих StrokeEngine для фигурной скобки")

    return ("PASS", "") if not bad else ("FAIL", "; ".join(bad))


def audit_attempt(attempt_n=5, render_dir=None):
    img_dir = IMG_ROOT / f"Conspect_IMG--attempt_{attempt_n}"
    res_dir = RESULT_DIR / f"Conspect_RESULT--attempt_{attempt_n}"
    docx_path = res_dir / f"Конспект_attempt_{attempt_n}.docx"
    pdf_path = res_dir / f"Конспект_attempt_{attempt_n}.pdf"

    doc = pymupdf.open(pdf_path)
    if render_dir:
        os.makedirs(render_dir, exist_ok=True)
        for i, page in enumerate(doc):
            page.get_pixmap(dpi=150).save(os.path.join(render_dir, f"page_{i+1}.png"))

    ctx = _extract_pdf_context(doc, img_dir)

    checks = [
        ("D01", check_D01(ctx)),
        ("D02", check_D02(ctx)),
        ("D03", check_D03(ctx)),
        ("D04", check_D04(ctx)),
        ("D05", check_D05(ctx, docx_path, img_dir)),
        ("D06", check_D06(ctx, img_dir)),
        ("D07", check_D07(ctx)),
        ("D08", check_D08(ctx)),
        ("D09", check_D09(ctx)),
        ("D10", check_D10(ctx)),
        ("D11", check_D11(ctx, img_dir)),
        ("D12", check_D12(img_dir)),
        ("D13", check_D13(docx_path)),
        ("D14", check_D14(ctx)),
        ("D15", check_D15(ctx, docx_path)),
        ("D16", check_D16(ctx, docx_path)),
        ("D17", check_D17(ctx)),
        ("D18", check_D18(img_dir)),
        ("D19", check_D19(img_dir)),
        ("D20", check_D20(docx_path, img_dir)),
        ("D21", check_D21(docx_path)),
        ("D22", check_D22(ctx, img_dir)),
        ("D23", check_D23(ctx, docx_path)),
        ("D24", check_D24(docx_path, img_dir)),
        ("D30", check_D30(ctx)),
        ("D31", check_D31(ctx, img_dir)),
        ("D32", check_D32(ctx, docx_path, img_dir)),
        ("D33", check_D33(ctx, img_dir, pdf_path=pdf_path)),
        ("D34", check_D34(ctx, img_dir)),
        ("D35", check_D35(ctx, img_dir)),
        ("D36", check_D36(ctx, img_dir)),
    ]

    passed = 0
    for code, (status, msg) in checks:
        if status == "PASS":
            passed += 1
            print(f"{code} PASS")
        else:
            print(f"{code} FAIL: {msg}")

    # Collect pages needing visual inspection by QA subagent
    strike_pages = []
    bracket_pages = []
    for pc in ctx["pages"]:
        txt = "".join(t for _, t, _ in pc["text_lines"])
        if any(s in txt for s in ("(", "[", ")")):
            bracket_pages.append(pc["page_num"])
        if pc["inline_imgs"]:
            strike_pages.append(pc["page_num"])

    print(f"\nТаблица расстояний до нижнего края и заполнения страниц (attempt_{attempt_n}):")
    p_h = float(RULES_LOCK["page"]["height_pt"])
    top_m = float(RULES_LOCK["page"]["top_margin_pt"])
    bot_min_pt = float(RULES_LOCK["page"]["bottom_margin_min_mm"]) / 25.4 * 72.0
    usable_h = p_h - top_m - bot_min_pt
    for pc in ctx["pages"]:
        all_b = pc["all_bboxes"] + [l[0] for l in pc["text_lines"]]
        min_y = min(b[1] for b in all_b) if all_b else 0.0
        max_y = max(b[3] for b in all_b) if all_b else 0.0
        bot_mm = (p_h - max_y) / 72.0 * 25.4
        fill = (max_y - min_y) / usable_h if all_b else 0.0
        tbl_v = int(pc.get("table_visual_lines", 0))
        ln_str = f"{len(pc['visual_lines'])}" if not tbl_v else f"{len(pc['visual_lines'])}(+tbl={tbl_v})"
        print(f"  стр. {pc['page_num']:2d} | max_y={max_y:5.1f} pt | bot_margin={bot_mm:5.1f} mm | fill={fill:.2f} | lines={ln_str}")

    print(f"\nРучная проверка (визуальная инспекция QA-субагентом):")
    print(f"  - D12 (читаемость зачёркнутых слов): стр. 1, 7 (или страницы с trace_strike_*.png)")
    print(f"  - D14 (отчётливость глифов α, n, ρ, ν): стр. {sorted(set(p['page_num'] for p in ctx['pages']))}")
    print(f"  - D22 (стилевой стык скобок и радикалов с текстом): стр. {bracket_pages}")
    print(f"  - D30 (плавающий левый край строк внутри абзаца): стр. {sorted(set(p['page_num'] for p in ctx['pages']))}")

    if passed == len(checks):
        print(f"\nALL PASS: {passed}/{len(checks)}")
        return 0
    else:
        print(f"\nAUDIT FAILED: {passed}/{len(checks)} passed")
        return 1


if __name__ == "__main__":
    n = int(os.environ.get("ATTEMPT_N", 5))
    rdir = sys.argv[1] if len(sys.argv) > 1 else None
    sys.exit(audit_attempt(n, render_dir=rdir))
