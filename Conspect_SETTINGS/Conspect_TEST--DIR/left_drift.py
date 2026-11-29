import glob
import json
import os
import random
import re
from dataclasses import dataclass
from pathlib import Path
import pymupdf
from docx.enum.text import WD_ALIGN_PARAGRAPH

import qa_audit
from conspect_engine import (
    CORE_DOCX,
    HUMANIZE,
    HUMANIZE_LEVEL,
    LEFT_DRIFT,
    DocxConspectBuilder,
    PdfConverter,
    TextPostProcessor,
    make_seed,
    split_balanced_tokens,
)
from stroke_engine import RULES_LOCK

PT_TO_MM = 25.4 / 72.0
MM_TO_PT = 72.0 / 25.4
MM_TO_TWIPS = 56.692913


@dataclass
class ParaSpec:
    raw_text: str
    is_heading: bool = False
    align: int = WD_ALIGN_PARAGRAPH.LEFT
    apply_jitter: bool = True
    space_before: int = 40
    space_after: int = 40
    keep_next: bool = False
    keep_lines: bool = False
    page_break_before: bool = False
    indent_mm: float = 0.0
    image_path: str = None
    width_inches: float = None


def _clean_pdf_text(s: str) -> str:
    return s.replace("[IMG]", "").replace(" ", "").replace("\u00A0", "")


def _clean_markup_text(raw_text: str) -> str:
    formatted = TextPostProcessor.format_punctuation(raw_text)
    toks = split_balanced_tokens(formatted)
    out = []
    for tok in toks:
        if tok.startswith("{") and tok.endswith("}"):
            continue
        sub = tok.replace("«e^-»", "")
        sub = re.sub(r'(?<![A-Za-zА-Яа-яёЁ_])n(?![A-Za-zА-Яа-яёЁ0-9])', '', sub)
        sub = sub.replace("α", "").replace("ρ", "")
        sub = sub.replace("_", "").replace("^", "").replace("{", "").replace("}", "")
        sub = sub.replace(" ", "").replace("\u00A0", "")
        out.append(sub)
    return "".join(out)


def map_specs_to_baseline_lines(specs, all_lines):
    """Maps each ParaSpec sequentially to its exact slice of PDF visual lines."""
    mapped = []
    idx = 0
    n_lines = len(all_lines)
    for sp_idx, sp in enumerate(specs):
        if getattr(sp, "image_path", None):
            mapped.append([])
            continue
        if idx >= n_lines:
            raise RuntimeError(f"Ran out of PDF lines mapping spec {sp_idx}: {sp.raw_text[:30]!r}")
        expected = _clean_markup_text(sp.raw_text)
        if not expected:
            # Pure PNG / formula line
            mapped.append([all_lines[idx]])
            idx += 1
            continue

        group = []
        acc = ""
        while idx < n_lines:
            ln = all_lines[idx]
            group.append(ln)
            idx += 1
            part = _clean_pdf_text(ln["text"])
            # Strip trailing soft-inserted hyphenation if next chars don't start with '-'
            if part.endswith("-") and len(acc) + len(part) - 1 < len(expected):
                cand_no_hyph = acc + part[:-1]
                cand_with_hyph = acc + part
                if expected.startswith(cand_with_hyph):
                    acc = cand_with_hyph
                elif expected.startswith(cand_no_hyph):
                    acc = cand_no_hyph
                else:
                    acc = cand_no_hyph
            else:
                acc += part
            if acc == expected or len(acc) >= len(expected):
                break
        if acc != expected:
            raise RuntimeError(
                f"Baseline line alignment mismatch at spec {sp_idx} ({sp.raw_text[:35]!r}): "
                f"got {acc!r} vs expected {expected!r}"
            )
        mapped.append(group)
    if idx != n_lines:
        raise RuntimeError(f"Unconsumed PDF lines after mapping: {idx} != {n_lines}")
    return mapped


def _tokenize_markup_chunks(raw_text: str):
    """Breaks formatted raw_text into atomic pieces keeping {...} tags intact and words splittable."""
    formatted = TextPostProcessor.format_punctuation(raw_text)
    raw_toks = split_balanced_tokens(formatted)
    pieces = []
    for tok in raw_toks:
        if tok.startswith("{") and tok.endswith("}"):
            pieces.append({"raw": tok, "vis": "", "is_space": False, "is_tag": True})
        else:
            for part in re.split(r'( |\u00A0)', tok):
                if not part:
                    continue
                if part in (" ", "\u00A0"):
                    pieces.append({"raw": part, "vis": "", "is_space": True, "is_tag": False})
                else:
                    vis = _clean_markup_text(part)
                    pieces.append({"raw": part, "vis": vis, "is_space": False, "is_tag": False})
    return pieces


def split_markup_by_baseline_lines(raw_text: str, pdf_lines: list) -> list:
    """Splits a multi-line paragraph's markup at exact baseline PDF line breaks & auto-hyphens."""
    if len(pdf_lines) <= 1:
        return [raw_text]

    pieces = _tokenize_markup_chunks(raw_text)
    out_lines = []
    p_idx = 0
    n_p = len(pieces)

    for l_idx, ln in enumerate(pdf_lines):
        if l_idx == len(pdf_lines) - 1:
            rem = "".join(pc["raw"] for pc in pieces[p_idx:]).lstrip(" \u00A0")
            out_lines.append(rem)
            break

        target = _clean_pdf_text(ln["text"])
        cur_raw = []
        acc = ""
        # Consume leading spaces (skip)
        while p_idx < n_p and pieces[p_idx]["is_space"]:
            p_idx += 1

        while p_idx < n_p:
            pc = pieces[p_idx]
            if pc["is_space"]:
                # Tentatively include space only if more visible content is needed on this line
                if len(acc) < len(target) and not (target.endswith("-") and acc == target[:-1]):
                    cur_raw.append(pc["raw"])
                    p_idx += 1
                    continue
                # Check if next piece is a tag attached to this line (before line break)
                if p_idx + 1 < n_p and pieces[p_idx + 1]["is_tag"] and ln["has_img"]:
                    # Peek whether subsequent visible piece belongs on next line
                    next_vis = ""
                    k = p_idx + 1
                    while k < n_p and (pieces[k]["is_tag"] or pieces[k]["is_space"]):
                        k += 1
                    if k < n_p:
                        next_vis = pieces[k]["vis"]
                    if not next_vis or (acc + next_vis) not in target:
                        pass
                p_idx += 1
                break

            if pc["is_tag"]:
                cur_raw.append(pc["raw"])
                p_idx += 1
                continue

            vis = pc["vis"]
            if len(acc) + len(vis) <= len(target) and target[len(acc):len(acc) + len(vis)] == vis:
                cur_raw.append(pc["raw"])
                acc += vis
                p_idx += 1
                if acc == target:
                    # Also consume any trailing inline tag on this line (if next is space or end)
                    while p_idx < n_p and pieces[p_idx]["is_tag"]:
                        cur_raw.append(pieces[p_idx]["raw"])
                        p_idx += 1
                    break
                continue

            # Check if Pages inserted an automatic hyphen inside pc["raw"]
            if target.endswith("-") and len(acc) < len(target) - 1:
                need = target[len(acc):-1]
                if vis.startswith(need) and "_" not in pc["raw"] and "^" not in pc["raw"]:
                    cut = len(need)
                    left_word = pc["raw"][:cut] + "-"
                    right_word = pc["raw"][cut:]
                    cur_raw.append(left_word)
                    pieces[p_idx] = {
                        "raw": right_word,
                        "vis": vis[cut:],
                        "is_space": False,
                        "is_tag": False,
                    }
                    acc = target
                    break

            # Fallback: stop before this piece
            break

        line_str = "".join(cur_raw).strip(" \u00A0")
        out_lines.append(line_str)

    return out_lines


def _clean_generated_pngs(img_dir: Path):
    for pat in ("formula_*.png", "trace_*.png"):
        for fp in glob.glob(str(img_dir / pat)):
            os.remove(fp)


def _compute_page_fills(ctx):
    p_cfg = RULES_LOCK["page"]
    p_h = float(p_cfg["height_pt"])
    top_m = float(p_cfg["top_margin_pt"])
    bot_min_pt = float(p_cfg["bottom_margin_min_mm"]) * MM_TO_PT
    usable_h = p_h - top_m - bot_min_pt
    fills = []
    bot_mms = []
    for pc in ctx["pages"]:
        all_b = pc["all_bboxes"] + [l[0] for l in pc["text_lines"]]
        if not all_b:
            fills.append(0.0)
            bot_mms.append(p_h * PT_TO_MM)
            continue
        min_y = min(b[1] for b in all_b)
        max_y = max(b[3] for b in all_b)
        fills.append((max_y - min_y) / usable_h)
        bot_mms.append((p_h - max_y) * PT_TO_MM)
    return fills, bot_mms


def _compute_max_keepnext_chain(docx_path: Path) -> int:
    import xml.etree.ElementTree as ET
    import zipfile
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
    return max_chain


def _generate_drift_offsets(specs, mapped_lines, baseline_pages_by_line, baseline_left_pts_per_para, humanize_level):
    """Generates smooth per-line left offsets (mm) satisfying slack, neighbor, page-range, and D30 constraints."""
    ld = LEFT_DRIFT
    p_cfg = RULES_LOCK["page"]
    right_bound_pt = float(p_cfg["width_pt"]) - float(p_cfg["pgMar"]["right"]) / 20.0
    floor_pt = float(p_cfg["left_margin_floor_pt"])
    right_safety_mm = float(ld["right_safety_mm"])

    lvl_scale = (humanize_level / 0.6) if humanize_level > 0 else 0.0
    eff_max = float(ld["max_offset_mm"]) * lvl_scale
    mu_lo, mu_hi = [float(v) * lvl_scale for v in ld["mu_range_mm"]]
    k_rev = float(ld["reversion_k"])
    sigma = float(ld["sigma_mm"]) * lvl_scale
    white = float(ld["white_mm"]) * lvl_scale
    # Reserve 0.30 mm buffer for BOCHKAS first-glyph ink side-bearing variance
    neighbor_max = float(ld["neighbor_delta_max_mm"]) - 0.30
    page_range_max = float(ld["page_range_max_mm"]) - 0.35

    line_page_map = {}
    for pnum, lns in baseline_pages_by_line.items():
        for ln in lns:
            line_page_map[id(ln)] = pnum

    # Precompute per-line caps and LSBs, then propagate caps backward per page so
    # a short line never drifts farther right than the next wider line can reach.
    cap_by_key = {}
    lsb_by_key = {}
    page_line_keys = {}
    for p_idx, (sp, lns, b_left_pts) in enumerate(zip(specs, mapped_lines, baseline_left_pts_per_para)):
        if getattr(sp, "image_path", None) or not lns:
            continue
        if sp.align == WD_ALIGN_PARAGRAPH.CENTER or not sp.apply_jitter or humanize_level <= 0:
            continue
        for i_ln, (ln, b_lpt) in enumerate(zip(lns, b_left_pts)):
            span_from_left_pt = max(0.0, ln["bbox"][2] - (floor_pt + b_lpt))
            slack_mm = (right_bound_pt - (floor_pt + span_from_left_pt)) * PT_TO_MM - right_safety_mm
            if slack_mm <= 0.0:
                cap = 0.0
            elif slack_mm < 0.3:
                cap = slack_mm
            else:
                cap = min(eff_max, slack_mm)
            lsb_mm = (ln["bbox"][0] - (floor_pt + b_lpt)) * PT_TO_MM
            key = (p_idx, i_ln)
            cap_by_key[key] = cap
            lsb_by_key[key] = lsb_mm
            pnum = line_page_map[id(ln)]
            page_line_keys.setdefault(pnum, []).append(key)

    for pnum, seq in page_line_keys.items():
        for k in range(len(seq) - 2, -1, -1):
            pk_cur = seq[k]
            pk_nxt = seq[k + 1]
            nxt_max_ink = cap_by_key[pk_nxt] + lsb_by_key[pk_nxt]
            allowed_cur_off = nxt_max_ink + neighbor_max - lsb_by_key[pk_cur]
            cap_by_key[pk_cur] = max(0.0, min(cap_by_key[pk_cur], allowed_cur_off))

    para_offsets = []
    para_caps = []
    prev_mu = None
    prev_page_ink_x0 = None
    prev_pnum = None
    page_ink_vals = {}

    for p_idx, (sp, lns, b_left_pts) in enumerate(zip(specs, mapped_lines, baseline_left_pts_per_para)):
        if getattr(sp, "image_path", None) or not lns:
            para_offsets.append([])
            para_caps.append([])
            continue
        if sp.align == WD_ALIGN_PARAGRAPH.CENTER or not sp.apply_jitter or humanize_level <= 0:
            para_offsets.append([None] * len(lns))
            para_caps.append([0.0] * len(lns))
            continue

        pnum0 = line_page_map[id(lns[0])]
        mu_rng = random.Random(make_seed("leftdrift_mu", pnum0, p_idx))
        mu = mu_rng.uniform(mu_lo, mu_hi)
        if prev_mu is not None and abs(mu - prev_mu) < 0.35 and (mu_hi - mu_lo) > 0.8:
            mu = mu_hi - (mu - mu_lo)
        prev_mu = mu

        caps = [cap_by_key[(p_idx, i_ln)] for i_ln in range(len(lns))]
        lsbs_mm = [lsb_by_key[(p_idx, i_ln)] for i_ln in range(len(lns))]

        best_offs = None
        best_inks = None
        for salt in range(10):
            cand_offs = []
            cand_inks = []
            cur_prev_ink = prev_page_ink_x0
            cur_prev_pnum = prev_pnum
            cur_pv = {k: list(v) for k, v in page_ink_vals.items()}
            for i_ln, ln in enumerate(lns):
                pnum = line_page_map[id(ln)]
                if cur_prev_pnum != pnum:
                    cur_prev_ink = None
                    cur_prev_pnum = pnum
                cap = caps[i_ln]
                lsb = lsbs_mm[i_ln]
                rng = random.Random(make_seed("leftdrift", pnum, p_idx, i_ln) if salt == 0 else make_seed("leftdrift", pnum, p_idx, i_ln, salt))
                if i_ln == 0:
                    raw = mu + rng.gauss(0.0, sigma * 0.75) + rng.uniform(-white, white) + sp.indent_mm
                else:
                    prev_in_p = cand_offs[-1]
                    raw = prev_in_p + k_rev * (mu - prev_in_p) + rng.gauss(0.0, sigma) + rng.uniform(-white, white)

                val = max(0.0, min(cap, raw))
                if cur_prev_ink is not None:
                    # Constrain predicted ink x0 = val + lsb relative to previous line's ink x0
                    lo_nb = cur_prev_ink - neighbor_max - lsb
                    hi_nb = cur_prev_ink + neighbor_max - lsb
                    val = max(max(0.0, lo_nb), min(cap, hi_nb, val)) if max(0.0, lo_nb) <= min(cap, hi_nb) else max(0.0, min(cap, val))
                p_list = cur_pv.setdefault(pnum, [])
                if p_list:
                    lo_pg = max(0.0, max(p_list) - page_range_max - lsb)
                    hi_pg = min(cap, min(p_list) + page_range_max - lsb)
                    if lo_pg <= hi_pg:
                        val = max(lo_pg, min(hi_pg, val))
                val = max(0.0, min(cap, val))
                ink_x0 = val + lsb
                cand_offs.append(val)
                cand_inks.append(ink_x0)
                p_list.append(ink_x0)
                cur_prev_ink = ink_x0

            best_offs = cand_offs
            best_inks = cand_inks
            if len(lns) < 3 or min(caps) < 1.2:
                break
            import numpy as np
            st = float(np.std(cand_inks))
            spn = float(max(cand_inks) - min(cand_inks))
            if 0.50 <= st <= 1.35 and spn >= 1.20:
                break

        para_offsets.append(best_offs)
        para_caps.append(caps)
        for i_ln, ln in enumerate(lns):
            pnum = line_page_map[id(ln)]
            page_ink_vals.setdefault(pnum, []).append(best_inks[i_ln])
            prev_page_ink_x0 = best_inks[i_ln]
            prev_pnum = pnum

    return para_offsets, para_caps


def _build_method_a_doc(
    specs,
    split_lines,
    para_offsets,
    para_caps,
    docx_out: Path,
    pdf_out: Path,
    img_dir: Path,
    attempt_n: int,
):
    _clean_generated_pngs(img_dir)
    builder = DocxConspectBuilder(str(CORE_DOCX), attempt_n=attempt_n)
    prev_twips = None

    for sp_idx, (sp, lines_txt, offs, caps) in enumerate(zip(specs, split_lines, para_offsets, para_caps)):
        if getattr(sp, "image_path", None):
            p_img = builder.add_image(sp.image_path, width_inches=sp.width_inches, keep_next=sp.keep_next)
            if sp.page_break_before:
                from docx.oxml import parse_xml
                from docx.oxml.ns import nsdecls
                p_img._element.get_or_add_pPr().append(parse_xml(f'<w:pageBreakBefore {nsdecls("w")}/>'))
            continue
        has_math = any(t in sp.raw_text for t in ("{frac:", "{sqrt:", "{sqrtfrac:", "{expr:", "{box:"))
        base_line_sp = int(HUMANIZE["text"]["formula_line_spacing"]) if has_math else 192
        n_l = len(lines_txt)
        for i_ln, ltxt in enumerate(lines_txt):
            sb = sp.space_before if i_ln == 0 else 0
            sa = sp.space_after if i_ln == n_l - 1 else 0
            kn = sp.keep_next if i_ln == n_l - 1 else False
            kl = True if (sp.keep_lines or n_l > 1) else False
            pb = sp.page_break_before if i_ln == 0 else False

            if offs[i_ln] is None:
                ov_tw = None
            else:
                ov_tw = max(0, int(round(offs[i_ln] * MM_TO_TWIPS)))
                cap_tw = max(0, int(round(caps[i_ln] * MM_TO_TWIPS)))
                if prev_twips is not None and ov_tw == prev_twips:
                    if ov_tw + 3 <= cap_tw:
                        ov_tw += 3
                    elif ov_tw >= 3:
                        ov_tw -= 3
                prev_twips = ov_tw

            builder.add_paragraph(
                ltxt,
                is_heading=sp.is_heading,
                align=sp.align,
                apply_jitter=sp.apply_jitter,
                space_before=sb,
                space_after=sa,
                keep_next=kn,
                keep_lines=kl,
                page_break_before=pb,
                override_left_twips=ov_tw,
                override_line_spacing=base_line_sp if n_l > 1 else None,
            )

    builder.save(docx_out)
    PdfConverter.docx_to_pdf(docx_out, pdf_out)


def run_left_drift_pipeline(specs, attempt_n: int, docx_out: Path, pdf_out: Path, img_dir: Path, baseline_dir: Path):
    """
    Two-phase Method-A left-drift build:
      1. Builds baseline (no per-line drift) & records exact line breaks, slack, fills, D30 baseline failure.
      2. Generates Ornstein-Uhlenbeck per-line left offsets, builds Method-A DOCX/PDF, verifies layout & D30-D32,
         and executes up to max_iterations=3 reduction/rollback if any paragraph disturbs layout.
    """
    baseline_dir.mkdir(parents=True, exist_ok=True)
    b_docx = baseline_dir / f"Конспект_attempt_{attempt_n}_baseline.docx"
    b_pdf = baseline_dir / f"Конспект_attempt_{attempt_n}_baseline.pdf"

    # 1. Build baseline (use gentle temporary right wrap reserve ~155 twips = 7.75 pt so wrapped prose keeps >= 1.5 mm right slack)
    _clean_generated_pngs(img_dir)
    b_builder = DocxConspectBuilder(str(CORE_DOCX), attempt_n=attempt_n)
    b_left_twips_by_para = []
    for sp in specs:
        if getattr(sp, "image_path", None):
            p_el = b_builder.add_image(sp.image_path, width_inches=sp.width_inches, keep_next=sp.keep_next)
            if sp.page_break_before:
                from docx.oxml import parse_xml
                from docx.oxml.ns import nsdecls
                p_el._element.get_or_add_pPr().append(parse_xml(f'<w:pageBreakBefore {nsdecls("w")}/>'))
            b_left_twips_by_para.append((0, 0))
            continue
        p_el = b_builder.add_paragraph(
            sp.raw_text,
            is_heading=sp.is_heading,
            align=sp.align,
            apply_jitter=sp.apply_jitter,
            space_before=sp.space_before,
            space_after=sp.space_after,
            keep_next=sp.keep_next,
            keep_lines=sp.keep_lines,
            page_break_before=sp.page_break_before,
            override_right_twips=155,
        )
        pPr = p_el._element.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}pPr")
        ind_el = pPr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}ind") if pPr is not None else None
        l_tw = int(ind_el.attrib.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}left", "0")) if ind_el is not None else 0
        f_tw = int(ind_el.attrib.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}firstLine", "0")) if ind_el is not None else 0
        b_left_twips_by_para.append((l_tw, f_tw))
    b_builder.save(b_docx)
    PdfConverter.docx_to_pdf(b_docx, b_pdf)

    b_doc = pymupdf.open(b_pdf)
    try:
        b_ctx = qa_audit._extract_pdf_context(b_doc, img_dir)
        b_d30_status, b_d30_msg = qa_audit.check_D30(b_ctx)
        b_d30_metrics = qa_audit.compute_d30_metrics(b_ctx)
        b_fills, b_bots = _compute_page_fills(b_ctx)
    finally:
        b_doc.close()
    b_max_kn = _compute_max_keepnext_chain(b_docx)

    b_all_lines = [ln for pc in b_ctx["pages"] for ln in pc["all_lines"]]
    b_pages_by_line = {pc["page_num"]: pc["all_lines"] for pc in b_ctx["pages"]}
    mapped_lines = map_specs_to_baseline_lines(specs, b_all_lines)
    split_lines = [
        [] if getattr(sp, "image_path", None) else split_markup_by_baseline_lines(sp.raw_text, lns)
        for sp, lns in zip(specs, mapped_lines)
    ]

    text_mapped = [(sp, lns) for sp, lns in zip(specs, mapped_lines) if not getattr(sp, "image_path", None)]
    baseline_para_counts = [len(lns) for _, lns in text_mapped]
    baseline_short_tails = []
    baseline_tail_wc = []
    for p_i, (_, lns) in enumerate(text_mapped):
        words = [w for w in lns[-1]["text"].split() if w != "[IMG]"]
        baseline_tail_wc.append(len(words))
        if len(words) <= 2:
            baseline_short_tails.append(p_i)

    # Save baseline metadata for D31/D32 comparison
    meta_path = img_dir / "left_drift_meta.json"
    base_meta = {
        "method": "Method A (per-line <w:p> with baseline-locked line breaks and w:ind left)",
        "baseline_page_count": len(b_ctx["pages"]),
        "baseline_total_lines": len(b_all_lines),
        "baseline_fills": [round(f, 4) for f in b_fills],
        "baseline_bot_margins_mm": [round(b, 2) for b in b_bots],
        "baseline_para_line_counts": baseline_para_counts,
        "baseline_short_tails": baseline_short_tails,
        "baseline_tail_word_counts": baseline_tail_wc,
        "baseline_max_keepnext_chain": b_max_kn,
        "baseline_d30": {"status": b_d30_status, "msg": b_d30_msg, "metrics": b_d30_metrics},
    }
    meta_path.write_text(json.dumps(base_meta, ensure_ascii=False, indent=2), encoding="utf-8")

    # Save baseline paragraph left indents for possible rollback
    baseline_offsets = []
    baseline_left_pts_per_para = []
    for sp, lns, (l_tw, f_tw) in zip(specs, mapped_lines, b_left_twips_by_para):
        if getattr(sp, "image_path", None):
            baseline_left_pts_per_para.append([])
            baseline_offsets.append([])
            continue
        l_pts = []
        for idx_l, _ in enumerate(lns):
            tw = (l_tw + f_tw) if idx_l == 0 else l_tw
            l_pts.append(tw / 20.0)
        baseline_left_pts_per_para.append(l_pts)
        baseline_offsets.append([
            None if ln["is_centered"] else max(0.0, l_pt * PT_TO_MM)
            for ln, l_pt in zip(lns, l_pts)
        ])

    para_offsets, para_caps = _generate_drift_offsets(
        specs, mapped_lines, b_pages_by_line, baseline_left_pts_per_para, HUMANIZE_LEVEL
    )

    max_iters = int(LEFT_DRIFT["max_iterations"])
    fill_tol = float(RULES_LOCK["qa"]["left_drift_fill_delta_max"])
    right_bound_pt = float(RULES_LOCK["page"]["width_pt"]) - float(RULES_LOCK["page"]["pgMar"]["right"]) / 20.0
    max_x1_allowed = right_bound_pt - float(LEFT_DRIFT["right_safety_mm"]) * MM_TO_PT

    adjusted_log = []
    reverted_log = []

    for it in range(max_iters + 1):
        _build_method_a_doc(specs, split_lines, para_offsets, para_caps, docx_out, pdf_out, img_dir, attempt_n)
        d_doc = pymupdf.open(pdf_out)
        try:
            d_ctx = qa_audit._extract_pdf_context(d_doc, img_dir)
            d_fills, _ = _compute_page_fills(d_ctx)
            d_all_lines = [ln for pc in d_ctx["pages"] for ln in pc["all_lines"]]
            d31_st, d31_msg = qa_audit.check_D31(d_ctx, img_dir)
            d32_st, d32_msg = qa_audit.check_D32(d_ctx, docx_out, img_dir)
        finally:
            d_doc.close()

        bad_paras = set()
        # Check line count mismatch per paragraph or right overflow
        if len(d_ctx["pages"]) != len(b_ctx["pages"]) or len(d_all_lines) != len(b_all_lines):
            # Re-map by paragraph texts to identify which paragraphs grew
            try:
                cur_mapped = map_specs_to_baseline_lines(specs, d_all_lines)
                for p_i, (b_lns, c_lns) in enumerate(zip(mapped_lines, cur_mapped)):
                    if len(b_lns) != len(c_lns):
                        bad_paras.add((p_i, f"line_count {len(c_lns)} != {len(b_lns)}"))
            except Exception:
                for p_i in range(len(specs)):
                    if any(o is not None for o in para_offsets[p_i]):
                        bad_paras.add((p_i, "global page/line mismatch"))

        # Check right overflow line-by-line when counts match
        if len(d_all_lines) == len(b_all_lines):
            cur_idx = 0
            for p_i, sp in enumerate(specs):
                if getattr(sp, "image_path", None):
                    continue
                cnt = len(mapped_lines[p_i])
                for j_ln in range(cnt):
                    ln = d_all_lines[cur_idx]
                    cur_idx += 1
                    if ln["bbox"][2] > max_x1_allowed + 0.05:
                        bad_paras.add((p_i, f"x1={ln['bbox'][2]:.1f}pt > {max_x1_allowed:.1f}pt"))
                        if para_offsets[p_i][j_ln] is not None:
                            para_offsets[p_i][j_ln] = 0.0

        # Check fill ratio drift > 0.02
        for pg_i, (bf, df) in enumerate(zip(b_fills, d_fills)):
            if abs(df - bf) > fill_tol + 1e-4:
                # Find paragraphs landing on page pg_i + 1
                bad_paras.add((max(0, len(specs) - 1), f"page {pg_i+1} fill delta {abs(df - bf):.3f}"))

        if not bad_paras and d31_st == "PASS" and d32_st == "PASS":
            break

        if it == max_iters:
            for p_i, reason in sorted(bad_paras):
                para_offsets[p_i] = baseline_offsets[p_i]
                reverted_log.append({"para_idx": p_i, "reason": reason, "text": specs[p_i].raw_text[:40]})
            _build_method_a_doc(specs, split_lines, para_offsets, para_caps, docx_out, pdf_out, img_dir, attempt_n)
            break

        for p_i, reason in sorted(bad_paras):
            adjusted_log.append({"iter": it + 1, "para_idx": p_i, "reason": reason, "text": specs[p_i].raw_text[:40]})
            para_offsets[p_i] = [None if o is None else o * 0.5 for o in para_offsets[p_i]]

    # Final D30-D32 metrics for metadata
    f_doc = pymupdf.open(pdf_out)
    try:
        f_ctx = qa_audit._extract_pdf_context(f_doc, img_dir)
        base_meta["drifted_d30_metrics"] = qa_audit.compute_d30_metrics(f_ctx)
    finally:
        f_doc.close()
    base_meta["adjusted_paragraphs"] = adjusted_log
    base_meta["reverted_paragraphs"] = reverted_log
    base_meta["per_para_offsets_mm"] = [
        [None if v is None else round(v, 3) for v in offs] for offs in para_offsets
    ]
    meta_path.write_text(json.dumps(base_meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return base_meta
