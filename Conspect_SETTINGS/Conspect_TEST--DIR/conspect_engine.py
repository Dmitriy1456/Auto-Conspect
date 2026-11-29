import os
import re
import glob
import json
import math
import time
import shutil
import random
import hashlib
import subprocess
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import docx
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH
import pymupdf

from stroke_engine import (
    RULES_LOCK,
    STROKE_AUX,
    STROKE_AUX_MIN,
    STROKE_MAIN,
    STROKE_MAIN_PT,
    STROKE_MIN,
    USER_SETTINGS,
    StrokeEngine,
    enforce_monochrome_black as _se_enforce_monochrome_black,
    make_seed as _se_make_seed,
)

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent.parent
SETTINGS_DIR = WORKSPACE_ROOT / "Conspect_SETTINGS"
REFERENCES_DIR = WORKSPACE_ROOT / "Conspect_REFERENCES"
RESULT_DIR = WORKSPACE_ROOT / "Conspect_RESULT"
CORE_DOCX = SETTINGS_DIR / "Conspect_CORE" / "CORE.docx"
FONT_PATH = SETTINGS_DIR / "Conspect_FONT" / "BOCHKAS.ttf"
IMG_ROOT = SETTINGS_DIR / "Conspect_IMG"
OUTDATED_ROOT = SETTINGS_DIR / "Conspect_OUTDATED_REFERENCES"
SYMBOL_BANK = SETTINGS_DIR / "Conspect_SYMBOL_BANK"

INK_COLOR = tuple(RULES_LOCK["typography"]["ink_rgba"])
BOCHKAS_STROKE_PT = float(RULES_LOCK["typography"]["bochkas_stroke_pt"])
BOCHKAS_Y_MID_PT = float(RULES_LOCK["typography"]["bochkas_y_mid_pt"])
LEFT_DRIFT = RULES_LOCK["left_drift"]

# Global humanization intensity: 0.0 (deterministic/clean) .. 1.0 (maximum), default from USER_SETTINGS / rules_lock.json
HUMANIZE_LEVEL = max(
    0.0,
    min(1.0, float(os.environ.get("HUMANIZE_LEVEL", USER_SETTINGS.get("HUMANIZE_LEVEL", RULES_LOCK["humanize_level_default"])))),
)

HUMANIZE = {
    "base_seed": int(RULES_LOCK["base_seed"]),
    **RULES_LOCK["humanize"],
}


def make_seed(*parts):
    key = ":".join(str(p) for p in parts)
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") ^ HUMANIZE["base_seed"]


def enforce_monochrome_black(img):
    """Forces RGB=(0,0,0) on every pixel while preserving the anti-aliased alpha channel."""
    arr = np.array(img.convert("RGBA"))
    arr[:, :, 0] = 0
    arr[:, :, 1] = 0
    arr[:, :, 2] = 0
    return Image.fromarray(arr, mode="RGBA")


def split_balanced_tokens(text):
    """Splits text into normal strings and top-level balanced {...} math/trace tags."""
    out = []
    i = 0
    n = len(text)
    buf = []
    prefixes = ("{frac:", "{sqrt:", "{sqrtfrac:", "{sym:", "{vec:", "{expr:", "{box:", "{uline:", "{strike:")
    while i < n:
        if text[i] == "{" and any(text.startswith(pfx, i) for pfx in prefixes):
            if buf:
                out.append("".join(buf))
                buf = []
            depth = 0
            start = i
            while i < n:
                if text[i] == "{":
                    depth += 1
                elif text[i] == "}":
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
                i += 1
            out.append(text[start:i])
        else:
            buf.append(text[i])
            i += 1
    if buf:
        out.append("".join(buf))
    return out


class RunManager:
    @staticmethod
    def get_current_attempt_number():
        patterns = [
            RESULT_DIR / "Conspect_RESULT--attempt_*",
            IMG_ROOT / "Conspect_IMG--attempt_*",
            OUTDATED_ROOT / "Conspect_OUTDATED_REFERENCES--attempt_*"
        ]
        numbers = []
        for p in patterns:
            for d in glob.glob(str(p)):
                m = re.search(r"attempt_(\d+)", os.path.basename(d))
                if m:
                    numbers.append(int(m.group(1)))

        if not numbers:
            return 1

        max_n = max(numbers)
        result_dir = RESULT_DIR / f"Conspect_RESULT--attempt_{max_n}"
        has_results = False
        if result_dir.exists():
            files = [f for f in os.listdir(result_dir) if not f.startswith('.')]
            if any(f.endswith('.docx') or f.endswith('.pdf') for f in files):
                has_results = True

        if has_results:
            return max_n + 1
        return max_n

    @staticmethod
    def prepare_directories(attempt_n):
        res_dir = RESULT_DIR / f"Conspect_RESULT--attempt_{attempt_n}"
        img_dir = IMG_ROOT / f"Conspect_IMG--attempt_{attempt_n}"
        res_dir.mkdir(parents=True, exist_ok=True)
        img_dir.mkdir(parents=True, exist_ok=True)
        return res_dir, img_dir

    @staticmethod
    def archive_references(attempt_n):
        outdated_dir = OUTDATED_ROOT / f"Conspect_OUTDATED_REFERENCES--attempt_{attempt_n}"
        outdated_dir.mkdir(parents=True, exist_ok=True)
        files = [f for f in os.listdir(REFERENCES_DIR) if not f.startswith('.')]
        moved_count = 0
        for f in files:
            src = REFERENCES_DIR / f
            dst = outdated_dir / f
            shutil.move(str(src), str(dst))
            moved_count += 1
        print(f"Archived {moved_count} reference files to {outdated_dir}")
        return moved_count


class TextPostProcessor:
    @staticmethod
    def format_punctuation(text):
        """Cleanly normalizes punctuation spacing without breaking math division '| :' or initials 'Г.К.'."""
        if not text:
            return ""
        text = text.replace("\u2212", "-").replace("\u03bc", "\u00b5")

        parts = split_balanced_tokens(text)
        tokens = []
        masked = []
        for part in parts:
            if part.startswith("{") and part.endswith("}"):
                idx = len(tokens)
                tokens.append(part)
                masked.append(f"__MATH_TOKEN_{idx}__")
            else:
                masked.append(part)
        work = "".join(masked)

        # Protect mathematical division operator '| :' (e.g. '| : m', '| : (m · l)', '| : J')
        work = re.sub(r'\|\s*:', '__PIPE_DIV__', work)
        # Protect compact initialisms like '(Г.К.)'
        work = work.replace('Г.К.', '__GK_ABBR__')

        # Normalize whitespace before punctuation marks (never add spaces before , . ; :)
        work = re.sub(r'[ \t]*\.{3,}[ \t]*', '... ', work)
        # Preserve decimal commas like 2,43 without inserting a space after comma
        work = re.sub(r'[ \t]+,(?=\d)', ',', work)
        work = re.sub(r'[ \t]*,(?!\d)[ \t]*', ', ', work)
        # Preserve hyphenated abbreviations like покоящ.-ся and punctuation after period like взаимодей., or интерф.»
        work = re.sub(r'(?<!\.)[ \t]*\.[ \t]*(?![\.\-,;:?!\)\]»"\'])', '. ', work)
        work = re.sub(r'[ \t]*;[ \t]*', '; ', work)
        work = re.sub(r'(?<!\u00A0)[ \t]*:[ \t]*', ': ', work)
        work = re.sub(r'\.\s+\)', '.)', work)
        # Collapse multiple ASCII spaces while preserving intentional \u00A0
        work = re.sub(r' +', ' ', work).strip(' \t\r\n')

        work = work.replace('__PIPE_DIV__', '| :')
        work = work.replace('__GK_ABBR__', 'Г.К.')

        for idx, orig in enumerate(tokens):
            work = work.replace(f"__MATH_TOKEN_{idx}__", orig)
        return work


class FormulaRenderer:
    """Renders stacked fractions, radicals, and trace inline PNGs matching 34 pt BOCHKAS with reproducible human noise."""
    def __init__(self, font_path=FONT_PATH, scale=None, level=None):
        self.font_path = font_path
        self.scale = float(RULES_LOCK["images"]["scale"] if scale is None else scale)
        self.level = HUMANIZE_LEVEL if level is None else max(0.0, min(1.0, float(level)))
        tcfg = RULES_LOCK["typography"]
        self.font_main = ImageFont.truetype(str(font_path), int(round(tcfg["font_main_pt"] * self.scale)))
        self.font_sub = ImageFont.truetype(str(font_path), int(round(tcfg["font_sub_pt"] * self.scale)))
        self.ink = INK_COLOR
        self.cfg = HUMANIZE["formula"]
        self.stroke_engine = StrokeEngine(
            scale=self.scale,
            level=self.level,
            config=HUMANIZE["images"],
            margin_px=0,
            figure_id="formula",
        )

    def _render_char_sprite(self, ch, font, scale_factor=1.0, rot_deg=0.0):
        """Renders one glyph on its own layer with baseline tracking and anti-aliased rotation/scaling."""
        pad = int(round(16 * self.scale))
        adv = max(4.0, font.getlength(ch))
        cw = int(math.ceil(adv + 2 * pad))
        ch_h = int(math.ceil(font.size * 1.8 + 2 * pad))
        base_y = int(round(font.size * 1.15 + pad))

        layer = Image.new("RGBA", (cw, ch_h), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        d.text((pad, base_y), ch, font=font, fill=self.ink, anchor="ls")

        if abs(scale_factor - 1.0) > 1e-4:
            nw = max(4, int(round(cw * scale_factor)))
            nh = max(4, int(round(ch_h * scale_factor)))
            layer = layer.resize((nw, nh), Image.Resampling.BICUBIC)
            scaled_x = pad * scale_factor
            scaled_base_y = base_y * scale_factor
        else:
            nw, nh = cw, ch_h
            scaled_x = float(pad)
            scaled_base_y = float(base_y)

        if abs(rot_deg) > 1e-3:
            # Expand slightly so corners never clip, keeping center anchor exact
            layer = layer.rotate(rot_deg, resample=Image.Resampling.BICUBIC, expand=False,
                                 center=(scaled_x + adv * scale_factor * 0.45, scaled_base_y - font.size * 0.3))

        layer = enforce_monochrome_black(layer)
        return layer, scaled_x, scaled_base_y, adv * scale_factor

    def _draw_hand_bar(self, canvas, x1, y1, x2, y2, bar_width_base, rng,
                       camber_pt=None, var_frac=None, pressure_slope=None,
                       kind="bar", allow_overshoot_start=False, allow_overshoot_end=False,
                       min_px=None):
        """Draws a smooth, non-beaded handwritten stroke via unified StrokeEngine."""
        floor_w = float(min_px) if min_px is not None else 10.0
        base_w = max(floor_w, float(bar_width_base))
        if math.hypot(x2 - x1, y2 - y1) < 1.0:
            return
        self.stroke_engine.stroke_px(
            [(x1, y1), (x2, y2)],
            base_px=base_w,
            kind=kind,
            seed=rng,
            target=canvas,
            allow_overshoot_start=allow_overshoot_start,
            allow_overshoot_end=allow_overshoot_end,
            enforce_margin=False,
            min_px=floor_w,
        )

    def _draw_epsilon_glyph(self, canvas, x, y_baseline, rng, font=None):
        """Draws a crisp monochrome lowercase handwritten epsilon via StrokeEngine."""
        lvl = self.level
        h = 10.6 * self.scale * (1.0 + rng.uniform(-0.04, 0.04) * lvl)
        w = 8.4 * self.scale * (1.0 + rng.uniform(-0.04, 0.04) * lvl)
        # Align center to BOCHKAS optical mid (~10.1 pt above y_baseline)
        bot_y = y_baseline - 4.4 * self.scale + rng.uniform(-0.3, 0.3) * self.scale * lvl
        top_y = bot_y - h
        mid_y = bot_y - h * rng.uniform(0.49, 0.54)
        j = 0.35 * self.scale * lvl

        def catmull(pts):
            ext = [pts[0]] + pts + [pts[-1]]
            curve = []
            for k in range(1, len(ext) - 2):
                p0, p1, p2, p3 = ext[k - 1], ext[k], ext[k + 1], ext[k + 2]
                for step in range(14):
                    t = step / 14.0
                    t2, t3 = t * t, t * t * t
                    cx = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
                    cy = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
                    curve.append((cx, cy))
            curve.append(pts[-1])
            return curve

        upper = [
            (x + w * 0.94 + rng.uniform(-j, j), top_y + h * 0.16 + rng.uniform(-j, j)),
            (x + w * 0.50, top_y),
            (x + w * 0.14, (top_y + mid_y) * 0.50),
            (x + w * 0.46, mid_y),
            (x + w * 0.66, mid_y + rng.uniform(-j, j)),
        ]
        lower = [
            (x + w * 0.66, mid_y + rng.uniform(-j, j)),
            (x + w * 0.42, mid_y),
            (x + w * 0.08, (mid_y + bot_y) * 0.52),
            (x + w * 0.48, bot_y),
            (x + w * 0.96 + rng.uniform(-j, j), bot_y - h * 0.15 + rng.uniform(-j, j)),
        ]
        ep_w = max(float(STROKE_MIN), STROKE_MAIN_PT * self.scale - 0.5)
        self.stroke_engine.stroke_px(
            catmull(upper), base_px=ep_w, kind="glyph", seed=rng, target=canvas,
            allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False,
        )
        self.stroke_engine.stroke_px(
            catmull(lower), base_px=ep_w, kind="glyph", seed=rng, target=canvas,
            allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False,
        )
        return x + w + 1.2 * self.scale

    def _draw_vec_arrow(self, canvas, x0, x1, y_top, rng, font_size_px=None):
        """Draws a crisp handwritten vector over-arrow above [x0, x1] via StrokeEngine, anchored above ink top."""
        ratio = (font_size_px / float(self.font_main.size)) if font_size_px else 1.0
        span = max(8.0 * self.scale * ratio, (x1 - x0) * 0.94)
        cx = 0.5 * (x0 + x1)
        ax0 = cx - span * 0.52
        ax1 = cx + span * 0.54
        ay = y_top - 3.6 * self.scale * ratio
        bw = max(float(STROKE_AUX_MIN), 8.2 * ratio)
        self.stroke_engine.stroke_px(
            [(ax0, ay), (ax1, ay)], base_px=bw, kind="aux", seed=rng, target=canvas,
            allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False, min_px=bw,
        )
        barb = 3.0 * self.scale * ratio
        self.stroke_engine.stroke_px(
            [(ax1 - barb, ay - barb * 0.62), (ax1, ay)], base_px=bw, kind="aux", seed=rng, target=canvas,
            allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False, min_px=bw,
        )
        self.stroke_engine.stroke_px(
            [(ax1 - barb, ay + barb * 0.62), (ax1, ay)], base_px=bw, kind="aux", seed=rng, target=canvas,
            allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False, min_px=bw,
        )
        return ax1

    def _draw_vert_arrow(self, canvas, x, y_baseline, direction, rng, font=None):
        """Draws vertical handwritten '↑' or '↓' via StrokeEngine."""
        f_sz = font.size if font is not None else self.font_main.size
        ratio = f_sz / float(self.font_main.size)
        h = 17.5 * self.scale * ratio
        y_bot = y_baseline - 1.5 * self.scale * ratio
        y_top = y_bot - h
        cx = x + 4.5 * self.scale * ratio
        bw = max(float(STROKE_MIN), (STROKE_MAIN_PT * self.scale - 0.5) * ratio)
        p_start, p_end = ((cx, y_bot), (cx, y_top)) if direction == "up" else ((cx, y_top), (cx, y_bot))
        self.stroke_engine.stroke_px(
            [p_start, p_end], base_px=bw, kind="vector", seed=rng, target=canvas,
            allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False, min_px=bw,
        )
        barb = 4.2 * self.scale * ratio
        sgn = 1.0 if direction == "up" else -1.0
        tip = p_end
        self.stroke_engine.stroke_px(
            [(tip[0] - barb * 0.62, tip[1] + sgn * barb), tip], base_px=bw, kind="arrow_barb", seed=rng, target=canvas,
            allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False, min_px=bw,
        )
        self.stroke_engine.stroke_px(
            [(tip[0] + barb * 0.62, tip[1] + sgn * barb), tip], base_px=bw, kind="arrow_barb", seed=rng, target=canvas,
            allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False, min_px=bw,
        )
        return x + 10.0 * self.scale * ratio

    def _draw_oint_glyph(self, canvas, x, y_baseline, rng, font=None):
        """Draws contour integral '∮' combining BOCHKAS '∫' and a hand-drawn closed loop via StrokeEngine."""
        f = font if font is not None else self.font_main
        ratio = f.size / float(self.font_main.size)
        sprite, sx, sy, adv = self._render_char_sprite('∫', f, 1.0, 0.0)
        px = int(round(x - sx))
        py = int(round(y_baseline - sy))
        canvas.alpha_composite(sprite, (px, py))
        cx = x + adv * 0.56
        cy = y_baseline - 9.5 * self.scale * ratio
        rx = 3.3 * self.scale * ratio
        ry = 3.1 * self.scale * ratio
        pts = [(cx + rx * math.cos(2 * math.pi * k / 24.0), cy + ry * math.sin(2 * math.pi * k / 24.0)) for k in range(25)]
        bw = max(float(STROKE_AUX_MIN), 7.9 * ratio)
        self.stroke_engine.stroke_px(
            pts, base_px=bw, kind="aux", seed=rng, target=canvas,
            allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False, min_px=bw,
        )
        return x + adv + 1.5 * self.scale * ratio

    def _draw_approx_glyph(self, canvas, x, y_baseline, rng):
        """Draws an imperfect handwritten '≈' matching BOCHKAS '=' size (~8x5 pt) via asymmetric Catmull-Rom strokes."""
        lvl = max(0.35, self.level)
        # BOCHKAS '=' at 34pt is 7.88pt wide x 4.75pt tall centered near -10.25pt above baseline
        w_base = rng.uniform(6.4, 7.3) * self.scale
        mid_y = y_baseline - 10.25 * self.scale + rng.uniform(-0.35, 0.35) * self.scale * lvl
        sep = rng.uniform(2.35, 2.85) * self.scale

        def _catmull_pts(ctrl):
            ext = [ctrl[0]] + list(ctrl) + [ctrl[-1]]
            out = []
            for k in range(1, len(ext) - 2):
                p0, p1, p2, p3 = ext[k - 1], ext[k], ext[k + 1], ext[k + 2]
                for step in range(12):
                    t = step / 12.0
                    t2, t3 = t * t, t * t * t
                    cx = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
                    cy = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
                    out.append((cx, cy))
            out.append(ctrl[-1])
            return out

        max_end_x = x + w_base
        for sign in (-1.0, 1.0):
            by = mid_y + sign * (sep * 0.5) + rng.uniform(-0.20, 0.20) * self.scale * lvl
            sx = x + (rng.uniform(-0.35, 0.55) * self.scale * lvl if sign > 0 else rng.uniform(-0.15, 0.25) * self.scale)
            wi = w_base * (rng.uniform(0.86, 1.06) if sign > 0 else 1.0)
            tilt = rng.uniform(-0.42, 0.42) * self.scale * lvl
            a_up = rng.uniform(0.55, 1.05) * self.scale
            a_dn = rng.uniform(0.35, 0.85) * self.scale
            t1 = rng.uniform(0.22, 0.35)
            t2 = rng.uniform(0.45, 0.58)
            t3 = rng.uniform(0.70, 0.84)
            ctrl = [
                (sx, by + rng.uniform(0.15, 0.55) * self.scale - tilt * 0.5),
                (sx + wi * t1, by - a_up + rng.uniform(-0.15, 0.15) * self.scale - tilt * 0.2),
                (sx + wi * t2, by + rng.uniform(-0.20, 0.30) * self.scale),
                (sx + wi * t3, by + a_dn + rng.uniform(-0.15, 0.15) * self.scale + tilt * 0.25),
                (sx + wi, by + rng.uniform(-0.30, 0.25) * self.scale + tilt * 0.5),
            ]
            max_end_x = max(max_end_x, sx + wi)
            stroke_w = rng.uniform(9.4, 10.6)
            self.stroke_engine.stroke_px(
                _catmull_pts(ctrl), base_px=stroke_w, min_px=8.6, kind="glyph", seed=rng, target=canvas,
                allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False,
            )
        return max_end_x + 1.3 * self.scale

    @staticmethod
    def _find_radical_peak(rad_im):
        """Returns (peak_x, peak_y) of the top-right corner of a symbol-bank radical image."""
        arr = np.array(rad_im.convert("RGBA"))
        alpha = arr[:, :, 3] > 128
        h, w = alpha.shape
        top_limit = max(4, int(round(h * 0.20)))
        ys, xs = np.where(alpha[:top_limit, :])
        if len(xs) == 0:
            return float(w - 4), 4.0
        max_x = int(xs.max())
        near_right = xs >= max(0, max_x - 6)
        peak_x = float(max_x - 2)
        peak_y = float(np.mean(ys[near_right]))
        return peak_x, peak_y

    def _draw_radical_from_bank(self, canvas, rad_x, top_y, bot_y, bar_w, rng, is_tall=False):
        """Places a symbol-bank radical start and returns (peak_abs_x, peak_abs_y, rad_right_x)."""
        sym_name = "radical_tall" if is_tall else "radical"
        rad_im = self._load_sym_variant(sym_name, rng, font_size_px=self.font_main.size)
        if rad_im is None:
            return rad_x + 12.0 * self.scale, top_y, rad_x + 12.0 * self.scale
        target_h = max(14.0 * self.scale, bot_y - top_y)
        cur_w, cur_h = rad_im.size
        # Keep mild vertical fit without bloating stroke thickness
        scale_y = max(0.86, min(1.18, target_h / float(max(1, cur_h))))
        if abs(scale_y - 1.0) > 0.03:
            nw = max(8, int(round(cur_w * (0.94 + 0.06 * scale_y))))
            nh = max(12, int(round(cur_h * scale_y)))
            rad_im = enforce_monochrome_black(rad_im.resize((nw, nh), Image.Resampling.LANCZOS))
        peak_x, peak_y = self._find_radical_peak(rad_im)
        px = int(round(rad_x))
        py = int(round(top_y - peak_y))
        canvas.alpha_composite(rad_im, (px, py))
        return px + peak_x, py + peak_y, px + rad_im.size[0]

    def _load_sym_variant(self, sym_name, rng, font_size_px=None):
        """Loads a random sym_<name> variant from Conspect_SYMBOL_BANK and applies subtle per-instance noise."""
        lvl = self.level
        variants = [SYMBOL_BANK / f"sym_{sym_name}_{k}.png" for k in (1, 2, 3)
                    if (SYMBOL_BANK / f"sym_{sym_name}_{k}.png").exists()]
        if not variants and (SYMBOL_BANK / f"sym_{sym_name}.png").exists():
            variants = [SYMBOL_BANK / f"sym_{sym_name}.png"]
        if not variants:
            return None
        chosen = rng.choice(variants)
        im = Image.open(chosen).convert("RGBA")
        sf_base = (font_size_px / (34.0 * 8.0)) if font_size_px else (self.scale / 8.0)
        sf = sf_base * (1.0 + rng.uniform(-self.cfg["char_scale_frac"], self.cfg["char_scale_frac"]) * lvl)
        if abs(sf - 1.0) > 1e-3:
            im = im.resize((max(4, int(round(im.size[0] * sf))), max(4, int(round(im.size[1] * sf)))), Image.Resampling.LANCZOS)
        rot = rng.uniform(-self.cfg["char_rot_deg"], self.cfg["char_rot_deg"]) * lvl
        if abs(rot) > 1e-2:
            im = im.rotate(rot, resample=Image.Resampling.BICUBIC, expand=True)
        im = enforce_monochrome_black(im)
        bb = im.getbbox()
        return im.crop(bb) if bb else im

    def _draw_sym_glyph(self, sym_name, canvas, x, y_baseline, rng, font=None):
        """Composites a symbol-bank glyph ('alpha', 'n', 'rho') aligned to BOCHKAS optical baseline."""
        lvl = self.level
        f_sz = font.size if font is not None else self.font_main.size
        im = self._load_sym_variant(sym_name, rng, font_size_px=f_sz)
        if im is None:
            return x + 10.0 * self.scale
        ratio = f_sz / float(self.font_main.size)
        dx = rng.uniform(-self.cfg["char_dx_pt"], self.cfg["char_dx_pt"]) * self.scale * lvl * ratio
        dy = rng.uniform(-self.cfg["char_dy_pt"], self.cfg["char_dy_pt"]) * self.scale * lvl * ratio
        if sym_name == "n":
            # Bottom of lowercase x-height letters in BOCHKAS sits ~4.1 pt above y_baseline
            px = int(round(x + dx))
            py = int(round(y_baseline - 4.1 * self.scale * ratio - im.size[1] + dy))
            adv_gap = 0.7 * self.scale * ratio
        elif sym_name == "rho":
            # Upper loop bottom sits at x-height (~4.1 pt above y_baseline); tail curves below
            px = int(round(x + dx))
            py = int(round(y_baseline - 4.1 * self.scale * ratio - int(round(0.58 * im.size[1])) + dy))
            adv_gap = 0.8 * self.scale * ratio
        else:
            mid_y = y_baseline - BOCHKAS_Y_MID_PT * self.scale * ratio + 0.4 * self.scale * ratio
            px = int(round(x + dx))
            py = int(round(mid_y - im.size[1] / 2.0 + dy))
            adv_gap = 0.6 * self.scale * ratio
        canvas.alpha_composite(im, (px, py))
        return x + im.size[0] + adv_gap

    def _draw_alpha_glyph(self, canvas, x, y_baseline, rng, font=None):
        return self._draw_sym_glyph("alpha", canvas, x, y_baseline, rng, font=font)

    def _draw_bracket_stroke(self, is_left, height_px, rng):
        """Draws '[' or ']' with StrokeEngine matching BOCHKAS stroke thickness (~1.42 pt)."""
        lvl = self.level
        h_pt = max(11.0, height_px / self.scale)
        arm_pt = rng.uniform(3.8, 4.8)
        bw = max(float(STROKE_MIN), rng.uniform(10.4, 11.4))
        tilt_dx = math.tan(math.radians(rng.uniform(-1.5, 1.5) * lvl)) * h_pt
        pad_pt = 4.0
        cw = int(math.ceil((arm_pt + abs(tilt_dx) + 2 * pad_pt) * self.scale))
        ch = int(math.ceil((h_pt + 2 * pad_pt) * self.scale))
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))

        y_top = pad_pt
        y_bot = pad_pt + h_pt
        if is_left:
            x_sp_t = pad_pt + max(0.0, -tilt_dx) + 1.0
            x_sp_b = x_sp_t + tilt_dx
            segs = [
                [(x_sp_t + arm_pt, y_top), (x_sp_t, y_top)],
                [(x_sp_t, y_top), (x_sp_b, y_bot)],
                [(x_sp_b, y_bot), (x_sp_b + arm_pt, y_bot)],
            ]
        else:
            x_sp_t = pad_pt + arm_pt + max(0.0, -tilt_dx)
            x_sp_b = x_sp_t + tilt_dx
            segs = [
                [(x_sp_t - arm_pt, y_top), (x_sp_t, y_top)],
                [(x_sp_t, y_top), (x_sp_b, y_bot)],
                [(x_sp_b, y_bot), (x_sp_b - arm_pt, y_bot)],
            ]
        for k, seg in enumerate(segs):
            self.stroke_engine.stroke(
                seg,
                base_px=bw,
                kind="bracket",
                seed=rng,
                target=img,
                allow_overshoot_start=(k != 1),
                allow_overshoot_end=(k != 1),
                enforce_margin=False,
            )
        bb = img.getbbox()
        return enforce_monochrome_black(img.crop(bb)) if bb else img

    def _draw_term(self, canvas, x, y_baseline, term, rng, is_inline_expr=False):
        """Draws a mathematical term with per-symbol pillow noise, subscripts, superscripts, and roots."""
        term = term.replace("\u00A0", " ").replace("\u2212", "-").replace("\u03bc", "\u00b5")
        curr_x = float(x)
        i = 0
        n = len(term)
        lvl = self.level
        sub_chars = set('αβγδεζηθικλμνξοπρστυφχψωµΔΩ')

        def _extract_script(idx_start):
            if idx_start < n and term[idx_start] == '{':
                depth = 1
                j = idx_start + 1
                while j < n and depth > 0:
                    if term[j] == '{':
                        depth += 1
                    elif term[j] == '}':
                        depth -= 1
                    j += 1
                return term[idx_start + 1:j - 1], j
            s_chars = []
            j = idx_start
            if j < n and term[j] in '+-':
                s_chars.append(term[j])
                j += 1
            while j < n and (term[j].isalnum() or term[j] in sub_chars):
                s_chars.append(term[j])
                j += 1
            return ''.join(s_chars), j

        while i < n:
            if term.startswith("{sym:epsilon}", i):
                curr_x = self._draw_epsilon_glyph(canvas, curr_x, y_baseline, rng)
                i += len("{sym:epsilon}")
                continue
            if term.startswith("{sym:approx}", i):
                curr_x = self._draw_approx_glyph(canvas, curr_x, y_baseline, rng)
                i += len("{sym:approx}")
                continue
            if term.startswith("{sym:alpha}", i):
                curr_x = self._draw_sym_glyph("alpha", canvas, curr_x, y_baseline, rng)
                i += len("{sym:alpha}")
                continue
            if term.startswith("{sym:n}", i):
                curr_x = self._draw_sym_glyph("n", canvas, curr_x, y_baseline, rng)
                i += len("{sym:n}")
                continue
            if term.startswith("{sym:rho}", i):
                curr_x = self._draw_sym_glyph("rho", canvas, curr_x, y_baseline, rng)
                i += len("{sym:rho}")
                continue
            if term.startswith("{sym:up}", i):
                curr_x = self._draw_vert_arrow(canvas, curr_x, y_baseline, "up", rng)
                i += len("{sym:up}")
                continue
            if term.startswith("{sym:down}", i):
                curr_x = self._draw_vert_arrow(canvas, curr_x, y_baseline, "down", rng)
                i += len("{sym:down}")
                continue
            if term.startswith("{sym:oint}", i):
                curr_x = self._draw_oint_glyph(canvas, curr_x, y_baseline, rng)
                i += len("{sym:oint}")
                continue
            if term.startswith("{vec:", i):
                end_v = term.find("}", i + 5)
                if end_v != -1:
                    inner_v = term[i + 5:end_v]
                    v_pad_x = int(round(12 * self.scale))
                    v_w = max(300, int((len(inner_v) + 4) * 44 * self.scale))
                    v_buf = Image.new("RGBA", (v_w, canvas.size[1]), (0, 0, 0, 0))
                    vx_end = self._draw_term(v_buf, v_pad_x, y_baseline, inner_v, rng, is_inline_expr=is_inline_expr)
                    v_bb = v_buf.getbbox()
                    if v_bb:
                        ax0_span = curr_x + (v_bb[0] - v_pad_x)
                        canvas.alpha_composite(v_buf.crop(v_bb), (int(round(ax0_span)), int(round(v_bb[1]))))
                        ax1_span = ax0_span + (v_bb[2] - v_bb[0])
                        y_ink_top = float(v_bb[1])
                        curr_x = curr_x + (vx_end - v_pad_x)
                    else:
                        ax0_span, ax1_span = curr_x, curr_x + 8.0 * self.scale
                        y_ink_top = y_baseline - 20.5 * self.scale
                        curr_x += 8.0 * self.scale
                    ax_end = self._draw_vec_arrow(canvas, ax0_span, ax1_span, y_ink_top, rng)
                    if ax_end is not None:
                        curr_x = max(curr_x, ax_end + 0.6 * self.scale)
                    i = end_v + 1
                    continue
            if term.startswith("{sqrt:", i):
                depth = 1
                j = i + 6
                while j < n and depth > 0:
                    if term[j] == '{':
                        depth += 1
                    elif term[j] == '}':
                        depth -= 1
                    j += 1
                inner_sqrt = term[i + 6:j - 1].strip()
                curr_x = self._draw_term(canvas, curr_x, y_baseline, f"√({inner_sqrt})", rng, is_inline_expr=is_inline_expr)
                i = j
                continue

            ch = term[i]
            if ch == 'ε':
                curr_x = self._draw_epsilon_glyph(canvas, curr_x, y_baseline, rng)
                i += 1
                continue
            if ch == '↑':
                curr_x = self._draw_vert_arrow(canvas, curr_x, y_baseline, "up", rng)
                i += 1
                continue
            if ch == '↓':
                curr_x = self._draw_vert_arrow(canvas, curr_x, y_baseline, "down", rng)
                i += 1
                continue
            if ch == '∮':
                curr_x = self._draw_oint_glyph(canvas, curr_x, y_baseline, rng)
                i += 1
                continue
            if ch == '≈':
                curr_x = self._draw_approx_glyph(canvas, curr_x, y_baseline, rng)
                i += 1
                continue
            if ch == 'α':
                curr_x = self._draw_sym_glyph("alpha", canvas, curr_x, y_baseline, rng)
                i += 1
                continue
            if ch == 'ρ':
                curr_x = self._draw_sym_glyph("rho", canvas, curr_x, y_baseline, rng)
                i += 1
                continue
            if ch == 'n':
                prev_is_lat = (i > 0 and (('a' <= term[i - 1] <= 'z') or ('A' <= term[i - 1] <= 'Z')))
                next_is_lat = (i + 1 < n and (('a' <= term[i + 1] <= 'z') or ('A' <= term[i + 1] <= 'Z')))
                if not prev_is_lat and not next_is_lat:
                    curr_x = self._draw_sym_glyph("n", canvas, curr_x, y_baseline, rng)
                    i += 1
                    continue
            if ch in ('_', '^'):
                is_sup = (ch == '^')
                sub_text, i = _extract_script(i + 1)
                base_scr_y = y_baseline + (-9.5 if is_sup else 1.8) * self.scale
                for idx_s, sc in enumerate(sub_text):
                    if sc == 'α':
                        curr_x = self._draw_sym_glyph("alpha", canvas, curr_x, base_scr_y, rng, font=self.font_sub)
                        continue
                    if sc == 'ρ':
                        curr_x = self._draw_sym_glyph("rho", canvas, curr_x, base_scr_y, rng, font=self.font_sub)
                        continue
                    if sc == 'n' and not any(('a' <= c <= 'z' or 'A' <= c <= 'Z') for k, c in enumerate(sub_text) if k != idx_s):
                        curr_x = self._draw_sym_glyph("n", canvas, curr_x, base_scr_y, rng, font=self.font_sub)
                        continue
                    sc_sf = 1.0 + rng.uniform(-self.cfg["sub_sup_scale_frac"], self.cfg["sub_sup_scale_frac"]) * lvl
                    sc_rot = rng.uniform(-1.3, 1.3) * lvl
                    sc_dx = rng.uniform(-self.cfg["sub_sup_pos_jitter_pt"], self.cfg["sub_sup_pos_jitter_pt"]) * self.scale * lvl
                    sc_dy = rng.uniform(-self.cfg["sub_sup_pos_jitter_pt"], self.cfg["sub_sup_pos_jitter_pt"]) * self.scale * lvl
                    sprite, sx, sy, adv = self._render_char_sprite(sc, self.font_sub, sc_sf, sc_rot)
                    px = int(round(curr_x + sc_dx - sx))
                    py = int(round(base_scr_y + sc_dy - sy))
                    canvas.alpha_composite(sprite, (px, py))

                    raw_adv = self.font_sub.getlength(sc)
                    is_cyr = '\u0400' <= sc <= '\u04FF'
                    if idx_s < len(sub_text) - 1:
                        track = -0.5 * self.scale if is_cyr else 0.4 * self.scale
                    else:
                        track = 0.2 * self.scale
                    curr_x += max(raw_adv + track, raw_adv * 0.85)
                continue

            elif ch == ' ':
                curr_x += self.font_main.getlength(' ') * (1.0 + rng.uniform(-0.15, 0.15) * lvl)

            elif ch in '¹²³⁴⁵⁶⁷⁸⁹':
                sp_sf = 1.0 + rng.uniform(-self.cfg["sub_sup_scale_frac"], self.cfg["sub_sup_scale_frac"]) * lvl
                sp_rot = rng.uniform(-1.3, 1.3) * lvl
                sp_dx = rng.uniform(-0.25, self.cfg["sub_sup_pos_jitter_pt"]) * self.scale * lvl
                sp_dy = rng.uniform(-self.cfg["sub_sup_pos_jitter_pt"], self.cfg["sub_sup_pos_jitter_pt"]) * self.scale * lvl
                sprite, sx, sy, adv = self._render_char_sprite(ch, self.font_main, sp_sf, sp_rot)
                canvas.alpha_composite(sprite, (int(round(curr_x + sp_dx - sx)), int(round(y_baseline + sp_dy - sy))))
                curr_x += self.font_main.getlength(ch) + 0.5 * self.scale

            elif ch == '√':
                i += 1
                has_paren = (i < n and term[i] == '(')
                if has_paren:
                    i += 1
                    inner_chars = []
                    p_depth = 1
                    while i < n and p_depth > 0:
                        if term[i] == '(':
                            p_depth += 1
                        elif term[i] == ')':
                            p_depth -= 1
                            if p_depth == 0:
                                i += 1
                                break
                        inner_chars.append(term[i])
                        i += 1
                    inner_str = ''.join(inner_chars)
                else:
                    inner_chars = []
                    while i < n and (term[i].isalnum() or term[i] in ' ·' or term[i] in sub_chars):
                        inner_chars.append(term[i])
                        i += 1
                    inner_str = ''.join(inner_chars)

                # Render inner radicand first to measure exact bounding height, then attach symbol-bank radical + generated top bar
                pad_in_x = int(round(8 * self.scale))
                pad_in_y = int(round(36 * self.scale))
                est_in_w = max(500, int((len(inner_str) + 6) * 38 * self.scale))
                est_in_h = int(125 * self.scale)
                in_layer = Image.new("RGBA", (est_in_w, est_in_h), (0, 0, 0, 0))
                in_y_base = pad_in_y + int(round(27.25 * self.scale))
                in_end_x = self._draw_term(in_layer, pad_in_x, in_y_base, inner_str, rng, is_inline_expr=is_inline_expr)
                in_bb = in_layer.getbbox()

                bar_w = max(float(STROKE_MIN), 1.38 * self.scale - 0.5)
                if in_bb:
                    in_top_rel = in_bb[1] - in_y_base
                    in_bot_rel = in_bb[3] - in_y_base
                    top_y = min(y_baseline - 20.5 * self.scale, y_baseline + in_top_rel - 2.6 * self.scale)
                    bot_y = max(y_baseline + 2.8 * self.scale, y_baseline + in_bot_rel + 1.5 * self.scale)
                    is_tall = (bot_y - top_y) > 26.5 * self.scale
                    peak_abs_x, peak_abs_y, _ = self._draw_radical_from_bank(
                        canvas, curr_x, top_y, bot_y, bar_w, rng, is_tall=is_tall
                    )
                    inner_x = peak_abs_x + 2.4 * self.scale
                    in_crop = in_layer.crop(in_bb)
                    comp_x = int(round(inner_x + (pad_in_x - in_bb[0])))
                    comp_y = int(round(y_baseline + in_top_rel))
                    canvas.alpha_composite(in_crop, (comp_x, comp_y))
                    end_x = inner_x + max(in_end_x - pad_in_x, float(in_crop.size[0]))
                else:
                    top_y = y_baseline - 19.5 * self.scale
                    bot_y = y_baseline + 2.8 * self.scale
                    peak_abs_x, peak_abs_y, _ = self._draw_radical_from_bank(
                        canvas, curr_x, top_y, bot_y, bar_w, rng, is_tall=False
                    )
                    end_x = peak_abs_x + 8.0 * self.scale

                ov_min, ov_max = self.cfg["radical_bar_overhang_pt"]
                overhang = (ov_min + rng.uniform(0.0, ov_max - ov_min) * lvl if lvl > 0 else 2.2) * self.scale
                end_vx = end_x + overhang
                tilt_rad = math.radians(rng.uniform(-self.cfg["radical_bar_tilt_deg"],
                                                    self.cfg["radical_bar_tilt_deg"]) * lvl)
                top_y_end = peak_abs_y + math.tan(tilt_rad) * (end_vx - peak_abs_x)
                self._draw_hand_bar(canvas, peak_abs_x - 2.0, peak_abs_y, end_vx, top_y_end, bar_w, rng,
                                    kind="radical", allow_overshoot_start=False, allow_overshoot_end=True, min_px=float(STROKE_MIN))
                curr_x = end_vx + 1.5 * self.scale
                continue

            else:
                is_op = ch in '=+-–·~'
                c_sf = 1.0 + rng.uniform(-self.cfg["char_scale_frac"], self.cfg["char_scale_frac"]) * lvl
                c_rot = rng.uniform(-0.8 if is_op else -self.cfg["char_rot_deg"],
                                     0.8 if is_op else self.cfg["char_rot_deg"]) * lvl
                c_dx = rng.uniform(-self.cfg["char_dx_pt"], self.cfg["char_dx_pt"]) * self.scale * lvl
                dy_lim = self.cfg["operator_dy_pt"] if is_op else self.cfg["char_dy_pt"]
                c_dy = rng.uniform(-dy_lim, dy_lim) * self.scale * lvl

                sprite, sx, sy, _ = self._render_char_sprite(ch, self.font_main, c_sf, c_rot)
                px = int(round(curr_x + c_dx - sx))
                py = int(round(y_baseline + c_dy - sy))
                canvas.alpha_composite(sprite, (px, py))

                is_cyr_lower = ('\u0430' <= ch <= '\u044f') or ch == '\u0451'
                is_cyr_upper = ('\u0410' <= ch <= '\u042f') or ch == '\u0401'
                track = (-0.7 if is_cyr_lower else (1.4 if is_cyr_upper else 0.5)) * self.scale
                adv = self.font_main.getlength(ch)
                curr_x += adv + track
            i += 1

        return curr_x

    def _render_tight_term(self, term_str, rng):
        """Renders a term onto a scratch canvas and returns its pixel-exact cropped RGBA image."""
        pad_x = int(round(36 * self.scale))
        pad_y = int(round(44 * self.scale))
        est_w = max(900, int((len(term_str) + 6) * 40 * self.scale))
        est_h = int(130 * self.scale)
        canvas = Image.new('RGBA', (est_w, est_h), (0, 0, 0, 0))
        y_base = int(round(pad_y + 27.25 * self.scale))
        self._draw_term(canvas, pad_x, y_base, term_str, rng)
        bbox = canvas.getbbox()
        if not bbox:
            return Image.new('RGBA', (10, 10), (0, 0, 0, 0))
        return enforce_monochrome_black(canvas.crop(bbox))

    def _compose_fraction(self, num_str, den_str, rng, with_sqrt=False):
        """Builds a fraction (or sqrt-fraction) layer and returns (img, bar_y_px, bar_x1, bar_x2)."""
        lvl = self.level
        num_img = self._render_tight_term(num_str, rng)
        den_img = self._render_tight_term(den_str, rng)
        w_num, h_num = num_img.size
        w_den, h_den = den_img.size

        max_w = max(w_num, w_den)
        ov_min, ov_max = self.cfg["bar_overhang_pt"]
        if lvl > 0:
            ov_left = rng.uniform(ov_min, ov_max) * self.scale
            ov_right = rng.uniform(ov_min, ov_max) * self.scale
        else:
            ov_left = ov_right = 1.0 * self.scale

        gap_base = self.cfg["bar_gap_base_pt"]
        gap_jit = self.cfg["bar_gap_jitter_pt"] * lvl
        gap_top = max(1.2, gap_base + rng.uniform(-gap_jit, gap_jit)) * self.scale
        gap_bot = max(1.2, gap_base + rng.uniform(-gap_jit, gap_jit)) * self.scale

        bar_width = max(float(STROKE_MIN), float(self.cfg["bar_width_base_pt"]) * self.scale - 0.5)

        rad_w = int(round(19.0 * self.scale)) if with_sqrt else 0
        margin_x = int(round(14 * self.scale))
        margin_y = int(round(18 * self.scale))

        bar_len = ov_left + max_w + ov_right
        canvas_w = int(math.ceil(margin_x * 2 + rad_w + bar_len + 10 * self.scale))
        canvas_h = int(math.ceil(margin_y * 2 + h_num + gap_top + bar_width + gap_bot + h_den + 14 * self.scale))
        img = Image.new('RGBA', (canvas_w, canvas_h), (0, 0, 0, 0))

        content_cx = margin_x + rad_w + ov_left + max_w / 2.0
        bar_y_mid = margin_y + (8 * self.scale if with_sqrt else 0) + h_num + gap_top + bar_width / 2.0
        bar_x1 = content_cx - max_w / 2.0 - ov_left
        bar_x2 = content_cx + max_w / 2.0 + ov_right

        # Bar slope ±(0.4..0.8) deg * level
        t_min, t_max = self.cfg["bar_tilt_deg"]
        sign = rng.choice((-1.0, 1.0))
        tilt_deg = sign * rng.uniform(t_min, t_max) * lvl
        dy_half = math.tan(math.radians(tilt_deg)) * (bar_len / 2.0)

        num_dx = rng.uniform(-self.cfg["term_dx_pt"], self.cfg["term_dx_pt"]) * self.scale * lvl
        num_dy = rng.uniform(-self.cfg["term_dy_pt"], self.cfg["term_dy_pt"]) * self.scale * lvl
        den_dx = rng.uniform(-self.cfg["term_dx_pt"], self.cfg["term_dx_pt"]) * self.scale * lvl
        den_dy = rng.uniform(-self.cfg["term_dy_pt"], self.cfg["term_dy_pt"]) * self.scale * lvl

        num_x = int(round(content_cx - w_num / 2.0 + num_dx))
        num_y = int(round(bar_y_mid - bar_width / 2.0 - gap_top - h_num + num_dy))
        img.alpha_composite(num_img, (num_x, num_y))

        self._draw_hand_bar(img, bar_x1, bar_y_mid - dy_half, bar_x2, bar_y_mid + dy_half, bar_width, rng, min_px=float(STROKE_MIN))

        den_x = int(round(content_cx - w_den / 2.0 + den_dx))
        den_y = int(round(bar_y_mid + bar_width / 2.0 + gap_bot + den_dy))
        img.alpha_composite(den_img, (den_x, den_y))

        if with_sqrt:
            rad_bar_w = max(float(STROKE_MIN), 1.38 * self.scale - 0.5)
            top_y = max(4.0, num_y - 5.2 * self.scale + rng.uniform(-0.5, 0.5) * self.scale * lvl)
            bot_y = den_y + h_den + 2.0 * self.scale + rng.uniform(-0.5, 0.5) * self.scale * lvl
            rad_x = max(2.0, bar_x1 - 17.5 * self.scale)
            peak_abs_x, peak_abs_y, _ = self._draw_radical_from_bank(
                img, rad_x, top_y, bot_y, rad_bar_w, rng, is_tall=True
            )
            ov_r_min, ov_r_max = self.cfg["radical_bar_overhang_pt"]
            x4 = bar_x2 + (rng.uniform(ov_r_min, ov_r_max) if lvl > 0 else 2.5) * self.scale
            r_tilt = math.tan(math.radians(rng.uniform(-self.cfg["radical_bar_tilt_deg"],
                                                       self.cfg["radical_bar_tilt_deg"]) * lvl))
            top_y_end = peak_abs_y + r_tilt * (x4 - peak_abs_x)
            self._draw_hand_bar(img, peak_abs_x - 2.0, peak_abs_y, x4, top_y_end, rad_bar_w, rng,
                                kind="radical", allow_overshoot_start=False, allow_overshoot_end=True, min_px=float(STROKE_MIN))

        return img, bar_y_mid

    def render_fraction(self, num_str, den_str, out_path, seed=None):
        rng = random.Random(seed if seed is not None else make_seed("frac", num_str, den_str))
        img, bar_y, = self._compose_fraction(num_str, den_str, rng, with_sqrt=False)
        bbox = img.getbbox()
        cropped = enforce_monochrome_black(img.crop(bbox))
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        cropped.save(out_path)

        bar_in_crop_px = bar_y - bbox[1]
        crop_w_px, crop_h_px = cropped.size
        bar_from_bottom_pt = (crop_h_px - bar_in_crop_px) / self.scale
        delta_y_pt = bar_from_bottom_pt - BOCHKAS_Y_MID_PT
        pos_val = -int(round(delta_y_pt))
        return out_path, crop_w_px / self.scale, crop_h_px / self.scale, pos_val

    def render_sqrt(self, inner_str, out_path, seed=None):
        rng = random.Random(seed if seed is not None else make_seed("sqrt", inner_str))
        pad_x = int(round(16 * self.scale))
        pad_y = int(round(30 * self.scale))
        est_w = max(900, int((len(inner_str) + 8) * 40 * self.scale))
        est_h = int(120 * self.scale)
        img = Image.new('RGBA', (est_w, est_h), (0, 0, 0, 0))
        y_base = pad_y + int(round(27.25 * self.scale))
        self._draw_term(img, pad_x, y_base, f"√({inner_str})", rng, is_inline_expr=True)

        bbox = img.getbbox()
        cropped = enforce_monochrome_black(img.crop(bbox))
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        cropped.save(out_path)

        baseline_from_bottom_pt = (bbox[3] - y_base) / self.scale
        pos_val = -int(round(baseline_from_bottom_pt))
        return out_path, cropped.size[0] / self.scale, cropped.size[1] / self.scale, pos_val

    def render_sqrt_fraction(self, num_str, den_str, out_path, seed=None):
        rng = random.Random(seed if seed is not None else make_seed("sqrtfrac", num_str, den_str))
        img, bar_y = self._compose_fraction(num_str, den_str, rng, with_sqrt=True)
        bbox = img.getbbox()
        cropped = enforce_monochrome_black(img.crop(bbox))
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        cropped.save(out_path)

        bar_in_crop_px = bar_y - bbox[1]
        crop_w_px, crop_h_px = cropped.size
        bar_from_bottom_pt = (crop_h_px - bar_in_crop_px) / self.scale
        delta_y_pt = bar_from_bottom_pt - BOCHKAS_Y_MID_PT
        pos_val = -int(round(delta_y_pt))
        return out_path, crop_w_px / self.scale, crop_h_px / self.scale, pos_val

    def render_expr(self, expr_str, out_path, seed=None, box=False):
        """
        Renders a mixed inline expression (containing text, tall brackets around fractions,
        nested {frac:...}, {sqrtfrac:...}, {sym:epsilon}) as one atomic monochrome PNG aligned on y_mid.
        If box=True, wraps the whole expression in an uneven hand-drawn pen frame (highlight).
        """
        rng = random.Random(seed if seed is not None else make_seed("expr", expr_str, box))
        lvl = self.level
        raw_parts = split_balanced_tokens(expr_str)
        parts = []
        for rp in raw_parts:
            if rp.startswith("{") and rp.endswith("}"):
                parts.append(rp)
            else:
                for sp in re.split(r'(\[|\])', rp):
                    if sp:
                        parts.append(sp)

        rendered_items = []
        y_mid_off = BOCHKAS_Y_MID_PT * self.scale
        max_above = 18.0 * self.scale
        max_below = 14.0 * self.scale
        sp_w = self.font_main.getlength(' ')

        for part in parts:
            if part.startswith("{frac:") and part.endswith("}"):
                inner = part[6:-1]
                nd = inner.split("/", 1)
                num = nd[0].strip()
                den = nd[1].strip() if len(nd) > 1 else "1"
                im, by = self._compose_fraction(num, den, rng, with_sqrt=False)
                bb = im.getbbox()
                cr = im.crop(bb)
                rel_mid = by - bb[1]
                rendered_items.append(("img", cr, rel_mid, 0.0, 0.0, part))
                max_above = max(max_above, rel_mid)
                max_below = max(max_below, cr.size[1] - rel_mid)
            elif part.startswith("{sqrtfrac:") and part.endswith("}"):
                inner = part[10:-1]
                nd = inner.split("/", 1)
                num = nd[0].strip()
                den = nd[1].strip() if len(nd) > 1 else "1"
                im, by = self._compose_fraction(num, den, rng, with_sqrt=True)
                bb = im.getbbox()
                cr = im.crop(bb)
                rel_mid = by - bb[1]
                rendered_items.append(("img", cr, rel_mid, 0.0, 0.0, part))
                max_above = max(max_above, rel_mid)
                max_below = max(max_below, cr.size[1] - rel_mid)
            elif part.startswith("{sqrt:") and part.endswith("}"):
                inner = part[6:-1].strip()
                pad_x = int(round(14 * self.scale))
                pad_y = int(round(26 * self.scale))
                est_w = max(500, int((len(inner) + 8) * 40 * self.scale))
                est_h = int(125 * self.scale)
                tmp = Image.new("RGBA", (est_w, est_h), (0, 0, 0, 0))
                yb = pad_y + int(round(27.25 * self.scale))
                self._draw_term(tmp, pad_x, yb, f"√({inner})", rng, is_inline_expr=True)
                bb = tmp.getbbox()
                if bb:
                    cr = tmp.crop(bb)
                    rel_mid = (yb - y_mid_off) - bb[1]
                    rendered_items.append(("txt", cr, rel_mid, 0.0, 0.0, part))
                    max_above = max(max_above, rel_mid)
                    max_below = max(max_below, cr.size[1] - rel_mid)
            elif part:
                lead_sp = len(part) - len(part.lstrip(' '))
                trail_sp = len(part) - len(part.rstrip(' '))
                core_txt = part.strip(' ')
                lead_px = lead_sp * sp_w * (1.0 + rng.uniform(-0.12, 0.12) * lvl)
                trail_px = trail_sp * sp_w * (1.0 + rng.uniform(-0.12, 0.12) * lvl)
                if not core_txt:
                    rendered_items.append(("space", None, 0.0, lead_px, 0.0, part))
                    continue
                pad_x = int(round(14 * self.scale))
                pad_y = int(round(18 * self.scale))
                est_w = max(400, int((len(core_txt) + 4) * 40 * self.scale))
                est_h = int(115 * self.scale)
                tmp = Image.new("RGBA", (est_w, est_h), (0, 0, 0, 0))
                yb = pad_y + int(round(27.25 * self.scale))
                self._draw_term(tmp, pad_x, yb, core_txt, rng, is_inline_expr=True)
                bb = tmp.getbbox()
                if bb:
                    cr = tmp.crop(bb)
                    rel_mid = (yb - y_mid_off) - bb[1]
                    rendered_items.append(("txt", cr, rel_mid, lead_px, trail_px, core_txt))
                    max_above = max(max_above, rel_mid)
                    max_below = max(max_below, cr.size[1] - rel_mid)

        total_w = sum((it[1].size[0] if it[1] is not None else 0) + it[3] + it[4] for it in rendered_items) + max(0, len(rendered_items) - 1) * int(round(1.5 * self.scale))
        pad_box = int(round(10 * self.scale)) if box else int(round(4 * self.scale))
        cw = int(math.ceil(total_w + 2 * pad_box + 20 * self.scale))
        ch = int(math.ceil(max_above + max_below + 2 * pad_box + 16 * self.scale))

        canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        axis_y = pad_box + 8 * self.scale + max_above
        cx = float(pad_box + 10 * self.scale)

        prev_rbracket_h = 0.0
        for kind, im, rel_mid, lead_px, trail_px, raw_p in rendered_items:
            cx += lead_px
            if im is not None:
                cur_h = 0.0
                if kind == "txt" and raw_p in ("[", "]"):
                    target_h = int(round((max_above + max_below) * 0.90))
                    im = self._draw_bracket_stroke(is_left=(raw_p == "["), height_px=target_h, rng=rng)
                    rel_mid = im.size[1] / 2.0
                    if raw_p == "]":
                        cur_h = float(im.size[1])
                ry = int(round(axis_y - rel_mid))
                if prev_rbracket_h > 0.0 and kind == "txt" and raw_p.startswith("^"):
                    lift = max(0.0, prev_rbracket_h * 0.42 - 11.0 * self.scale)
                    ry = max(2, int(round(ry - lift)))
                canvas.alpha_composite(im, (int(round(cx)), ry))
                cx += im.size[0]
                prev_rbracket_h = cur_h
            else:
                prev_rbracket_h = 0.0
            cx += trail_px + int(round(1.5 * self.scale))

        if box:
            bb_inner = canvas.getbbox()
            if bb_inner:
                bx1, by1, bx2, by2 = bb_inner
                m_x = 4.2 * self.scale
                m_y = 4.2 * self.scale
                rx1, ry1 = bx1 - m_x, by1 - m_y
                rx2, ry2 = bx2 + m_x, by2 + m_y
                bw_box = max(float(STROKE_MIN), STROKE_MAIN_PT * self.scale - 0.5)
                w_span = rx2 - rx1
                h_span = ry2 - ry1
                # Non-parallel sides (±1 deg) and corner mismatches via 4 separate StrokeEngine edges
                dt_y = math.tan(math.radians(rng.uniform(-1.0, 1.0) * lvl)) * w_span * 0.5
                db_y = math.tan(math.radians(rng.uniform(-1.0, 1.0) * lvl)) * w_span * 0.5
                dl_x = math.tan(math.radians(rng.uniform(-1.0, 1.0) * lvl)) * h_span * 0.5
                dr_x = math.tan(math.radians(rng.uniform(-1.0, 1.0) * lvl)) * h_span * 0.5
                j = 0.8 * self.scale * lvl
                edges = [
                    ((rx1 + rng.uniform(-j, j), ry1 - dt_y), (rx2 + rng.uniform(-j, j), ry1 + dt_y)),  # top
                    ((rx2 + dr_x, ry1 + rng.uniform(-j, j)), (rx2 - dr_x, ry2 + rng.uniform(-j, j))),  # right
                    ((rx2 + rng.uniform(-j, j), ry2 + db_y), (rx1 + rng.uniform(-j, j), ry2 - db_y)),  # bottom
                    ((rx1 - dl_x, ry2 + rng.uniform(-j, j)), (rx1 + dl_x, ry1 + rng.uniform(-j, j))),  # left
                ]
                for p1, p2 in edges:
                    self._draw_hand_bar(canvas, p1[0], p1[1], p2[0], p2[1], bw_box, rng,
                                        kind="box_edge", allow_overshoot_start=True, allow_overshoot_end=True)
                # Double stroke in one randomly chosen corner
                if lvl > 0:
                    c_idx = rng.randint(0, 3)
                    p_corner = edges[c_idx][0]
                    p_next = edges[c_idx][1]
                    ux = (p_next[0] - p_corner[0]) / max(1.0, math.hypot(p_next[0] - p_corner[0], p_next[1] - p_corner[1]))
                    uy = (p_next[1] - p_corner[1]) / max(1.0, math.hypot(p_next[0] - p_corner[0], p_next[1] - p_corner[1]))
                    nx, ny = -uy, ux
                    d_len = rng.uniform(4.5, 9.0) * self.scale
                    d_off = rng.uniform(1.0, 2.2) * self.scale * lvl * rng.choice((-1.0, 1.0))
                    self._draw_hand_bar(
                        canvas,
                        p_corner[0] - ux * 0.8 * self.scale + nx * d_off,
                        p_corner[1] - uy * 0.8 * self.scale + ny * d_off,
                        p_corner[0] + ux * d_len + nx * d_off * 0.4,
                        p_corner[1] + uy * d_len + ny * d_off * 0.4,
                        max(float(STROKE_MIN), bw_box - 0.8), rng, kind="box_edge",
                        allow_overshoot_start=False, allow_overshoot_end=False,
                    )

        bbox = canvas.getbbox()
        cropped = enforce_monochrome_black(canvas.crop(bbox))
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        cropped.save(out_path)

        axis_in_crop = axis_y - bbox[1]
        crop_w_px, crop_h_px = cropped.size
        axis_from_bottom_pt = (crop_h_px - axis_in_crop) / self.scale
        delta_y_pt = axis_from_bottom_pt - BOCHKAS_Y_MID_PT
        pos_val = -int(round(delta_y_pt))
        return out_path, crop_w_px / self.scale, crop_h_px / self.scale, pos_val

    def render_symbol_epsilon(self, out_path, seed=None):
        rng = random.Random(seed if seed is not None else make_seed("sym_epsilon"))
        cw = int(round(36 * self.scale))
        ch = int(round(48 * self.scale))
        canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        yb = int(round(34 * self.scale))
        self._draw_epsilon_glyph(canvas, int(round(10 * self.scale)), yb, rng)
        bbox = canvas.getbbox()
        cropped = enforce_monochrome_black(canvas.crop(bbox))
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        cropped.save(out_path)
        base_from_bottom_pt = (bbox[3] - yb) / self.scale
        pos_val = -int(round(base_from_bottom_pt))
        return out_path, cropped.size[0] / self.scale, cropped.size[1] / self.scale, pos_val

    def render_symbol_approx(self, out_path, seed=None):
        rng = random.Random(seed if seed is not None else make_seed("sym_approx"))
        cw = int(round(36 * self.scale))
        ch = int(round(48 * self.scale))
        canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        yb = int(round(34 * self.scale))
        self._draw_approx_glyph(canvas, int(round(8 * self.scale)), yb, rng)
        bbox = canvas.getbbox()
        cropped = enforce_monochrome_black(canvas.crop(bbox))
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        cropped.save(out_path)
        mid_y = yb - BOCHKAS_Y_MID_PT * self.scale
        mid_from_bottom_pt = (bbox[3] - mid_y) / self.scale
        pos_val = int(round(BOCHKAS_Y_MID_PT - mid_from_bottom_pt))
        return out_path, cropped.size[0] / self.scale, cropped.size[1] / self.scale, pos_val

    def render_symbol(self, sym_name, out_path, seed=None, is_sub=False):
        """Renders a symbol-bank glyph ('alpha', 'n', 'rho') aligned to BOCHKAS baseline."""
        rng = random.Random(seed if seed is not None else make_seed(f"sym_{sym_name}", is_sub))
        cw = int(round(30 * self.scale))
        ch = int(round(40 * self.scale))
        canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        yb = int(round(26 * self.scale))
        font = self.font_sub if is_sub else self.font_main
        draw_y = yb + 0.8 * self.scale if is_sub else yb
        self._draw_sym_glyph(sym_name, canvas, int(round(6 * self.scale)), draw_y, rng, font=font)
        bbox = canvas.getbbox()
        cropped = enforce_monochrome_black(canvas.crop(bbox))
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        cropped.save(out_path)
        if sym_name == "alpha" and not is_sub:
            mid_y = yb - BOCHKAS_Y_MID_PT * self.scale + 0.4 * self.scale
            mid_from_bottom_pt = (bbox[3] - mid_y) / self.scale
            pos_val = int(round(BOCHKAS_Y_MID_PT - mid_from_bottom_pt))
        else:
            base_from_bottom_pt = (bbox[3] - yb) / self.scale
            pos_val = -int(round(base_from_bottom_pt))
        return out_path, cropped.size[0] / self.scale, cropped.size[1] / self.scale, pos_val

    def render_symbol_alpha(self, out_path, seed=None):
        return self.render_symbol("alpha", out_path, seed=seed, is_sub=False)

    def render_inline_atom(self, text, out_path, seed=None):
        """Renders an atomic inline text block (e.g. '«e^-»') as one PNG aligned to BOCHKAS baseline."""
        rng = random.Random(seed if seed is not None else make_seed("atom", text))
        pad_x = int(round(12 * self.scale))
        pad_y = int(round(22 * self.scale))
        est_w = max(500, int((len(text) + 4) * 34 * self.scale))
        est_h = int(100 * self.scale)
        canvas = Image.new("RGBA", (est_w, est_h), (0, 0, 0, 0))
        yb = pad_y + int(round(27.25 * self.scale))
        self._draw_term(canvas, pad_x, yb, text, rng)
        bbox = canvas.getbbox()
        cropped = enforce_monochrome_black(canvas.crop(bbox))
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        cropped.save(out_path)
        base_from_bottom_pt = (bbox[3] - yb) / self.scale
        pos_val = -int(round(base_from_bottom_pt))
        return out_path, cropped.size[0] / self.scale, cropped.size[1] / self.scale, pos_val

    def render_underlined_term(self, word, out_path, seed=None):
        """Renders a term in BOCHKAS with an uneven hand-drawn black underline (13-15 px, tilt +-1.5 deg)."""
        rng = random.Random(seed if seed is not None else make_seed("uline", word))
        lvl = self.level
        pad_x = int(round(18 * self.scale))
        pad_y = int(round(22 * self.scale))
        est_w = max(700, int((len(word) + 4) * 34 * self.scale))
        est_h = int(100 * self.scale)
        canvas = Image.new("RGBA", (est_w, est_h), (0, 0, 0, 0))
        yb = pad_y + int(round(27.25 * self.scale))
        self._draw_term(canvas, pad_x, yb, word, rng)
        bb_txt = canvas.getbbox()
        if bb_txt:
            ov_l = rng.uniform(0.3, 1.8) * self.scale * lvl
            ov_r = rng.uniform(0.8, 3.2) * self.scale * lvl
            # Ensure unequal overhang left vs right
            if abs(ov_r - ov_l) < 0.6 * self.scale * lvl:
                ov_r += 0.9 * self.scale * lvl
            ux1 = bb_txt[0] - ov_l
            ux2 = bb_txt[2] + ov_r
            tilt_rad = math.radians(rng.uniform(-1.5, 1.5) * lvl)
            dy_tilt = math.tan(tilt_rad) * (ux2 - ux1) * 0.5
            uy_mid = max(
                yb + rng.uniform(2.6, 3.2) * self.scale,
                float(bb_txt[3]) + rng.uniform(1.2, 1.6) * self.scale,
            )
            uy1 = uy_mid - dy_tilt
            uy2 = uy_mid + dy_tilt
            uw = rng.uniform(9.9, 10.6)
            self._draw_hand_bar(canvas, ux1, uy1, ux2, uy2, uw, rng, kind="uline",
                                allow_overshoot_start=True, allow_overshoot_end=True, min_px=float(STROKE_MIN))
        bbox = canvas.getbbox()
        cropped = enforce_monochrome_black(canvas.crop(bbox))
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        cropped.save(out_path)
        base_from_bottom_pt = (bbox[3] - yb) / self.scale
        pos_val = -int(round(base_from_bottom_pt))
        return out_path, cropped.size[0] / self.scale, cropped.size[1] / self.scale, pos_val

    def render_strike_correction(self, bad_word, good_word, out_path, seed=None):
        """Renders a crossed-out slip (1-2 uneven strokes <= 1.3x text stroke, legible) + intended word."""
        rng = random.Random(seed if seed is not None else make_seed("strike", bad_word, good_word))
        lvl = self.level
        pad_x = int(round(18 * self.scale))
        pad_y = int(round(22 * self.scale))
        est_w = max(900, int((len(bad_word) + len(good_word) + 6) * 34 * self.scale))
        est_h = int(100 * self.scale)
        canvas = Image.new("RGBA", (est_w, est_h), (0, 0, 0, 0))
        yb = pad_y + int(round(27.25 * self.scale))

        bad_end_x = self._draw_term(canvas, pad_x, yb, bad_word, rng)
        bb_bad = canvas.getbbox()
        if bb_bad:
            sx1 = bb_bad[0] - rng.uniform(0.5, 1.5) * self.scale
            sx2 = bb_bad[2] + rng.uniform(0.5, 1.8) * self.scale
            ymid_bad = yb - 9.2 * self.scale
            sw = max(float(STROKE_MIN), 10.2)
            dy1 = rng.uniform(1.8, 3.0) * self.scale
            dy2 = -rng.uniform(1.8, 3.0) * self.scale
            if rng.random() < 0.5:
                dy1, dy2 = -dy1, -dy2
            self._draw_hand_bar(canvas, sx1, ymid_bad + dy1, sx2, ymid_bad + dy2, sw, rng,
                                kind="strike", allow_overshoot_start=True, allow_overshoot_end=True)

        gap_px = (6.5 + rng.uniform(-1.0, 1.5) * lvl) * self.scale
        self._draw_term(canvas, bad_end_x + gap_px, yb, good_word, rng)

        bbox = canvas.getbbox()
        cropped = enforce_monochrome_black(canvas.crop(bbox))
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        cropped.save(out_path)
        base_from_bottom_pt = (bbox[3] - yb) / self.scale
        pos_val = -int(round(base_from_bottom_pt))
        return out_path, cropped.size[0] / self.scale, cropped.size[1] / self.scale, pos_val


class DocxConspectBuilder:
    def __init__(self, core_path=str(CORE_DOCX), attempt_n=None, humanize_level=None):
        self.doc = docx.Document(core_path)
        body = self.doc.paragraphs[0]._element.getparent()
        for p in list(body):
            if p.tag.endswith('p'):
                body.remove(p)

        # Eliminate TimesNewRomanPSMT fallbacks in styles/defaults so 100% of PDF text uses BOCHKAS
        styles_el = self.doc.styles.element
        for rfonts in styles_el.xpath('.//w:rFonts'):
            for attr in ('w:ascii', 'w:hAnsi', 'w:cs', 'w:eastAsia'):
                rfonts.set(qn(attr), 'BOCHKAS')
        for sz_el in styles_el.xpath('.//w:sz | .//w:szCs'):
            sz_el.set(qn('w:val'), '68')

        # Ensure automatic hyphenation in document settings
        settings = self.doc.settings.element
        for el in settings.findall('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}autoHyphenation'):
            settings.remove(el)
        settings.append(parse_xml(f'<w:autoHyphenation {nsdecls("w")} w:val="1"/>'))
        settings.append(parse_xml(f'<w:hyphenationZone {nsdecls("w")} w:val="360"/>'))
        settings.append(parse_xml(f'<w:doNotHyphenateCaps {nsdecls("w")} w:val="0"/>'))

        self.attempt_n = attempt_n if attempt_n is not None else RunManager.get_current_attempt_number()
        self.level = HUMANIZE_LEVEL if humanize_level is None else max(0.0, min(1.0, float(humanize_level)))
        self.img_dir = IMG_ROOT / f"Conspect_IMG--attempt_{self.attempt_n}"
        self.img_dir.mkdir(parents=True, exist_ok=True)
        self.renderer = FormulaRenderer(FONT_PATH, scale=8.0, level=self.level)

        self.para_idx = 0
        self.formula_counter = 0
        self.image_counter = 0
        self.est_y_pt = 25.0
        self.est_page = 1
        self._prev_left_mm = None

    def _next_para_rng(self):
        self.para_idx += 1
        seed = make_seed("para", self.est_page, self.para_idx)
        return random.Random(seed)

    def _advance_page_est(self, delta_pt):
        self.est_y_pt += delta_pt
        if self.est_y_pt > 530.0:
            self.est_page += 1
            self.est_y_pt = 25.0 + (delta_pt % 480.0)

    def _split_runs(self, text):
        """Splits a word/chunk into runs handling subscripts (_), superscripts (^), and Cyrillic vs Latin/digits/punct."""
        if not text:
            return []

        tokens = []
        # Matches optional base token followed by _script or ^script (supporting braced {..} and signed exponents like e^-, 10^-12, t°_выс)
        script_pattern = re.compile(
            r'([A-Za-zА-Яа-яёЁ0-9α-ωΑ-Ω°]+)?(?:_(\{[^{}]+\}|[A-Za-zА-Яа-яёЁ0-9α-ωΑ-Ω+\-]+)|\^(\{[^{}]+\}|[+\-]?[A-Za-zА-Яа-яёЁ0-9α-ωΑ-Ω]+|[+\-]))'
        )

        last_end = 0
        for m in script_pattern.finditer(text):
            start, end = m.span()
            if start > last_end:
                tokens.extend(self._classify_chars(text[last_end:start]))
            base_part = m.group(1) or ""
            sub_raw = m.group(2)
            sup_raw = m.group(3)
            if base_part:
                for b_chunk, b_lang, _ in self._classify_chars(base_part):
                    tokens.append((b_chunk, b_lang, None))
            if sub_raw is not None:
                sub_part = sub_raw[1:-1] if (sub_raw.startswith('{') and sub_raw.endswith('}')) else sub_raw
                for s_chunk, s_lang, _ in self._classify_chars(sub_part):
                    tokens.append((s_chunk, s_lang, 'sub'))
            if sup_raw is not None:
                sup_part = sup_raw[1:-1] if (sup_raw.startswith('{') and sup_raw.endswith('}')) else sup_raw
                for s_chunk, s_lang, _ in self._classify_chars(sup_part):
                    tokens.append((s_chunk, s_lang, 'sup'))
            last_end = end

        if last_end < len(text):
            tokens.extend(self._classify_chars(text[last_end:]))

        return tokens

    def _classify_chars(self, text):
        runs = []
        curr_type = None
        curr_str = []
        n = len(text)

        for idx, ch in enumerate(text):
            is_decimal_comma = (ch == ',' and idx > 0 and idx + 1 < n and text[idx - 1].isdigit() and text[idx + 1].isdigit())
            if '\u0400' <= ch <= '\u04FF':
                ch_type = 'ru'
            elif ch in '.,:;!?' and not is_decimal_comma:
                ch_type = 'punct'
            elif is_decimal_comma or ('a' <= ch <= 'z') or ('A' <= ch <= 'Z') or ('\u0370' <= ch <= '\u03FF') or ('0' <= ch <= '9') or ch in '=+-*/^<>~≈«»·√²³⁴⁵⁶⁷⁸⁹°±|\'"()[]':
                ch_type = 'en'
            else:
                ch_type = curr_type if curr_type and curr_type != 'punct' else 'ru'

            if ch_type != curr_type and curr_str:
                runs.append((''.join(curr_str), curr_type, None))
                curr_str = [ch]
                curr_type = ch_type
            else:
                curr_str.append(ch)
                curr_type = ch_type

        if curr_str:
            runs.append((''.join(curr_str), curr_type, None))
        return runs

    def _add_styled_run(self, p, text, sz="68", pos_pt=0, w_scale="100", spacing_twips="0", vert_align=None):
        run = p.add_run(text)
        rPr = run._element.get_or_add_rPr()
        rPr.append(parse_xml(f'<w:rFonts {nsdecls("w")} w:ascii="BOCHKAS" w:hAnsi="BOCHKAS" w:cs="BOCHKAS"/>'))
        rPr.append(parse_xml(f'<w:sz {nsdecls("w")} w:val="{sz}"/>'))
        rPr.append(parse_xml(f'<w:szCs {nsdecls("w")} w:val="{sz}"/>'))
        if vert_align in ("subscript", "superscript"):
            rPr.append(parse_xml(f'<w:vertAlign {nsdecls("w")} w:val="{vert_align}"/>'))
        if w_scale != "100":
            rPr.append(parse_xml(f'<w:w {nsdecls("w")} w:val="{w_scale}"/>'))
        if spacing_twips != "0":
            rPr.append(parse_xml(f'<w:spacing {nsdecls("w")} w:val="{spacing_twips}"/>'))
        if pos_pt != 0:
            rPr.append(parse_xml(f'<w:position {nsdecls("w")} w:val="{pos_pt}"/>'))
        return run

    def _populate_runs(self, p, text, sz=None, rng=None, state=None, is_heading=False):
        """Populates word-level runs with smooth reproducible human baseline drift, spacing, and sz variation."""
        cfg = HUMANIZE["text"]
        tcfg = RULES_LOCK["typography"]
        if sz is None:
            sz = str(tcfg["sz_base"])
        lvl = self.level
        if rng is None:
            rng = random.Random(make_seed("fallback", text))
        if state is None:
            state = {"word_idx": 0, "walk": 0.0, "err_acc": 0.0}

        # Split by ASCII space and NBSP so breakable and non-breakable spaces get independent width jitter
        pieces = re.split(r'( |\u00A0)', text)
        op_tokens = set('·=+-–:~')

        for idx_p, piece in enumerate(pieces):
            if not piece:
                continue

            if piece in (' ', '\u00A0'):
                prev_tok = pieces[idx_p - 1] if idx_p > 0 else ""
                next_tok = pieces[idx_p + 1] if idx_p + 1 < len(pieces) else ""
                near_op = (prev_tok in op_tokens or next_tok in op_tokens or
                           (prev_tok and prev_tok[-1] in op_tokens) or
                           (next_tok and next_tok[0] in op_tokens))
                max_sp = cfg["operator_space_jitter_twips"] if near_op else cfg["space_jitter_twips"]
                sp_j = int(round(rng.uniform(-max_sp, max_sp) * lvl)) if lvl > 0 else 0
                self._add_styled_run(p, piece, sz=str(sz), pos_pt=0, w_scale="100", spacing_twips=str(sp_j))
                continue

            # Word / token unit: compute smooth baseline drift (sine + walk, reset at para start) + word jitter
            w_i = state["word_idx"]
            state["word_idx"] += 1

            if lvl > 0 and not is_heading:
                walk_step = rng.uniform(-cfg["baseline_walk_step_pt"], cfg["baseline_walk_step_pt"]) * lvl
                state["walk"] = max(-cfg["baseline_walk_amp_pt"] * lvl,
                                    min(cfg["baseline_walk_amp_pt"] * lvl, state["walk"] + walk_step))
                sine_val = cfg["baseline_sine_amp_pt"] * lvl * math.sin(2.0 * math.pi * w_i / cfg["baseline_sine_period_words"])
                drift_pt = max(-1.0 * lvl, min(1.0 * lvl, sine_val + state["walk"]))
                word_jit = rng.uniform(-cfg["word_pos_jitter_pt"], cfg["word_pos_jitter_pt"]) * lvl
                target_pos = max(-1.0, min(1.0, drift_pt + word_jit))
                # Error-diffusion quantization to integer pt {-1, 0, 1} (Pages applies w:position in integer pt)
                state["err_acc"] += target_pos
                pos_pt = int(round(state["err_acc"]))
                pos_pt = max(-1, min(1, pos_pt))
                state["err_acc"] -= pos_pt

                max_wj = cfg["word_spacing_jitter_twips"]
                word_sp_j = int(round(rng.uniform(-max_wj, max_wj) * lvl))
                word_sp_j = max(-2, min(2, word_sp_j))

                if int(sz) == cfg["sz_base"] and rng.random() < cfg["sz_deviate_prob"] * lvl:
                    word_sz = str(rng.choice([c for c in cfg["sz_choices"] if c != cfg["sz_base"]] or [cfg["sz_base"]]))
                else:
                    word_sz = str(sz)
                word_sz = str(max(cfg["sz_min"], min(cfg["sz_max"], int(word_sz))))
            else:
                pos_pt = 0
                word_sp_j = 0
                word_sz = str(sz)

            chunks = self._split_runs(piece)
            n_chunks = len(chunks)
            for idx, (chunk_text, lang, align_mode) in enumerate(chunks):
                next_is_punct = (idx + 1 < n_chunks and chunks[idx + 1][1] == 'punct')
                if align_mode is None and lang == 'ru' and next_is_punct and len(chunk_text) > 1:
                    sub_parts = [(chunk_text[:-1], 'ru', None), (chunk_text[-1], 'punct_lead', None)]
                elif align_mode is None and lang == 'ru' and next_is_punct and len(chunk_text) == 1:
                    sub_parts = [(chunk_text, 'punct_lead', None)]
                else:
                    sub_parts = [(chunk_text, lang, align_mode)]

                for pt_text, pt_lang, pt_align in sub_parts:
                    if pt_align in ('sub', 'sup'):
                        cur_sz = str(tcfg["sz_sub"] if pt_align == 'sub' else tcfg["sz_sup"])
                        sub_sp = str(tcfg["punct_spacing_twips"]) if next_is_punct else str(tcfg["sub_spacing_twips"] + max(-1, min(1, word_sp_j)))
                        va = "subscript" if pt_align == 'sub' else "superscript"
                        self._add_styled_run(p, pt_text, sz=cur_sz, pos_pt=pos_pt, w_scale="100",
                                             spacing_twips=sub_sp, vert_align=va)
                    elif pt_lang == 'ru':
                        # Split out uppercase Cyrillic abbreviations (>= 2 caps like ОДУ, ЗСЭ, ЗСИ, АЧТ) so they don't squish
                        caps_parts = re.split(r'([А-ЯЁ]{2,})', pt_text)
                        for cp in caps_parts:
                            if not cp:
                                continue
                            if re.fullmatch(r'[А-ЯЁ]{2,}', cp):
                                self._add_styled_run(p, cp, sz=word_sz, pos_pt=pos_pt,
                                                     w_scale=str(tcfg["caps_abbr_w_scale"]),
                                                     spacing_twips=str(tcfg["caps_abbr_spacing_twips"] + word_sp_j))
                            else:
                                self._add_styled_run(p, cp, sz=word_sz, pos_pt=pos_pt,
                                                     w_scale=str(tcfg["cyrillic_w_scale"]),
                                                     spacing_twips=str(tcfg["cyrillic_spacing_twips"] + word_sp_j))
                    elif pt_lang in ('punct', 'punct_lead'):
                        sp_p = int(tcfg["punct_spacing_twips"]) + max(-1, min(1, word_sp_j))
                        self._add_styled_run(p, pt_text, sz=word_sz, pos_pt=pos_pt,
                                             w_scale=str(tcfg["punct_w_scale"]),
                                             spacing_twips=str(sp_p))
                    else:
                        self._add_styled_run(p, pt_text, sz=word_sz, pos_pt=pos_pt,
                                             w_scale=str(tcfg["latin_w_scale"]),
                                             spacing_twips=str(tcfg["latin_spacing_twips"] + word_sp_j))

    def add_inline_image(self, p, img_path, width_pt, pos_val=0):
        """Seamless inline image insertion with zero margins and exact baseline alignment."""
        run = p.add_run()
        rPr = run._element.get_or_add_rPr()
        rPr.append(parse_xml(f'<w:rFonts {nsdecls("w")} w:ascii="BOCHKAS" w:hAnsi="BOCHKAS" w:cs="BOCHKAS"/>'))
        if pos_val != 0:
            rPr.append(parse_xml(f'<w:position {nsdecls("w")} w:val="{pos_val}"/>'))
        run.add_picture(str(img_path), width=Pt(width_pt))

        for inline in run._element.xpath('.//wp:inline'):
            inline.set('distT', '0')
            inline.set('distB', '0')
            inline.set('distL', '0')
            inline.set('distR', '0')
        return run

    @staticmethod
    def _safe_slug(s):
        slug = re.sub(r'[^a-zA-Z0-9а-яА-ЯёЁα-ωΑ-Ω_]', '', s)
        return slug[:24] or "expr"

    def _next_formula_meta(self, key_text, prefix="formula"):
        self.formula_counter += 1
        occ = self.formula_counter
        seed = make_seed(prefix, key_text, occ)
        slug = self._safe_slug(key_text)
        out_path = self.img_dir / f"{prefix}_{occ:03d}_{slug}.png"
        return out_path, seed

    def _render_line_content(self, p, line_text, rng=None, is_heading=False):
        """Renders text and inline {frac:...}, {sqrt:...}, {sqrtfrac:...}, {expr:...}, {box:...}, {sym:...}, {uline:...}, {strike:...} tokens."""
        state = {"word_idx": 0, "walk": 0.0, "err_acc": 0.0}
        tokens = split_balanced_tokens(line_text)
        for token in tokens:
            if token.startswith('{frac:') and token.endswith('}'):
                inner = token[6:-1]
                num_den = inner.split('/', 1)
                num = num_den[0].strip()
                den = num_den[1].strip() if len(num_den) > 1 else "1"
                out_path, seed = self._next_formula_meta(inner, "formula")
                _, w_pt, _, pos_val = self.renderer.render_fraction(num, den, out_path, seed=seed)
                self.add_inline_image(p, out_path, w_pt, pos_val)

            elif token.startswith('{sqrtfrac:') and token.endswith('}'):
                inner = token[10:-1]
                num_den = inner.split('/', 1)
                num = num_den[0].strip()
                den = num_den[1].strip() if len(num_den) > 1 else "1"
                out_path, seed = self._next_formula_meta(f"sqrtfrac_{inner}", "formula")
                _, w_pt, _, pos_val = self.renderer.render_sqrt_fraction(num, den, out_path, seed=seed)
                self.add_inline_image(p, out_path, w_pt, pos_val)

            elif token.startswith('{sqrt:') and token.endswith('}'):
                inner = token[6:-1].strip()
                out_path, seed = self._next_formula_meta(f"sqrt_{inner}", "formula")
                _, w_pt, _, pos_val = self.renderer.render_sqrt(inner, out_path, seed=seed)
                self.add_inline_image(p, out_path, w_pt, pos_val)

            elif token.startswith('{expr:') and token.endswith('}'):
                inner = token[6:-1].strip()
                out_path, seed = self._next_formula_meta(f"expr_{inner}", "formula")
                _, w_pt, _, pos_val = self.renderer.render_expr(inner, out_path, seed=seed, box=False)
                self.add_inline_image(p, out_path, w_pt, pos_val)

            elif token.startswith('{box:') and token.endswith('}'):
                inner = token[5:-1].strip()
                out_path, seed = self._next_formula_meta(f"box_{inner}", "formula")
                _, w_pt, _, pos_val = self.renderer.render_expr(inner, out_path, seed=seed, box=True)
                self.add_inline_image(p, out_path, w_pt, pos_val)

            elif token.startswith('{sym:') and token.endswith('}'):
                sym_name = token[5:-1].strip()
                if sym_name == "epsilon":
                    out_path, seed = self._next_formula_meta("sym_epsilon", "formula")
                    _, w_pt, _, pos_val = self.renderer.render_symbol_epsilon(out_path, seed=seed)
                    self.add_inline_image(p, out_path, w_pt, pos_val)
                elif sym_name == "approx":
                    out_path, seed = self._next_formula_meta("sym_approx", "formula")
                    _, w_pt, _, pos_val = self.renderer.render_symbol_approx(out_path, seed=seed)
                    self.add_inline_image(p, out_path, w_pt, pos_val)
                elif sym_name in ("alpha", "n", "rho"):
                    out_path, seed = self._next_formula_meta(f"sym_{sym_name}", "formula")
                    _, w_pt, _, pos_val = self.renderer.render_symbol(sym_name, out_path, seed=seed)
                    self.add_inline_image(p, out_path, w_pt, pos_val)
                else:
                    sym_path = SYMBOL_BANK / f"sym_{sym_name}.png"
                    if sym_path.exists():
                        self.add_inline_image(p, sym_path, width_pt=12.5, pos_val=2)

            elif token.startswith('{vec:') and token.endswith('}'):
                out_path, seed = self._next_formula_meta(f"vec_{token[5:-1]}", "formula")
                _, w_pt, _, pos_val = self.renderer.render_inline_atom(token, out_path, seed=seed)
                self.add_inline_image(p, out_path, w_pt, pos_val)

            elif token.startswith('{uline:') and token.endswith('}'):
                word = token[7:-1].strip()
                out_path, seed = self._next_formula_meta(f"uline_{word}", "trace_uline")
                _, w_pt, _, pos_val = self.renderer.render_underlined_term(word, out_path, seed=seed)
                self.add_inline_image(p, out_path, w_pt, pos_val)

            elif token.startswith('{strike:') and token.endswith('}'):
                inner = token[8:-1]
                bad, good = (inner.split('|', 1) + [""])[:2]
                out_path, seed = self._next_formula_meta(f"strike_{bad}_{good}", "trace_strike")
                _, w_pt, _, pos_val = self.renderer.render_strike_correction(bad.strip(), good.strip(), out_path, seed=seed)
                self.add_inline_image(p, out_path, w_pt, pos_val)

            else:
                if token:
                    atom_pat = r'(«e\^-»|_n(?![A-Za-zА-Яа-яёЁ0-9])|(?<![A-Za-zА-Яа-яёЁ_])n(?![A-Za-zА-Яа-яёЁ0-9])|[αρ])'
                    for sub_tok in re.split(atom_pat, token):
                        if not sub_tok:
                            continue
                        if sub_tok == '«e^-»':
                            out_path, seed = self._next_formula_meta("atom_eminus", "formula")
                            _, w_pt, _, pos_val = self.renderer.render_inline_atom("«e^-»", out_path, seed=seed)
                            self.add_inline_image(p, out_path, w_pt, pos_val)
                        elif sub_tok == '_n':
                            out_path, seed = self._next_formula_meta("sym_n_sub", "formula")
                            _, w_pt, _, pos_val = self.renderer.render_symbol("n", out_path, seed=seed, is_sub=True)
                            self.add_inline_image(p, out_path, w_pt, pos_val)
                        elif sub_tok in ('α', 'n', 'ρ'):
                            sname = {'α': 'alpha', 'n': 'n', 'ρ': 'rho'}[sub_tok]
                            out_path, seed = self._next_formula_meta(f"sym_{sname}", "formula")
                            _, w_pt, _, pos_val = self.renderer.render_symbol(sname, out_path, seed=seed)
                            self.add_inline_image(p, out_path, w_pt, pos_val)
                        else:
                            self._populate_runs(p, sub_tok, rng=rng, state=state, is_heading=is_heading)

    def _pick_left_jitter_mm(self, rng, is_heading=False):
        cfg = HUMANIZE["text"]
        if is_heading:
            lo, hi = cfg["heading_jitter_mm_range"]
        else:
            lo, hi = cfg.get("left_jitter_mm_range", LEFT_DRIFT["mu_range_mm"])

        if self.level <= 0.0:
            val = (lo + hi) * 0.35
        else:
            val = rng.uniform(lo, hi)
            if self._prev_left_mm is not None and not is_heading:
                min_diff = cfg["left_jitter_min_diff_mm"]
                for _ in range(12):
                    if abs(val - self._prev_left_mm) >= min_diff:
                        break
                    val = rng.uniform(lo, hi)
                if abs(val - self._prev_left_mm) < min_diff:
                    val = hi if (self._prev_left_mm - lo) < (hi - self._prev_left_mm) else lo
        self._prev_left_mm = val
        return val

    def add_paragraph(self, raw_text="", is_heading=False, align=WD_ALIGN_PARAGRAPH.LEFT,
                      apply_jitter=True, space_before=40, space_after=40,
                      keep_next=False, keep_lines=False, page_break_before=False,
                      override_left_twips=None, override_line_spacing=None,
                      override_right_twips=None):
        rng = self._next_para_rng()
        p = self.doc.add_paragraph()
        p.alignment = align
        pPr = p._element.get_or_add_pPr()
        cfg = HUMANIZE["text"]

        has_inline_math = any(tag in raw_text for tag in ('{frac:', '{sqrtfrac:', '{expr:', '{box:'))

        r_attr = f' w:right="{int(override_right_twips)}"' if (override_right_twips and align != WD_ALIGN_PARAGRAPH.CENTER) else ''

        if override_left_twips is not None and align != WD_ALIGN_PARAGRAPH.CENTER:
            clamped_tw = max(0, int(override_left_twips))
            pPr.append(parse_xml(f'<w:ind {nsdecls("w")} w:left="{clamped_tw}"{r_attr}/>'))
        elif is_heading and align != WD_ALIGN_PARAGRAPH.CENTER:
            jitter_mm = self._pick_left_jitter_mm(rng, is_heading=True)
            jitter_twips = int(round(jitter_mm * 56.69))
            pPr.append(parse_xml(f'<w:ind {nsdecls("w")} w:left="{jitter_twips}"{r_attr}/>'))
        elif apply_jitter and raw_text.strip() and align != WD_ALIGN_PARAGRAPH.CENTER:
            jitter_left_mm = self._pick_left_jitter_mm(rng, is_heading=False)
            jitter_left = int(round(jitter_left_mm * 56.69))
            fl_lo, fl_hi = cfg["first_line_jitter_mm_range"]
            jitter_first = int(round(rng.uniform(fl_lo, fl_hi) * self.level * 56.69)) if self.level > 0 else 0
            if jitter_left + jitter_first < 0:
                jitter_first = -jitter_left
            pPr.append(parse_xml(f'<w:ind {nsdecls("w")} w:left="{jitter_left}" w:firstLine="{jitter_first}"{r_attr}/>'))

        if keep_next or is_heading:
            pPr.append(parse_xml(f'<w:keepNext {nsdecls("w")}/>'))
        if keep_lines or is_heading:
            pPr.append(parse_xml(f'<w:keepLines {nsdecls("w")}/>'))
        if page_break_before:
            pPr.append(parse_xml(f'<w:pageBreakBefore {nsdecls("w")}/>'))

        eff_before = max(space_before, 120) if has_inline_math else space_before
        eff_after = max(space_after, 120) if has_inline_math else space_after

        if override_line_spacing is not None:
            eff_line = str(override_line_spacing)
        elif has_inline_math:
            eff_line = str(cfg["formula_line_spacing"])
        else:
            l_lo, l_hi = cfg["line_spacing_range"]
            if self.level > 0:
                span = (l_hi - l_lo) * self.level
                center = 192.5
                v_lo = max(l_lo, int(math.floor(center - span / 2.0)))
                v_hi = min(l_hi, int(math.ceil(center + span / 2.0)))
                eff_line = str(rng.randint(v_lo, v_hi))
            else:
                eff_line = "192"

        pPr.append(parse_xml(f'<w:spacing {nsdecls("w")} w:before="{eff_before}" w:after="{eff_after}" w:line="{eff_line}" w:lineRule="auto"/>'))
        pPr.append(parse_xml(f'<w:rPr {nsdecls("w")}><w:rFonts w:ascii="BOCHKAS" w:hAnsi="BOCHKAS" w:cs="BOCHKAS"/><w:sz w:val="68"/><w:szCs w:val="68"/></w:rPr>'))

        est_lines = max(1, math.ceil(len(raw_text) / 36.0))
        self._advance_page_est(est_lines * (38.0 if has_inline_math else 25.5) + (eff_before + eff_after) / 20.0)

        if not raw_text:
            return p

        formatted_text = TextPostProcessor.format_punctuation(raw_text)
        self._render_line_content(p, formatted_text, rng=rng, is_heading=is_heading)
        return p

    def add_fraction_formula(self, left_text, num_text, den_text, right_text="",
                             space_before=160, space_after=160, keep_next=False, box_whole=False):
        """Renders stacked fraction formulas inline with balanced operator spacing and collision-free margins."""
        processed_right = right_text
        m_sec = re.search(r'([=+~])\s*([A-Za-z0-9α-ωΑ-Ω_()²³⁴·\s]+)\s*/\s*([A-Za-z0-9α-ωΑ-Ω_²³⁴()·\s]+)(\s*.*)', right_text)
        if m_sec and '{frac:' not in right_text and 'd · cos' not in right_text:
            prefix = m_sec.group(1)
            sec_num = m_sec.group(2).strip()
            sec_den = m_sec.group(3).strip()
            suffix = m_sec.group(4)
            processed_right = f" {prefix} {{frac:{sec_num}/{sec_den}}}{suffix}"
        elif '= k / (d · cos φ)' in right_text:
            processed_right = " = {frac:k/(d · cos φ)}"

        if processed_right:
            stripped = processed_right.lstrip()
            if stripped.startswith((')', ',', '.', ';', '²', '³')):
                right_part = stripped
            else:
                right_part = ' ' + stripped
        else:
            right_part = ""

        if box_whole:
            formula_line = f"{{box:{left_text}{{frac:{num_text}/{den_text}}}{right_part}}}"
        else:
            formula_line = f"{left_text}{{frac:{num_text}/{den_text}}}{right_part}"
        return self.add_paragraph(
            formula_line,
            apply_jitter=True,
            space_before=space_before,
            space_after=space_after,
            keep_next=keep_next,
            keep_lines=True,
        )

    @staticmethod
    def compute_diagram_insert_spec(img_name, im_w, im_h, width_inches=None, level=None):
        """Deterministically computes (w_frac, eff_w_in, eff_w_pt, eff_scale, is_wide) for a diagram."""
        cfg = HUMANIZE["diagram"]
        icfg = RULES_LOCK["images"]
        lvl = HUMANIZE_LEVEL if level is None else float(level)
        aspect = im_w / float(max(1, im_h))
        is_wide = aspect >= float(icfg["wide_aspect_threshold"])
        max_w_in = float(icfg["insert_width_inches"])
        base_w_in = min(float(max_w_in if width_inches is None else width_inches), max_w_in)
        if is_wide:
            w_frac = 1.0
        elif lvl > 0:
            rng = random.Random(make_seed("img_scale", img_name))
            lo_f, hi_f = cfg["insert_width_frac_range"]
            eff_lo = 1.0 - (1.0 - lo_f) * lvl
            w_frac = rng.uniform(eff_lo, hi_f)
        else:
            w_frac = 1.0
        eff_w_in = base_w_in * w_frac
        eff_w_pt = eff_w_in * 72.0
        eff_scale = im_w / max(1e-6, eff_w_pt)
        return w_frac, eff_w_in, eff_w_pt, eff_scale, is_wide

    def add_image(self, img_path, width_inches=None, keep_next=False):
        """Image insertion with reproducible width (94-100%, forced 100% for wide >=2.5:1 schemes & tables), slight left bias (0-6 pt), and ±1.5 pt margin jitter."""
        self.image_counter += 1
        img_name = Path(img_path).name
        rng = random.Random(make_seed("img_place", self.image_counter, img_name))
        cfg = HUMANIZE["diagram"]
        icfg = RULES_LOCK["images"]
        pcfg = RULES_LOCK["page"]
        lvl = self.level

        with Image.open(img_path) as im_sz:
            im_w, im_h = im_sz.size
        w_frac, eff_w_in, eff_w_pt, _, is_wide = self.compute_diagram_insert_spec(
            img_name, im_w, im_h, width_inches=width_inches, level=lvl
        )
        json_p = Path(img_path).with_suffix(".json")
        if json_p.exists():
            try:
                jmeta = json.loads(json_p.read_text(encoding="utf-8"))
                if "insert_width_frac" in jmeta:
                    w_frac = float(jmeta["insert_width_frac"])
                    max_w_in = float(icfg["insert_width_inches"])
                    base_w_in = min(float(max_w_in if width_inches is None else width_inches), max_w_in)
                    eff_w_in = base_w_in * w_frac
                    eff_w_pt = eff_w_in * 72.0
                    if jmeta.get("extra", {}).get("is_table"):
                        is_wide = True
            except Exception:
                pass

        p = self.doc.add_paragraph()
        pPr = p._element.get_or_add_pPr()

        usable_w_pt = float(pcfg["usable_width_pt"])
        if lvl > 0 and not is_wide:
            sh_lo, sh_hi = cfg["insert_left_shift_pt_range"]
            shift_pt = rng.uniform(sh_lo, sh_hi) * lvl
            center_left_pt = max(0.0, (usable_w_pt - eff_w_pt) / 2.0 - shift_pt)
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            pPr.append(parse_xml(f'<w:ind {nsdecls("w")} w:left="{int(round(center_left_pt * 20))}"/>'))
        else:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER

        if keep_next:
            pPr.append(parse_xml(f'<w:keepNext {nsdecls("w")}/>'))

        sp_jit = int(round(rng.uniform(-cfg["image_spacing_jitter_pt"], cfg["image_spacing_jitter_pt"]) * 20 * lvl)) if lvl > 0 else 0
        sp_before = max(120, 180 + sp_jit)
        sp_after = max(160, 240 + (int(round(rng.uniform(-30, 30) * lvl)) if lvl > 0 else 0))

        # NO w:line="192" so Pages respects true image height
        sz_sp = int(RULES_LOCK["typography"]["sz_spacer"])
        pPr.append(parse_xml(f'<w:spacing {nsdecls("w")} w:before="{sp_before}" w:after="{sp_after}"/>'))
        pPr.append(parse_xml(f'<w:rPr {nsdecls("w")}><w:rFonts w:ascii="BOCHKAS" w:hAnsi="BOCHKAS" w:cs="BOCHKAS"/><w:sz w:val="{sz_sp}"/><w:szCs w:val="{sz_sp}"/></w:rPr>'))
        run = p.add_run()
        rPr = run._element.get_or_add_rPr()
        rPr.append(parse_xml(f'<w:rFonts {nsdecls("w")} w:ascii="BOCHKAS" w:hAnsi="BOCHKAS" w:cs="BOCHKAS"/>'))
        run.add_picture(str(img_path), width=Inches(eff_w_in))

        est_h_pt = eff_w_pt * (im_h / float(max(1, im_w)))
        self._advance_page_est(est_h_pt + (sp_before + sp_after) / 20.0)
        return p

    def save(self, output_path):
        self.doc.save(str(output_path))
        print(f"Saved docx to {output_path}")


class PdfConverter:
    @staticmethod
    def docx_to_pdf(docx_path, pdf_path):
        docx_abs = os.path.abspath(str(docx_path))
        pdf_abs = os.path.abspath(str(pdf_path))

        # Ensure Pages closes cleanly even if previously stuck
        script = f'''
        tell application "Pages"
            set d to open POSIX file "{docx_abs}"
            export d to POSIX file "{pdf_abs}" as PDF
            close d saving no
        end tell
        '''
        res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"Pages conversion failed: {res.stderr}")

        if not os.path.exists(pdf_abs):
            raise FileNotFoundError(f"PDF output not found at {pdf_abs}")

        doc = pymupdf.open(pdf_abs)
        page_count = len(doc)
        print(f"Successfully converted to PDF: {pdf_abs} ({page_count} pages)")
        return pdf_abs
