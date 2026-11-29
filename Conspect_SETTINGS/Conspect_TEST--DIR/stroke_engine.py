import hashlib
import json
import math
import os
import random
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw

RULES_LOCK_PATH = Path(__file__).resolve().parent / "rules_lock.json"
RULES_LOCK = json.loads(RULES_LOCK_PATH.read_text(encoding="utf-8"))
SETTINGS_DIR = RULES_LOCK_PATH.parent.parent


def load_user_settings():
    """Loads USER_SETTINGS.default.txt and overrides from Conspect_USER_SETTINGS.txt if present."""
    parsed = {}
    for fname in ("USER_SETTINGS.default.txt", "Conspect_USER_SETTINGS.txt"):
        fp = SETTINGS_DIR / fname
        if not fp.exists():
            continue
        for raw_line in fp.read_text(encoding="utf-8").splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if not line or "=" not in line:
                continue
            k, v = line.split("=", 1)
            key = k.strip().upper()
            val_s = v.strip()
            try:
                if "." in val_s:
                    parsed[key] = float(val_s)
                else:
                    parsed[key] = int(val_s)
            except ValueError:
                parsed[key] = val_s
    return parsed


USER_SETTINGS = load_user_settings()

SCALE = float(USER_SETTINGS.get("SCALE", RULES_LOCK["images"]["scale"]))
STROKE_MIN = int(USER_SETTINGS.get("STROKE_MIN_PX", RULES_LOCK["images"]["stroke_min_px"]))
STROKE_AUX_MIN = int(USER_SETTINGS.get("STROKE_AUX_MIN_PX", RULES_LOCK["images"].get("stroke_aux_min_px", 7)))
STROKE_MAIN = int(USER_SETTINGS.get("STROKE_MAIN_PX", RULES_LOCK["images"]["stroke_main_px"]))
STROKE_AUX = int(USER_SETTINGS.get("STROKE_AUX_PX", RULES_LOCK["images"].get("stroke_aux_px", 8)))
STROKE_BOLD = int(USER_SETTINGS.get("STROKE_BOLD_PX", RULES_LOCK["images"]["stroke_bold_px"]))
STROKE_MIN_PT = float(USER_SETTINGS.get("STROKE_MIN_PT", RULES_LOCK["images"].get("stroke_min_pt", 1.28)))
STROKE_AUX_MIN_PT = float(USER_SETTINGS.get("STROKE_AUX_MIN_PT", RULES_LOCK["images"].get("stroke_aux_min_pt", 0.90)))
STROKE_MAIN_PT = float(USER_SETTINGS.get("STROKE_MAIN_PT", RULES_LOCK["images"].get("stroke_main_pt", 1.42)))
STROKE_AUX_PT = float(USER_SETTINGS.get("STROKE_AUX_PT", RULES_LOCK["images"].get("stroke_aux_pt", 1.06)))
STROKE_BOLD_PT = float(USER_SETTINGS.get("STROKE_BOLD_PT", RULES_LOCK["images"].get("stroke_bold_pt", 1.60)))
STROKE_PRINT_MIN_PT = float(USER_SETTINGS.get("STROKE_PRINT_MIN_PT", RULES_LOCK["qa"].get("stroke_print_min_pt", 0.90)))
CANVAS_MARGIN_PX = int(RULES_LOCK["images"]["canvas_margin_px"])
DEFAULT_BASE_SEED = int(USER_SETTINGS.get("BASE_SEED", RULES_LOCK["base_seed"]))

AUX_KINDS = {"dash", "hatch", "tick", "grid", "leader", "table_inner", "aux"}
BOLD_KINDS = {"bold", "accent"}

DEFAULT_IMAGES_HUMANIZE = RULES_LOCK["humanize"]["images"]


def make_seed(*parts, base_seed=DEFAULT_BASE_SEED):
    key = ":".join(str(p) for p in parts)
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") ^ int(base_seed)


def enforce_monochrome_black(img):
    """Forces RGB=(0,0,0) on every pixel while preserving the anti-aliased alpha channel."""
    arr = np.array(img.convert("RGBA"))
    arr[:, :, 0] = 0
    arr[:, :, 1] = 0
    arr[:, :, 2] = 0
    return Image.fromarray(arr, mode="RGBA")


def _parse_env_disabled():
    raw = os.environ.get("HUMANIZE_DISABLE", "").strip()
    if not raw:
        return set()
    return {x.strip() for x in raw.split(",") if x.strip()}


class StrokeEngine:
    """
    Unified 2x-supersampled LANCZOS monochrome stroke renderer.
    Pipeline per stroke:
      1. Ideal geometry in pt (no noise).
      2. Resample path at ~0.5 pt (<= w/4 px).
      3. Smooth 1D normal displacement n(s) from 2-3 sinusoids (20-80 pt) + weak (5-10 pt).
      4. Pressure profile p(s): start boost +10-15%, end taper to 85% over last 10-20%, slow mod ±4-6%.
         Final width w(s) = max(STROKE_MIN, base * p(s)).
      5. Render variable-width ribbon polygon + round endcaps at 2x supersampling, LANCZOS downsample,
         and force RGB=(0,0,0) with alpha only.
      6. Overshoot 0.3-1.5 pt / occasional undershoot -0.5 pt (1/8 strokes) + subtle end bend.
    """

    def __init__(self, canvas=None, scale=SCALE, level=None, config=None,
                 disabled_params=None, margin_px=CANVAS_MARGIN_PX, figure_id="fig"):
        self.canvas = canvas
        self.scale = float(scale)
        if level is None:
            level = float(os.environ.get("HUMANIZE_LEVEL", RULES_LOCK["humanize_level_default"]))
        self.level = max(0.0, min(1.0, float(level)))
        self.config = config if config is not None else DEFAULT_IMAGES_HUMANIZE
        self.disabled_params = set(_parse_env_disabled())
        if disabled_params:
            self.disabled_params.update(disabled_params)
        self.margin_px = int(margin_px)
        self.figure_id = str(figure_id)
        self.records = []

    def is_enabled(self, name):
        if name in self.disabled_params:
            return False
        val = self.config.get(name)
        if isinstance(val, dict) and val.get("enabled") is False:
            return False
        return True

    def make_rng(self, element_id, occurrence_idx=0, seed=None):
        if isinstance(seed, random.Random):
            return seed
        if seed is not None:
            return random.Random(seed)
        return random.Random(make_seed(self.figure_id, element_id, occurrence_idx))

    @staticmethod
    def _polyline_cumlen(pts):
        cum = [0.0]
        for i in range(len(pts) - 1):
            cum.append(cum[-1] + math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]))
        return cum

    @staticmethod
    def _apply_endpoints_ext(pts, ext_start, ext_end):
        out = list(pts)
        if len(out) < 2:
            return out
        if abs(ext_start) > 1e-6:
            dx = out[1][0] - out[0][0]
            dy = out[1][1] - out[0][1]
            d = math.hypot(dx, dy)
            if d > 1e-6:
                ux, uy = dx / d, dy / d
                if ext_start > 0:
                    out[0] = (out[0][0] - ux * ext_start, out[0][1] - uy * ext_start)
                else:
                    # Undershoot trims from start inward
                    trim = min(-ext_start, max(0.0, d * 0.35))
                    out[0] = (out[0][0] + ux * trim, out[0][1] + uy * trim)
        if abs(ext_end) > 1e-6:
            dx = out[-1][0] - out[-2][0]
            dy = out[-1][1] - out[-2][1]
            d = math.hypot(dx, dy)
            if d > 1e-6:
                ux, uy = dx / d, dy / d
                if ext_end > 0:
                    out[-1] = (out[-1][0] + ux * ext_end, out[-1][1] + uy * ext_end)
                else:
                    trim = min(-ext_end, max(0.0, d * 0.35))
                    out[-1] = (out[-1][0] - ux * trim, out[-1][1] - uy * trim)
        return out

    @staticmethod
    def _resample_pt(pts, step_pt=0.45):
        if len(pts) < 2:
            return list(pts), [0.0]
        cum = StrokeEngine._polyline_cumlen(pts)
        total = cum[-1]
        if total < 1e-6:
            return [pts[0], pts[-1]], [0.0, 0.0]
        n_steps = max(4, int(math.ceil(total / max(0.15, step_pt))))
        out = []
        s_vals = []
        seg_idx = 0
        for k in range(n_steps + 1):
            target_s = total * (k / float(n_steps))
            while seg_idx < len(cum) - 2 and cum[seg_idx + 1] < target_s:
                seg_idx += 1
            s0, s1 = cum[seg_idx], cum[seg_idx + 1]
            seg_len = max(1e-9, s1 - s0)
            f = max(0.0, min(1.0, (target_s - s0) / seg_len))
            x = pts[seg_idx][0] + (pts[seg_idx + 1][0] - pts[seg_idx][0]) * f
            y = pts[seg_idx][1] + (pts[seg_idx + 1][1] - pts[seg_idx][1]) * f
            out.append((x, y))
            s_vals.append(target_s)
        return out, s_vals

    @staticmethod
    def _compute_normals(pts):
        n = len(pts)
        normals = []
        for i in range(n):
            i0 = max(0, i - 1)
            i1 = min(n - 1, i + 1)
            dx = pts[i1][0] - pts[i0][0]
            dy = pts[i1][1] - pts[i0][1]
            d = math.hypot(dx, dy)
            if d < 1e-9:
                normals.append((0.0, -1.0))
            else:
                normals.append((-dy / d, dx / d))
        return normals

    def _compute_wobble(self, s_vals, total_len, kind, rng):
        n = len(s_vals)
        if self.level <= 0.0 or not self.is_enabled("wobble") or total_len < 1e-6:
            return [0.0] * n

        amp_lo, amp_hi = self.config.get("wobble_amp_pt", (0.3, 1.0))
        lam_lo, lam_hi = self.config.get("wobble_wavelength_pt", (20.0, 80.0))
        mlam_lo, mlam_hi = self.config.get("wobble_micro_wavelength_pt", (5.0, 10.0))
        m_wt = self.config.get("wobble_micro_weight", 0.10)

        if kind in ("vector", "ray"):
            target_amp = rng.uniform(amp_lo, min(amp_hi, 0.72)) * self.level
        elif kind in ("spring", "curve", "glyph"):
            target_amp = rng.uniform(amp_lo, min(amp_hi, 0.65)) * self.level
        elif kind in ("arrow_barb",):
            target_amp = rng.uniform(0.18, 0.40) * self.level
        else:
            target_amp = rng.uniform(max(amp_lo, 0.40), amp_hi) * self.level

        k_waves = rng.choice((2, 3))
        waves = []
        for _ in range(k_waves):
            waves.append((
                rng.uniform(0.55, 1.0),
                rng.uniform(lam_lo, lam_hi),
                rng.uniform(0.0, 2.0 * math.pi),
            ))
        lam_m = rng.uniform(mlam_lo, mlam_hi)
        phi_m = rng.uniform(0.0, 2.0 * math.pi)
        amp_m = rng.uniform(0.6, 1.0) * m_wt * math.sqrt(sum(a * a for a, _, _ in waves))

        raw = []
        for s in s_vals:
            v = sum(a * math.sin(2.0 * math.pi * s / lam + ph) for a, lam, ph in waves)
            v += amp_m * math.sin(2.0 * math.pi * s / lam_m + phi_m)
            raw.append(v)

        # Normalize relative to wave RMS so amplitude stays cleanly inside [0.3, 1.0] * level pt
        rms_theory = math.sqrt(0.5 * sum(a * a for a, _, _ in waves) + 0.5 * amp_m * amp_m)
        scale_f = target_amp / max(1e-6, rms_theory * 1.35)
        disp = [v * scale_f for v in raw]

        # Enforce angle & endpoint stability for straight-like lines, vectors, and rays
        if kind in ("vector", "ray"):
            # Keep endpoints tightly anchored so physics angle <= 1 deg and endpoint shift <= 1 pt
            d0, d1 = disp[0], disp[-1]
            max_end = min(0.28 * self.level, 0.35 * total_len * math.tan(math.radians(0.6)))
            c0 = max(-max_end, min(max_end, d0 * 0.25))
            c1 = max(-max_end, min(max_end, d1 * 0.25))
            if total_len > 1e-6:
                for i, s in enumerate(s_vals):
                    t = s / total_len
                    disp[i] -= (1.0 - t) * (d0 - c0) + t * (d1 - c1)
                # Ensure visible gentle camber if subtraction flattened a short wave
                peak = max(abs(x) for x in disp)
                min_vis = 0.20 * self.level
                if total_len >= 12.0 and peak < min_vis:
                    sign = 1.0 if rng.random() < 0.5 else -1.0
                    for i, s in enumerate(s_vals):
                        t = s / total_len
                        disp[i] += sign * target_amp * 0.65 * math.sin(math.pi * t)
        elif kind in ("line", "axis", "bar", "uline", "strike", "box_edge", "dash", "hatch", "bracket", "tick", "grid", "leader", "table_outer", "table_inner", "bold"):
            # Keep endpoint drift <= 0.45 * level pt while preserving 0.2-1.0 pt mid deviation
            d0, d1 = disp[0], disp[-1]
            max_end = 0.42 * self.level
            c0 = max(-max_end, min(max_end, d0))
            c1 = max(-max_end, min(max_end, d1))
            if (abs(d0 - c0) > 1e-6 or abs(d1 - c1) > 1e-6) and total_len > 1e-6:
                for i, s in enumerate(s_vals):
                    t = s / total_len
                    disp[i] -= (1.0 - t) * (d0 - c0) + t * (d1 - c1)
            # Guarantee measurable straightness deviation >= 0.22 pt on long lines at default level
            if total_len >= 18.0 and kind in ("line", "axis", "bar", "box_edge", "uline", "strike", "table_outer", "table_inner", "leader", "grid", "bold"):
                # Max deviation from chord connecting disp[0]..disp[-1]
                chord_devs = [abs(disp[i] - ((1.0 - s_vals[i] / total_len) * disp[0] + (s_vals[i] / total_len) * disp[-1]))
                              for i in range(n)]
                peak_dev = max(chord_devs) if chord_devs else 0.0
                floor_dev = 0.38 * self.level
                if peak_dev < floor_dev:
                    sign = 1.0 if rng.random() < 0.5 else -1.0
                    add_amp = min(0.85 * self.level, floor_dev - peak_dev + 0.15 * self.level)
                    for i, s in enumerate(s_vals):
                        t = s / total_len
                        disp[i] += sign * add_amp * math.sin(math.pi * t)

        # Subtle start/end bend (hand pen touch / flick)
        if self.is_enabled("end_bend") and kind not in ("vector", "ray", "circle", "dot", "glyph") and total_len >= 6.0:
            eb_lo, eb_hi = self.config.get("end_bend_pt", (0.15, 0.40))
            b0 = rng.choice((-1.0, 1.0)) * rng.uniform(eb_lo, eb_hi) * self.level
            b1 = rng.choice((-1.0, 1.0)) * rng.uniform(eb_lo, eb_hi) * self.level
            for i, s in enumerate(s_vals):
                t = s / total_len
                if t < 0.12:
                    u = (0.12 - t) / 0.12
                    disp[i] += b0 * (u * u)
                elif t > 0.88:
                    u = (t - 0.88) / 0.12
                    disp[i] += b1 * (u * u)

        if kind in ("line", "axis", "bar", "box_edge", "uline", "strike", "table_outer", "table_inner", "leader", "grid", "bold"):
            cap = min(0.95, 1.45 * self.level) if self.level > 0 else 0.0
            disp = [max(-cap, min(cap, d)) for d in disp]

        return disp

    def _compute_widths(self, s_vals, total_len, base_px, kind, rng, min_px=None):
        default_floor = float(STROKE_AUX_MIN) if kind in AUX_KINDS else float(STROKE_MIN)
        print_floor_px = max(1.0, STROKE_PRINT_MIN_PT * self.scale - 0.5)
        floor_px = max(print_floor_px, default_floor if min_px is None else float(min_px))
        base = max(floor_px, float(base_px))
        n = len(s_vals)
        if self.level <= 0.0 or not self.is_enabled("pressure") or total_len < 1e-6:
            return [base] * n

        pcfg = self.config.get("pressure", {})
        sb_cfg = min(0.06, float(pcfg.get("start_boost", 0.055)))
        et_cfg = min(0.10, float(pcfg.get("end_taper", 0.10)))
        ef_lo, ef_hi = pcfg.get("end_taper_frac", (0.12, 0.18))
        sm_cfg = min(0.05, float(pcfg.get("slow_mod", 0.035)))

        sb_on = self.is_enabled("start_boost")
        et_on = self.is_enabled("end_taper")
        sm_on = self.is_enabled("slow_mod")

        sb = min(0.06, rng.uniform(sb_cfg * 0.70, sb_cfg)) if sb_on else 0.0
        et = min(0.10, rng.uniform(et_cfg * 0.75, et_cfg)) if et_on else 0.0
        taper_frac = rng.uniform(ef_lo, ef_hi)
        taper_start = 1.0 - taper_frac
        sm = rng.uniform(sm_cfg * 0.70, sm_cfg) if sm_on else 0.0
        lam_p = rng.uniform(22.0, 58.0)
        ph_p = rng.uniform(0.0, 2.0 * math.pi)

        # Gentle base pressure offset per stroke capped so peak <= 1.12 * base (<= 1.2x text)
        stroke_bias = rng.uniform(-0.02, 0.025) * self.level

        widths = []
        for s in s_vals:
            t = s / total_len
            b_term = sb * math.exp(-t / 0.11) if sb_on else 0.0
            if et_on and t > taper_start:
                u = min(1.0, (t - taper_start) / max(1e-6, taper_frac))
                t_term = et * (u ** 1.15)
            else:
                t_term = 0.0
            m_term = sm * math.sin(2.0 * math.pi * s / lam_p + ph_p) if sm_on else 0.0
            p = 1.0 + stroke_bias + self.level * (b_term - t_term + m_term)
            p = max(0.90, min(1.10, p))
            widths.append(max(floor_px, base * p))
        return widths

    def _clamp_pts_margin(self, pts_px, max_w_px, canvas_w, canvas_h):
        pad = self.margin_px + max_w_px * 0.5 + 3.5
        x_lo, x_hi = pad, max(pad, canvas_w - pad)
        y_lo, y_hi = pad, max(pad, canvas_h - pad)
        return [(max(x_lo, min(x_hi, x)), max(y_lo, min(y_hi, y))) for x, y in pts_px]

    @staticmethod
    def _render_ribbon_2x(pts_px, widths_px, target_img=None):
        """
        Renders a variable-width stroke into a tight 2x supersampled grayscale mask,
        downsamples with LANCZOS, enforces RGB=(0,0,0), and composites onto target_img.
        """
        if len(pts_px) < 2:
            return None, (0, 0)

        max_w = max(widths_px)
        pad = int(math.ceil(max_w * 0.75 + 6))
        xs = [p[0] for p in pts_px]
        ys = [p[1] for p in pts_px]
        x0 = int(math.floor(min(xs))) - pad
        y0 = int(math.floor(min(ys))) - pad
        x1 = int(math.ceil(max(xs))) + pad
        y1 = int(math.ceil(max(ys))) + pad

        if target_img is not None:
            tw, th = target_img.size
            x0 = max(0, x0)
            y0 = max(0, y0)
            x1 = min(tw, x1)
            y1 = min(th, y1)

        bw = max(2, x1 - x0)
        bh = max(2, y1 - y0)

        mask_2x = Image.new("L", (bw * 2, bh * 2), 0)
        d2 = ImageDraw.Draw(mask_2x)

        # Build left and right polygon edges in 2x coordinates
        n = len(pts_px)
        normals = StrokeEngine._compute_normals(pts_px)
        left_2x = []
        right_2x = []
        for i in range(n):
            px = (pts_px[i][0] - x0) * 2.0
            py = (pts_px[i][1] - y0) * 2.0
            nx, ny = normals[i]
            r2 = widths_px[i]  # half-width in 2x pixels equals full width in 1x pixels
            left_2x.append((px + nx * r2, py + ny * r2))
            right_2x.append((px - nx * r2, py - ny * r2))

        # Draw per-segment quads + round joints to avoid self-intersection bowties on tight curves
        for i in range(n - 1):
            quad = [left_2x[i], left_2x[i + 1], right_2x[i + 1], right_2x[i]]
            d2.polygon(quad, fill=255)
        for i in range(n):
            px = (pts_px[i][0] - x0) * 2.0
            py = (pts_px[i][1] - y0) * 2.0
            r2 = widths_px[i]
            d2.ellipse([px - r2, py - r2, px + r2, py + r2], fill=255)

        alpha_1x = mask_2x.resize((bw, bh), Image.Resampling.LANCZOS)
        stroke_rgba = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        stroke_rgba.putalpha(alpha_1x)

        if target_img is not None:
            target_img.alpha_composite(stroke_rgba, (x0, y0))
        return stroke_rgba, (x0, y0)

    def stroke(self, path, base_px, kind="line", seed=None, target=None,
               allow_overshoot_start=True, allow_overshoot_end=True,
               enforce_margin=True, clip_mask=None, occurrence_idx=0, element_id=None,
               min_px=None, stroke_class=None):
        """
        Unified entry point for drawing any stroke.
        path: sequence of (x, y) in pt.
        base_px: nominal thickness in 1x px (clamped >= min_px or class floor).
        kind: 'line', 'vector', 'ray', 'axis', 'bar', 'box_edge', 'dash', 'hatch',
              'tick', 'grid', 'leader', 'table_outer', 'table_inner', 'spring',
              'arc', 'circle', 'curve', 'arrow_barb', 'uline', 'strike',
              'bracket', 'radical', 'glyph', 'bold'.
        stroke_class: explicit 'main', 'aux', or 'bold' override.
        """
        dst = target if target is not None else self.canvas
        pts_ideal = [(float(p[0]), float(p[1])) for p in path]
        if len(pts_ideal) < 2:
            return None, (0, 0)

        rng = self.make_rng(element_id or kind, occurrence_idx, seed=seed)
        if stroke_class is None:
            if kind in BOLD_KINDS:
                stroke_class = "bold"
            elif kind in AUX_KINDS:
                stroke_class = "aux"
            else:
                stroke_class = "main"
        default_floor = float(STROKE_AUX_MIN) if stroke_class == "aux" else float(STROKE_MIN)
        print_floor_px = max(1.0, STROKE_PRINT_MIN_PT * self.scale - 0.5)
        floor_px = max(print_floor_px, default_floor if min_px is None else float(min_px))
        base = max(floor_px, float(base_px))

        # Step 6 (endpoint overshoot/undershoot along tangent)
        pts_ext = list(pts_ideal)
        if self.level > 0.0 and self.is_enabled("overshoot") and kind not in ("circle", "arc", "spring", "curve", "glyph"):
            ov_lo, ov_hi = self.config.get("overshoot_pt", (0.3, 1.5))
            un_lo, un_hi = self.config.get("undershoot_pt", (-0.5, -0.15))
            un_prob = float(self.config.get("undershoot_prob", 0.12)) if self.is_enabled("undershoot") else 0.0

            def pick_ext():
                if rng.random() < un_prob:
                    return rng.uniform(un_lo, un_hi) * self.level
                return rng.uniform(ov_lo, ov_hi) * self.level

            ext_s = pick_ext() if allow_overshoot_start else 0.0
            ext_e = pick_ext() if allow_overshoot_end else 0.0
            if kind == "ray":
                ext_s = max(-0.4 * self.level, min(0.55 * self.level, ext_s))
                ext_e = max(-0.4 * self.level, min(0.55 * self.level, ext_e))
            elif kind == "vector":
                ext_s = max(-0.3 * self.level, min(0.45 * self.level, ext_s))
                ext_e = 0.0
            pts_ext = self._apply_endpoints_ext(pts_ext, ext_s, ext_e)

        # Step 2: Resample path at ~0.5 pt (and <= w_min / 4 in px)
        max_step_pt = min(0.50, max(0.25, (base / self.scale) * 0.22))
        pts_res, s_vals = self._resample_pt(pts_ext, step_pt=max_step_pt)
        total_len = s_vals[-1]

        # Step 3: Smooth 1D normal displacement n(s)
        normals = self._compute_normals(pts_res)
        disp = self._compute_wobble(s_vals, total_len, kind, rng)
        pts_final_pt = [
            (pts_res[i][0] + normals[i][0] * disp[i], pts_res[i][1] + normals[i][1] * disp[i])
            for i in range(len(pts_res))
        ]

        # Step 4: Pressure profile p(s) -> w(s) >= floor_px
        widths_px = self._compute_widths(s_vals, total_len, base, kind, rng, min_px=floor_px)

        # Convert to 1x pixels and enforce canvas margin if requested
        pts_px = [(x * self.scale, y * self.scale) for x, y in pts_final_pt]
        if enforce_margin and dst is not None:
            pts_px = self._clamp_pts_margin(pts_px, max(widths_px), dst.size[0], dst.size[1])

        # Record physics & geometry metadata
        actual_pts_pt = [(x / self.scale, y / self.scale) for x, y in pts_px]
        ix1, iy1 = pts_ideal[0]
        ix2, iy2 = pts_ideal[-1]
        ilen = math.hypot(ix2 - ix1, iy2 - iy1)
        if ilen > 1e-6 and len(pts_ideal) == 2:
            ux_i, uy_i = (ix2 - ix1) / ilen, (iy2 - iy1) / ilen
            max_perp = max(abs((px - ix1) * (-uy_i) + (py - iy1) * ux_i) for px, py in actual_pts_pt)
        else:
            max_perp = 0.0

        self.records.append({
            "kind": kind,
            "stroke_class": stroke_class,
            "ideal_start_pt": pts_ideal[0],
            "ideal_end_pt": pts_ideal[-1],
            "ideal_len_pt": ilen,
            "actual_start_pt": actual_pts_pt[0],
            "actual_end_pt": actual_pts_pt[-1],
            "ideal_pts_pt": pts_ideal,
            "actual_pts_pt": actual_pts_pt,
            "max_perp_dev_pt": max_perp,
            "base_px": base,
            "min_w_px": min(widths_px),
            "max_w_px": max(widths_px),
        })

        # Step 5: 2x supersampled ribbon render + LANCZOS + pure black
        if clip_mask is not None and dst is not None:
            # Render to isolated stroke patch then mask before compositing
            patch, (ox, oy) = self._render_ribbon_2x(pts_px, widths_px, target_img=None)
            if patch is None:
                return None, (0, 0)
            pw, ph = patch.size
            p_arr = np.array(patch)
            m_crop = clip_mask[oy:oy + ph, ox:ox + pw]
            p_arr[:, :, 3] = np.where(m_crop, p_arr[:, :, 3], 0)
            masked_patch = Image.fromarray(p_arr, mode="RGBA")
            dst.alpha_composite(masked_patch, (ox, oy))
            return masked_patch, (ox, oy)

        return self._render_ribbon_2x(pts_px, widths_px, target_img=dst)

    def stroke_px(self, path_px, base_px, kind="line", seed=None, target=None, **kwargs):
        path_pt = [(x / self.scale, y / self.scale) for x, y in path_px]
        return self.stroke(path_pt, base_px, kind=kind, seed=seed, target=target, **kwargs)

    def fill_oval(self, cx_pt, cy_pt, rx_pt, ry_pt, seed=None, target=None, enforce_margin=True,
                  element_id="dot", occurrence_idx=0):
        """Renders a filled circle/oval with slight organic wobble at 2x LANCZOS pure black."""
        dst = target if target is not None else self.canvas
        rng = self.make_rng(element_id, occurrence_idx, seed=seed)
        lvl = self.level if self.is_enabled("circle") else 0.0

        rx_px = rx_pt * self.scale
        ry_px = ry_pt * self.scale
        cx_px = cx_pt * self.scale
        cy_px = cy_pt * self.scale

        if enforce_margin and dst is not None:
            tw, th = dst.size
            cx_px = max(self.margin_px + rx_px + 2, min(tw - self.margin_px - rx_px - 2, cx_px))
            cy_px = max(self.margin_px + ry_px + 2, min(th - self.margin_px - ry_px - 2, cy_px))

        n_pts = 32
        ph1 = rng.uniform(0, 2 * math.pi)
        ph2 = rng.uniform(0, 2 * math.pi)
        poly_1x = []
        for i in range(n_pts):
            ang = 2.0 * math.pi * i / n_pts
            mod = 1.0 + lvl * (0.04 * math.sin(2 * ang + ph1) + 0.025 * math.cos(3 * ang + ph2))
            poly_1x.append((cx_px + rx_px * mod * math.cos(ang), cy_px + ry_px * mod * math.sin(ang)))

        xs = [p[0] for p in poly_1x]
        ys = [p[1] for p in poly_1x]
        x0 = max(0, int(math.floor(min(xs))) - 4)
        y0 = max(0, int(math.floor(min(ys))) - 4)
        x1 = int(math.ceil(max(xs))) + 4
        y1 = int(math.ceil(max(ys))) + 4
        if dst is not None:
            x1 = min(dst.size[0], x1)
            y1 = min(dst.size[1], y1)
        bw = max(2, x1 - x0)
        bh = max(2, y1 - y0)

        m2 = Image.new("L", (bw * 2, bh * 2), 0)
        d2 = ImageDraw.Draw(m2)
        d2.polygon([((px - x0) * 2.0, (py - y0) * 2.0) for px, py in poly_1x], fill=255)
        alpha = m2.resize((bw, bh), Image.Resampling.LANCZOS)
        rgba = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        rgba.putalpha(alpha)
        if dst is not None:
            dst.alpha_composite(rgba, (x0, y0))
        return rgba, (x0, y0)

    def fill_dot(self, cx_pt, cy_pt, radius_pt, seed=None, target=None, enforce_margin=True,
                 element_id="dot", occurrence_idx=0):
        return self.fill_oval(cx_pt, cy_pt, radius_pt, radius_pt, seed=seed, target=target,
                              enforce_margin=enforce_margin, element_id=element_id, occurrence_idx=occurrence_idx)

    def verify_physics(self, max_angle_deg=1.0, max_end_shift_pt=1.0):
        """Checks all recorded vectors and rays stay within <= 1 deg and endpoints <= 1 pt."""
        violations = []
        for idx, rec in enumerate(self.records):
            if rec["kind"] not in ("vector", "ray"):
                continue
            ix1, iy1 = rec["ideal_start_pt"]
            ix2, iy2 = rec["ideal_end_pt"]
            ax1, ay1 = rec["actual_start_pt"]
            ax2, ay2 = rec["actual_end_pt"]
            idx_v, idy_v = ix2 - ix1, iy2 - iy1
            adx_v, ady_v = ax2 - ax1, ay2 - ay1
            ilen = math.hypot(idx_v, idy_v)
            alen = math.hypot(adx_v, ady_v)
            if ilen < 1.0 or alen < 1.0:
                continue
            cos_a = max(-1.0, min(1.0, (idx_v * adx_v + idy_v * ady_v) / (ilen * alen)))
            ang_deg = math.degrees(math.acos(cos_a))
            s_shift = math.hypot(ax1 - ix1, ay1 - iy1)
            e_shift = math.hypot(ax2 - ix2, ay2 - iy2)
            if ang_deg > max_angle_deg or s_shift > max_end_shift_pt or e_shift > max_end_shift_pt:
                violations.append({
                    "idx": idx,
                    "kind": rec["kind"],
                    "angle_deg": round(ang_deg, 3),
                    "start_shift_pt": round(s_shift, 3),
                    "end_shift_pt": round(e_shift, 3),
                })
        return violations


def stroke(path, base_px, kind="line", seed=None, scale=SCALE, level=None, target=None, **kwargs):
    """Module-level unified entry point for StrokeEngine."""
    eng = StrokeEngine(canvas=target, scale=scale, level=level)
    return eng.stroke(path, base_px, kind=kind, seed=seed, target=target, **kwargs)
