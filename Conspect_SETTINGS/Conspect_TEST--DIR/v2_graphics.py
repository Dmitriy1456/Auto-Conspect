"""
Auto_Conspect V2 Hand-Drawn Monochrome Graphics & Diagram Generator.

All strokes are rendered at 300 DPI through StrokeEngine (2x supersampled LANCZOS,
strict RGBA(0,0,0,alpha)) calibrated to BOCHKAS_Pro_VF.ttf weight 500 (1.425 pt main,
1.06 pt aux, >= 0.90 pt print floor). Zero overly-bold legacy symbol-bank PNGs are used.
All diagram labels are rendered via ChromeBlockRenderer using BOCHKAS_Pro_VF (weight 500).
"""

import math
import random
from PIL import Image

from stroke_engine import StrokeEngine, enforce_monochrome_black, make_seed

DPI = 300.0
PX_PER_MM = DPI / 25.4          # 11.811023622
PX_PER_PT = DPI / 72.0          # 4.166666667
CELL_MM = 5.0
CELL_PX = CELL_MM * PX_PER_MM   # 59.05511811

# Calibrated to BOCHKAS_Pro_VF (wght=500 @ 34pt, measured p50 = 1.425 pt @ 300 DPI)
# Subtracting ~0.50 px for Pillow inclusive 2x polygon rasterization bias.
STROKE_MAIN_PX = 1.425 * PX_PER_PT - 0.50   # ~5.44 px -> renders at ~1.42 pt
STROKE_MAIN_MIN_PX = 1.28 * PX_PER_PT - 0.50  # ~4.83 px
STROKE_AUX_PX = 1.06 * PX_PER_PT - 0.45     # ~3.97 px -> renders at ~1.06 pt
STROKE_AUX_MIN_PX = 0.90 * PX_PER_PT - 0.45  # ~3.30 px
STROKE_BOLD_PX = 1.58 * PX_PER_PT - 0.50    # ~6.08 px -> renders at ~1.58 pt


def catmull_rom_chain(ctrl_pts, samples_per_seg=18, tension=0.5):
    """Smooth centripetal/Catmull-Rom spline through control points."""
    if len(ctrl_pts) < 2:
        return list(ctrl_pts)
    if len(ctrl_pts) == 2:
        return list(ctrl_pts)
    ext = [ctrl_pts[0]] + list(ctrl_pts) + [ctrl_pts[-1]]
    out = []
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        for k in range(samples_per_seg):
            t = k / float(samples_per_seg)
            t2 = t * t
            t3 = t2 * t
            x = 0.5 * (
                (2 * p1[0])
                + (-p0[0] + p2[0]) * t
                + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3
            )
            y = 0.5 * (
                (2 * p1[1])
                + (-p0[1] + p2[1]) * t
                + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3
            )
            out.append((x, y))
    out.append(ctrl_pts[-1])
    return out


class HandPen:
    """
    300 DPI calibrated wrapper over StrokeEngine using cell/pixel coordinates.
    All main strokes match BOCHKAS_Pro_VF weight 500 (~1.42 pt); aux strokes ~1.06 pt.
    """

    def __init__(self, canvas: Image.Image, figure_id: str, seed_base: int = 1000, margin_px: int = 8):
        self.canvas = canvas
        self.figure_id = figure_id
        self.seed_base = seed_base
        self.se = StrokeEngine(
            canvas=canvas,
            scale=PX_PER_PT,
            level=0.6,
            margin_px=margin_px,
            figure_id=figure_id,
        )
        self._counter = 0

    def _next_seed(self, seed=None):
        self._counter += 1
        if seed is not None:
            return seed
        return make_seed(self.figure_id, self.seed_base, self._counter)

    def _w_and_min(self, stroke_class="main", mult=1.0):
        if stroke_class == "aux":
            return STROKE_AUX_PX * mult, STROKE_AUX_MIN_PX
        if stroke_class == "bold":
            return STROKE_BOLD_PX * mult, STROKE_MAIN_MIN_PX
        return STROKE_MAIN_PX * mult, STROKE_MAIN_MIN_PX

    def line(self, p0, p1, kind="line", stroke_class="main", mult=1.0, seed=None,
             overshoot_start=True, overshoot_end=True, enforce_margin=True):
        w, m = self._w_and_min(stroke_class, mult)
        return self.se.stroke_px(
            [p0, p1],
            base_px=w,
            kind=kind,
            seed=self._next_seed(seed),
            min_px=m,
            stroke_class=stroke_class,
            allow_overshoot_start=overshoot_start,
            allow_overshoot_end=overshoot_end,
            enforce_margin=enforce_margin,
        )

    def polyline(self, pts, kind="curve", stroke_class="main", mult=1.0, seed=None,
                 overshoot_start=False, overshoot_end=False, enforce_margin=True):
        w, m = self._w_and_min(stroke_class, mult)
        return self.se.stroke_px(
            pts,
            base_px=w,
            kind=kind,
            seed=self._next_seed(seed),
            min_px=m,
            stroke_class=stroke_class,
            allow_overshoot_start=overshoot_start,
            allow_overshoot_end=overshoot_end,
            enforce_margin=enforce_margin,
        )

    def smooth_curve(self, ctrl_pts, samples_per_seg=18, stroke_class="main", mult=1.0, seed=None):
        pts = catmull_rom_chain(ctrl_pts, samples_per_seg=samples_per_seg)
        return self.polyline(pts, kind="curve", stroke_class=stroke_class, mult=mult, seed=seed)

    def arrow(self, p0, p1, head_len_px=20.0, head_angle_deg=26.0, kind="ray",
              stroke_class="main", mult=1.0, seed=None, double_head=False):
        s = self._next_seed(seed)
        rng = random.Random(s)
        self.line(p0, p1, kind=kind, stroke_class=stroke_class, mult=mult, seed=s,
                  overshoot_start=not double_head, overshoot_end=False)

        def draw_head(tip, tail, hseed):
            dx = tail[0] - tip[0]
            dy = tail[1] - tip[1]
            d = math.hypot(dx, dy)
            if d < 1e-6:
                return
            ang = math.atan2(dy, dx)
            r = random.Random(hseed)
            for side in (-1, 1):
                a = ang + side * math.radians(head_angle_deg + r.uniform(-3.0, 3.0))
                hl = head_len_px * r.uniform(0.90, 1.10)
                bp = (tip[0] + hl * math.cos(a), tip[1] + hl * math.sin(a))
                self.line(tip, bp, kind="arrow_barb", stroke_class=stroke_class,
                          mult=mult * 0.94, seed=hseed + (11 if side < 0 else 23),
                          overshoot_start=False, overshoot_end=False)

        draw_head(p1, p0, s + 301)
        if double_head:
            draw_head(p0, p1, s + 401)

    def dashed_line(self, p0, p1, dash_px=16.0, gap_px=12.0, stroke_class="aux", seed=None):
        s = self._next_seed(seed)
        rng = random.Random(s)
        dx = p1[0] - p0[0]
        dy = p1[1] - p0[1]
        total = math.hypot(dx, dy)
        if total < 2.0:
            return
        ux, uy = dx / total, dy / total
        nx, ny = -uy, ux
        pos = 0.0
        idx = 0
        while pos < total:
            dl = dash_px * rng.uniform(0.75, 1.25)
            gl = gap_px * rng.uniform(0.75, 1.25)
            end = min(total, pos + dl)
            if end - pos >= 3.0:
                # Subtle organic tilt & lateral jitter per dash
                j0 = rng.uniform(-1.1, 1.1)
                j1 = rng.uniform(-1.1, 1.1)
                a = (p0[0] + ux * pos + nx * j0, p0[1] + uy * pos + ny * j0)
                b = (p0[0] + ux * end + nx * j1, p0[1] + uy * end + ny * j1)
                self.line(a, b, kind="dash", stroke_class=stroke_class, seed=s + idx * 17,
                          overshoot_start=False, overshoot_end=False)
            pos = end + gl
            idx += 1

    def circle(self, cx, cy, r_px, stroke_class="main", mult=1.0, seed=None, n_pts=72):
        s = self._next_seed(seed)
        rng = random.Random(s)
        ph1 = rng.uniform(0, 2 * math.pi)
        ph2 = rng.uniform(0, 2 * math.pi)
        start_ang = rng.uniform(0, 2 * math.pi)
        # Natural slight overlap (~5 deg) like hand-drawn circle
        total_ang = 2 * math.pi + math.radians(rng.uniform(3.0, 9.0))
        pts = []
        for i in range(n_pts + 1):
            a = start_ang + total_ang * (i / float(n_pts))
            mod = 1.0 + 0.014 * math.sin(2 * a + ph1) + 0.010 * math.cos(3 * a + ph2)
            pts.append((cx + r_px * mod * math.cos(a), cy + r_px * mod * math.sin(a)))
        return self.polyline(pts, kind="circle", stroke_class=stroke_class, mult=mult, seed=s)

    def rect(self, x0, y0, x1, y1, stroke_class="main", mult=1.0, seed=None):
        s = self._next_seed(seed)
        # 4 independent hand strokes with natural subtle corner overshoot
        self.line((x0, y0), (x1, y0), kind="box_edge", stroke_class=stroke_class, mult=mult, seed=s + 1)
        self.line((x1, y0), (x1, y1), kind="box_edge", stroke_class=stroke_class, mult=mult, seed=s + 2)
        self.line((x1, y1), (x0, y1), kind="box_edge", stroke_class=stroke_class, mult=mult, seed=s + 3)
        self.line((x0, y1), (x0, y0), kind="box_edge", stroke_class=stroke_class, mult=mult, seed=s + 4)

    def dot(self, cx, cy, radius_px=5.0, seed=None):
        s = self._next_seed(seed)
        self.se.fill_dot(cx / PX_PER_PT, cy / PX_PER_PT, radius_px / PX_PER_PT, seed=s)

    def hatch_wall(self, x_wall, y0, y1, side=1, step_px=19.0, hatch_len_px=24.0, seed=None):
        """Draws a vertical reflecting wall with oblique hand-drawn hatch marks."""
        s = self._next_seed(seed)
        rng = random.Random(s)
        self.line((x_wall, y0), (x_wall, y1), kind="line", stroke_class="main", seed=s + 1)
        y = y0 + 6.0
        idx = 0
        while y <= y1 - 4.0:
            ang = math.radians(42.0 + rng.uniform(-4.0, 4.0))
            hl = hatch_len_px * rng.uniform(0.84, 1.15)
            p0 = (x_wall, y)
            p1 = (x_wall + side * hl * math.cos(ang), y - hl * math.sin(ang))
            self.line(p0, p1, kind="hatch", stroke_class="aux", seed=s + 50 + idx,
                      overshoot_start=False, overshoot_end=False)
            y += step_px * rng.uniform(0.84, 1.18)
            idx += 1

    def stamp_label(self, lbl_img: Image.Image, x_px: float, y_px: float, anchor: str = "tl"):
        """Alpha-composites a rendered label PNG onto canvas with anchor tl/tc/tr/cl/cc/cr/bl/bc/br."""
        w, h = lbl_img.size
        ax = {"l": 0.0, "c": 0.5, "r": 1.0}[anchor[1]]
        ay = {"t": 0.0, "c": 0.5, "b": 1.0}[anchor[0]]
        dx = int(round(x_px - w * ax))
        dy = int(round(y_px - h * ay))
        # Clamp safely inside canvas
        dx = max(0, min(self.canvas.width - w, dx))
        dy = max(0, min(self.canvas.height - h, dy))
        self.canvas.alpha_composite(lbl_img, (dx, dy))
        return (dx, dy, dx + w, dy + h)


# ---------------------------------------------------------------------------
# Lecture 14 Diagrams: "Механические волны" (all quantized to 5x5 mm grid!)
# ---------------------------------------------------------------------------

def build_diag_01_wave_fronts(renderer, seed: int = 1401) -> dict:
    """
    Side-by-side comparison of Plane Wave (Плоская волна) & Spherical Wave (Сферич. волна)
    from Reference Photo 2 (20261208_004629.jpg).
    Grid size: 26 cells wide (130 mm) x 10 cells tall (50 mm).
    """
    w_cells, h_cells = 26, 10
    pad_l, pad_t = int(round(CELL_PX)), int(round(CELL_PX))
    cw = int(round((w_cells + 2) * CELL_PX))
    ch = int(round((h_cells + 2) * CELL_PX))
    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    pen = HandPen(canvas, "diag_01_wave_fronts", seed_base=seed)

    ox, oy = float(pad_l), float(pad_t)  # grid (0, 0) inside block

    # Pass 1: Geometry
    # --- Left: Plane Wave (cols 0.6 .. 9.0, rows 2.0 .. 7.5) ---
    plane_xs = [ox + (1.2 + i * 2.2) * CELL_PX for i in range(4)]
    py_top = oy + 2.0 * CELL_PX
    py_bot = oy + 7.4 * CELL_PX
    for i, x in enumerate(plane_xs):
        pen.line((x, py_top), (x, py_bot), kind="line", stroke_class="main", seed=seed + 10 + i)

    ray_ys = [oy + (2.9 + j * 1.75) * CELL_PX for j in range(3)]
    ray_x0 = ox + 0.4 * CELL_PX
    ray_x1 = ox + 9.2 * CELL_PX
    for j, y in enumerate(ray_ys):
        pen.arrow((ray_x0, y), (ray_x1, y), head_len_px=16.0, kind="ray", stroke_class="main", seed=seed + 30 + j)
        for i, x in enumerate(plane_xs):
            pen.dot(x, y, radius_px=4.8, seed=seed + 60 + j * 10 + i)

    # Small upward pointers under first 3 wave surfaces for "волновая пов."
    for i in range(3):
        px = plane_xs[i]
        pen.arrow((px - 10.0, py_bot + 42.0), (px + 10.0, py_bot + 10.0),
                  head_len_px=12.0, head_angle_deg=28.0, kind="leader", stroke_class="aux", seed=seed + 110 + i)
    # Short callout line from 4th vertical surface to "волн. фронт"
    pen.line((plane_xs[3] + 8.0, py_bot + 8.0), (plane_xs[3] + 42.0, py_bot + 28.0),
             kind="leader", stroke_class="aux", seed=seed + 130, overshoot_start=False, overshoot_end=False)

    # --- Right: Spherical Wave (center at col 19.6, row 5.4 — generous clearance below title!) ---
    scx = ox + 19.6 * CELL_PX
    scy = oy + 5.4 * CELL_PX
    radii = [0.70 * CELL_PX, 1.85 * CELL_PX, 2.90 * CELL_PX]
    pen.dot(scx, scy, radius_px=5.2, seed=seed + 200)
    for k, r in enumerate(radii):
        pen.circle(scx, scy, r, stroke_class="main", seed=seed + 210 + k)

    # 6 radial rays (matching photo: up-left, up-right, right, down-right, down, down-left)
    ray_degs = [-122, -45, 0, 42, 90, 138]
    r_ext = 3.55 * CELL_PX
    top_left_ray_pt = None
    for k, deg in enumerate(ray_degs):
        rad = math.radians(deg)
        p_end = (scx + r_ext * math.cos(rad), scy + r_ext * math.sin(rad))
        pen.arrow((scx, scy), p_end, head_len_px=15.0, kind="ray", stroke_class="main", seed=seed + 230 + k)
        for ri, r in enumerate(radii):
            ix = scx + r * math.cos(rad)
            iy = scy + r * math.sin(rad)
            pen.dot(ix, iy, radius_px=4.4, seed=seed + 260 + k * 5 + ri)
        if k == 0:
            top_left_ray_pt = (scx + (r_ext - 12.0) * math.cos(rad), scy + (r_ext - 12.0) * math.sin(rad))

    # Living dashed connectors between shared labels and spherical wave
    luch_x = ox + 9.6 * CELL_PX
    luch_y = ray_ys[0]
    pen.dashed_line((luch_x + 124.0, luch_y - 4.0), top_left_ray_pt, dash_px=15.0, gap_px=13.0, seed=seed + 310)

    vf_x = ox + 10.6 * CELL_PX
    vf_y = oy + 8.3 * CELL_PX
    outer_pt = (scx + radii[2] * math.cos(math.radians(160)), scy + radii[2] * math.sin(math.radians(160)))
    pen.dashed_line((vf_x + 104.0, vf_y - 10.0), (outer_pt[0] - 8.0, outer_pt[1] + 4.0),
                    dash_px=15.0, gap_px=13.0, seed=seed + 320)

    # Pass 2: Crisp BOCHKAS_Pro_VF (weight 500) Labels on top
    lbl_plane = renderer.render_label_png("- Плоская волна", seed=seed + 401, font_size_pt=27.5, underline=True)
    lbl_sph = renderer.render_label_png("- Сферич. волна", seed=seed + 402, font_size_pt=27.5, underline=True)
    lbl_luch = renderer.render_label_png("луч", seed=seed + 403, font_size_pt=25.5)
    lbl_wpov = renderer.render_label_png("волновая пов.", seed=seed + 404, font_size_pt=25.0)
    lbl_vf1 = renderer.render_label_png("волн.", seed=seed + 405, font_size_pt=24.5)
    lbl_vf2 = renderer.render_label_png("фронт", seed=seed + 406, font_size_pt=24.5)

    pen.stamp_label(lbl_plane, ox + 0.5 * CELL_PX, oy + 0.05 * CELL_PX, anchor="tl")
    pen.stamp_label(lbl_sph, ox + 14.5 * CELL_PX, oy + 0.05 * CELL_PX, anchor="tl")
    pen.stamp_label(lbl_luch, luch_x, luch_y, anchor="cl")
    pen.stamp_label(lbl_wpov, ox + 0.4 * CELL_PX, oy + 8.45 * CELL_PX, anchor="tl")
    pen.stamp_label(lbl_vf1, ox + 9.0 * CELL_PX, oy + 7.65 * CELL_PX, anchor="tl")
    pen.stamp_label(lbl_vf2, ox + 9.0 * CELL_PX, oy + 8.75 * CELL_PX, anchor="tl")

    return {
        "image": enforce_monochrome_black(canvas),
        "w_cells": w_cells,
        "h_cells": h_cells,
        "anchor_px": [pad_l, pad_t],
        "n_lines": h_cells // 2,
    }


def build_diag_02_wave_profile(renderer, seed: int = 1402) -> dict:
    """
    Compact Cosine Wave Profile ξ(x) showing wavelength λ (from Reference Photo 3).
    Grid size: 10 cells wide (50 mm) x 8 cells tall (40 mm) with clean clearance above λ.
    """
    w_cells, h_cells = 10, 8
    pad_l, pad_t = int(round(CELL_PX)), int(round(CELL_PX))
    cw = int(round((w_cells + 2) * CELL_PX))
    ch = int(round((h_cells + 2) * CELL_PX))
    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    pen = HandPen(canvas, "diag_02_wave_profile", seed_base=seed)

    ox, oy = float(pad_l), float(pad_t)
    ax_x = ox + 1.4 * CELL_PX
    ax_y_top = oy + 0.4 * CELL_PX
    ax_y_bot = oy + 7.3 * CELL_PX
    ax_y_mid = oy + 3.0 * CELL_PX
    x_end = ox + 9.2 * CELL_PX
    lam_px = 6.4 * CELL_PX
    amp_px = 1.70 * CELL_PX

    # Pass 1: Axes, Cosine Curve, Vertical Drop Dash, Dimension Arrow λ
    pen.arrow((ax_x, ax_y_bot), (ax_x, ax_y_top), head_len_px=15.0, kind="axis", stroke_class="main", seed=seed + 1)
    pen.arrow((ax_x - 10.0, ax_y_mid), (x_end, ax_y_mid), head_len_px=15.0, kind="axis", stroke_class="main", seed=seed + 2)

    ctrl = []
    n_ctrl = 17
    for k in range(n_ctrl):
        u = k / float(n_ctrl - 1)
        x = ax_x + u * lam_px
        y = ax_y_mid - amp_px * math.cos(2.0 * math.pi * u)
        ctrl.append((x, y))
    pen.smooth_curve(ctrl, samples_per_seg=10, stroke_class="main", seed=seed + 10)

    dim_y = oy + 6.95 * CELL_PX
    pen.dashed_line((ax_x + lam_px, ax_y_mid - amp_px), (ax_x + lam_px, dim_y + 12.0),
                    dash_px=14.0, gap_px=11.0, stroke_class="aux", seed=seed + 20)

    pen.arrow((ax_x + 4.0, dim_y), (ax_x + lam_px - 4.0, dim_y), head_len_px=14.0,
              kind="leader", stroke_class="aux", seed=seed + 30, double_head=True)

    # Pass 2: Labels (clean ~1-cell white clearance between curve trough and λ!)
    lbl_xi = renderer.render_label_png("ξ", seed=seed + 41, font_size_pt=28.0, is_math=True)
    lbl_x = renderer.render_label_png("x", seed=seed + 42, font_size_pt=26.5, is_math=True)
    lbl_lam = renderer.render_label_png("λ", seed=seed + 43, font_size_pt=28.0, is_math=True)

    pen.stamp_label(lbl_xi, ax_x - 12.0, ax_y_top + 8.0, anchor="tr")
    pen.stamp_label(lbl_x, x_end - 4.0, ax_y_mid + 12.0, anchor="tr")
    pen.stamp_label(lbl_lam, ax_x + lam_px * 0.5, dim_y - 14.0, anchor="bc")

    return {
        "image": enforce_monochrome_black(canvas),
        "w_cells": w_cells,
        "h_cells": h_cells,
        "anchor_px": [pad_l, pad_t],
        "n_lines": h_cells // 2,
    }


def build_diag_03_interference(renderer, seed: int = 1403) -> dict:
    """
    Interference comparison diagram (from Reference Photo 5):
    Two diverging arrows from below "...явления интерференции:" pointing to:
      Left:  "Усиливают" (in-phase constructive superposition)
      Right: "Ослабевают" (anti-phase destructive superposition)
    Grid size: 26 cells wide (130 mm) x 10 cells tall (50 mm).
    """
    w_cells, h_cells = 26, 10
    pad_l, pad_t = int(round(CELL_PX)), int(round(CELL_PX))
    cw = int(round((w_cells + 2) * CELL_PX))
    ch = int(round((h_cells + 2) * CELL_PX))
    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    pen = HandPen(canvas, "diag_03_interference", seed_base=seed)

    ox, oy = float(pad_l), float(pad_t)

    # Diverging arrows start cleanly BELOW the underline of "интерференции:" (y = 0.72 cells) -> 0 overlap!
    apex = (ox + 12.8 * CELL_PX, oy + 0.72 * CELL_PX)
    pen.arrow(apex, (ox + 6.4 * CELL_PX, oy + 2.45 * CELL_PX), head_len_px=17.0, kind="ray", stroke_class="main", seed=seed + 1)
    pen.arrow(apex, (ox + 19.0 * CELL_PX, oy + 2.45 * CELL_PX), head_len_px=17.0, kind="ray", stroke_class="main", seed=seed + 2)

    # --- Left plot: "Усиливают" ---
    lx0 = ox + 2.2 * CELL_PX
    lx1 = ox + 10.8 * CELL_PX
    ly_top = oy + 4.2 * CELL_PX
    ly_bot = oy + 9.5 * CELL_PX
    ly_mid = oy + 6.9 * CELL_PX
    pen.arrow((lx0, ly_bot), (lx0, ly_top), head_len_px=15.0, kind="axis", stroke_class="main", seed=seed + 10)
    pen.arrow((lx0 - 16.0, ly_mid), (lx1, ly_mid), head_len_px=15.0, kind="axis", stroke_class="main", seed=seed + 11)

    w_len = lx1 - lx0 - 26.0
    pts_c1 = []
    pts_res = []
    for k in range(25):
        u = k / 24.0
        x = lx0 + u * w_len
        s_val = math.sin(2.55 * math.pi * u)
        pts_c1.append((x, ly_mid - 1.12 * CELL_PX * s_val))
        pts_res.append((x, ly_mid - 2.05 * CELL_PX * s_val))
    pen.smooth_curve(pts_c1, samples_per_seg=8, stroke_class="aux", seed=seed + 20)
    pen.smooth_curve(pts_res, samples_per_seg=8, stroke_class="main", seed=seed + 21)

    # --- Right plot: "Ослабевают" ---
    rx0 = ox + 15.0 * CELL_PX
    rx1 = ox + 24.4 * CELL_PX
    ry_top = oy + 4.2 * CELL_PX
    ry_bot = oy + 9.5 * CELL_PX
    ry_mid = oy + 6.9 * CELL_PX
    pen.arrow((rx0, ry_bot), (rx0, ry_top), head_len_px=15.0, kind="axis", stroke_class="main", seed=seed + 30)
    pen.arrow((rx0 - 16.0, ry_mid), (rx1, ry_mid), head_len_px=15.0, kind="axis", stroke_class="main", seed=seed + 31)

    rw_len = rx1 - rx0 - 26.0
    pts_d1 = []
    pts_d2 = []
    for k in range(29):
        u = k / 28.0
        x = rx0 + u * rw_len
        env = 1.0 - 0.38 * u
        pts_d1.append((x, ry_mid - 0.85 * CELL_PX * env * math.sin(4.0 * math.pi * u)))
        pts_d2.append((x, ry_mid + 0.65 * CELL_PX * (0.65 + 0.35 * u) * math.sin(4.0 * math.pi * u + 0.25)))
    pen.smooth_curve(pts_d1, samples_per_seg=8, stroke_class="main", seed=seed + 40)
    pen.smooth_curve(pts_d2, samples_per_seg=8, stroke_class="aux", seed=seed + 41)

    # Pass 2: Labels
    lbl_us = renderer.render_label_png("Усиливают", seed=seed + 51, font_size_pt=28.5)
    lbl_os = renderer.render_label_png("Ослабевают", seed=seed + 52, font_size_pt=28.5)
    lbl_y1 = renderer.render_label_png("y", seed=seed + 53, font_size_pt=26.0, is_math=True)
    lbl_x1 = renderer.render_label_png("x", seed=seed + 54, font_size_pt=26.0, is_math=True)
    lbl_y2 = renderer.render_label_png("y", seed=seed + 55, font_size_pt=26.0, is_math=True)
    lbl_x2 = renderer.render_label_png("x", seed=seed + 56, font_size_pt=26.0, is_math=True)

    pen.stamp_label(lbl_us, ox + 6.4 * CELL_PX, oy + 2.75 * CELL_PX, anchor="tc")
    pen.stamp_label(lbl_os, ox + 19.4 * CELL_PX, oy + 2.75 * CELL_PX, anchor="tc")
    pen.stamp_label(lbl_y1, lx0 - 12.0, ly_top + 6.0, anchor="tr")
    pen.stamp_label(lbl_x1, lx1 - 4.0, ly_mid + 10.0, anchor="tr")
    pen.stamp_label(lbl_y2, rx0 - 12.0, ry_top + 6.0, anchor="tr")
    pen.stamp_label(lbl_x2, rx1 - 4.0, ry_mid + 10.0, anchor="tr")

    return {
        "image": enforce_monochrome_black(canvas),
        "w_cells": w_cells,
        "h_cells": h_cells,
        "anchor_px": [pad_l, pad_t],
        "n_lines": h_cells // 2,
    }


def build_diag_04_standing_wave(renderer, seed: int = 1404) -> dict:
    """
    Standing wave loop chain reflecting off a hatched vertical wall (from Reference Photo 5).
    Grid size: 9 cells wide (45 mm) x 5 cells tall (25 mm) — gives right-hand equations ξ1, ξ2
    16 full cells so both fit on a single unbroken line!
    """
    w_cells, h_cells = 9, 5
    pad_l, pad_t = int(round(CELL_PX)), int(round(CELL_PX))
    cw = int(round((w_cells + 2) * CELL_PX))
    ch = int(round((h_cells + 2) * CELL_PX))
    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    pen = HandPen(canvas, "diag_04_standing_wave", seed_base=seed)

    ox, oy = float(pad_l), float(pad_t)
    x_start = ox + 0.3 * CELL_PX
    x_wall = ox + 7.7 * CELL_PX
    y_mid = oy + 2.5 * CELL_PX
    amp = 0.80 * CELL_PX

    pen.hatch_wall(x_wall, oy + 0.5 * CELL_PX, oy + 4.5 * CELL_PX, side=1, step_px=21.0, hatch_len_px=22.0, seed=seed + 1)

    n_loops = 5
    pts_pos = []
    pts_neg = []
    n_samples = 45
    for k in range(n_samples + 1):
        u = k / float(n_samples)
        x = x_start + u * (x_wall - x_start)
        s_val = math.sin(n_loops * math.pi * u)
        pts_pos.append((x, y_mid - amp * s_val))
        pts_neg.append((x, y_mid + amp * s_val))

    pen.smooth_curve(pts_pos, samples_per_seg=4, stroke_class="main", seed=seed + 10)
    pen.smooth_curve(pts_neg, samples_per_seg=4, stroke_class="main", seed=seed + 11)

    return {
        "image": enforce_monochrome_black(canvas),
        "w_cells": w_cells,
        "h_cells": h_cells,
        "anchor_px": [pad_l, pad_t],
        "n_lines": 2,
    }


# ---------------------------------------------------------------------------
# Declarative JSON Diagram DSL (5x5 mm grid cell units, auto 2-pass Z-index!)
# ---------------------------------------------------------------------------

def render_diagram_spec(renderer, spec: dict, seed: int = 2000) -> dict:
    """
    Renders any hand-drawn physics diagram purely from declarative JSON in 5x5 mm cell units.
    No Python coding required per lecture!
    Supported item types in spec["items"]:
      - line:       {type, p0:[x,y], p1:[x,y], style:"main|aux"}
      - arrow:      {type, p0:[x,y], p1:[x,y], double:bool, style:"main|aux", head_px:15}
      - dashed:     {type, p0:[x,y], p1:[x,y], dash_px:14, gap_px:11}
      - curve:      {type, pts:[[x,y],...], style:"main|aux"}  (Catmull-Rom spline)
      - func_curve: {type, x0, x1, y0, amp, fn:"sin|cos|exp", cycles:1.0, phase:0.0, decay:0.0, style:"main|aux"}
      - circle:     {type, c:[cx,cy], r:r_cells, style:"main|aux"}
      - rect:       {type, box:[x0,y0,x1,y1], style:"main|aux"}
      - hatch_wall: {type, x, y0, y1, side:1|-1}
      - dot:        {type, c:[cx,cy], r_px:4.8}
      - label:      {type, text, at:[x,y], anchor:"tl|tc|tr|cl|cc|cr|bl|bc|br", size:27, underline:false, math:false}
    """
    w_cells = int(spec.get("w_cells", 26))
    h_cells = int(spec.get("h_cells", 9))
    pad_l, pad_t = int(round(CELL_PX)), int(round(CELL_PX))
    cw = int(round((w_cells + 2) * CELL_PX))
    ch = int(round((h_cells + 2) * CELL_PX))
    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    pen = HandPen(canvas, f"dsl_{seed}", seed_base=seed)
    ox, oy = float(pad_l), float(pad_t)

    def pt(pair):
        return (ox + float(pair[0]) * CELL_PX, oy + float(pair[1]) * CELL_PX)

    items = spec.get("items", [])
    labels = []

    # Pass 1: Geometry
    for idx, it in enumerate(items):
        t = it.get("type")
        s = seed + (idx + 1) * 37
        st = it.get("style", "main")
        if t == "label":
            labels.append((idx, it))
        elif t == "line":
            pen.line(pt(it["p0"]), pt(it["p1"]), kind=it.get("kind", "line"), stroke_class=st, seed=s)
        elif t == "arrow":
            pen.arrow(
                pt(it["p0"]),
                pt(it["p1"]),
                head_len_px=float(it.get("head_px", 15.0)),
                kind=it.get("kind", "ray"),
                stroke_class=st,
                double_head=bool(it.get("double", False)),
                seed=s,
            )
        elif t == "dashed":
            pen.dashed_line(
                pt(it["p0"]),
                pt(it["p1"]),
                dash_px=float(it.get("dash_px", 14.0)),
                gap_px=float(it.get("gap_px", 11.0)),
                stroke_class=it.get("style", "aux"),
                seed=s,
            )
        elif t == "curve":
            pts = [pt(p) for p in it["pts"]]
            pen.smooth_curve(pts, samples_per_seg=int(it.get("samples", 12)), stroke_class=st, seed=s)
        elif t == "func_curve":
            x0, x1 = float(it["x0"]), float(it["x1"])
            y0 = float(it["y0"])
            amp = float(it.get("amp", 1.5))
            fn_name = it.get("fn", "sin")
            cycles = float(it.get("cycles", 1.0))
            phase = float(it.get("phase", 0.0))
            decay = float(it.get("decay", 0.0))
            n_pts = int(it.get("n_pts", 29))
            ctrl = []
            for k in range(n_pts):
                u = k / float(n_pts - 1)
                x = ox + (x0 + (x1 - x0) * u) * CELL_PX
                env = math.exp(-decay * u) if decay else 1.0
                ang = 2.0 * math.pi * cycles * u + phase
                if fn_name == "cos":
                    val = math.cos(ang)
                elif fn_name == "exp":
                    val = math.exp(-cycles * u)
                else:
                    val = math.sin(ang)
                y = oy + (y0 - amp * env * val) * CELL_PX
                ctrl.append((x, y))
            pen.smooth_curve(ctrl, samples_per_seg=6, stroke_class=st, seed=s)
        elif t == "circle":
            cx, cy = pt(it["c"])
            pen.circle(cx, cy, float(it["r"]) * CELL_PX, stroke_class=st, seed=s)
        elif t == "rect":
            x0, y0, x1, y1 = it["box"]
            p0, p1 = pt((x0, y0)), pt((x1, y1))
            pen.rect(p0[0], p0[1], p1[0], p1[1], stroke_class=st, seed=s)
        elif t == "hatch_wall":
            xw = ox + float(it["x"]) * CELL_PX
            pen.hatch_wall(xw, oy + float(it["y0"]) * CELL_PX, oy + float(it["y1"]) * CELL_PX,
                           side=int(it.get("side", 1)), seed=s)
        elif t == "dot":
            cx, cy = pt(it["c"])
            pen.dot(cx, cy, radius_px=float(it.get("r_px", 4.8)), seed=s)

    # Pass 2: Labels strictly on top
    for idx, it in labels:
        lbl = renderer.render_label_png(
            it["text"],
            seed=seed + 1000 + idx * 19,
            font_size_pt=float(it.get("size", 27.0)),
            underline=bool(it.get("underline", False)),
            is_math=bool(it.get("math", False)),
        )
        lx, ly = pt(it["at"])
        pen.stamp_label(lbl, lx, ly, anchor=it.get("anchor", "tl"))

    return {
        "image": enforce_monochrome_black(canvas),
        "w_cells": w_cells,
        "h_cells": h_cells,
        "anchor_px": [pad_l, pad_t],
        "n_lines": max(1, h_cells // 2),
    }


# ---------------------------------------------------------------------------
# Declarative Hand-Drawn Monochrome Table Block (5x5 mm Grid)
# ---------------------------------------------------------------------------

def render_table_block(renderer, spec: dict, seed: int = 3000) -> dict:
    """
    Renders a hand-drawn monochrome table snapped to the 5x5 mm grid:
      - Outer borders: StrokeEngine main (1.38-1.42 pt)
      - Inner dividers: StrokeEngine aux (1.06 pt)
      - Cell contents: BOCHKAS_Pro_VF (weight 500) with natural human cell jitter
    spec keys: headers (list[str]), rows (list[list[str]]), col_widths (list[int] in cells),
               font_size_pt (default 28.0), row_h_cells (default 3).
    """
    headers = spec.get("headers", [])
    rows = spec.get("rows", [])
    n_cols = len(headers) if headers else (len(rows[0]) if rows else 1)
    w_cells = int(spec.get("w_cells", 26))
    col_widths = spec.get("col_widths")
    if not col_widths or len(col_widths) != n_cols:
        base_w = w_cells // n_cols
        col_widths = [base_w] * n_cols
        col_widths[-1] += w_cells - sum(col_widths)
    else:
        w_cells = int(sum(col_widths))

    font_pt = float(spec.get("font_size_pt", 27.5))
    all_rows = ([headers] if headers else []) + list(rows)
    rng = random.Random(seed)

    # Pre-render every cell to compute exact grid-quantized row heights (never shrinks text!)
    rendered_rows = []
    row_heights_cells = []
    for ri, row_vals in enumerate(all_rows):
        cells_out = []
        max_h_cells = int(spec.get("row_h_cells", 3))
        for ci, val in enumerate(row_vals):
            cw_c = max(2.0, col_widths[ci] - 0.8)
            has_frac = "{frac:" in val or "{sqrtfrac:" in val
            res = renderer.render_text_block(
                text=str(val),
                w_cells=cw_c,
                seed=seed + ri * 97 + ci * 13,
                align="left",
                font_size_pt=font_pt + (1.0 if ri == 0 and headers else 0.0),
                left_drift_mm_max=0.6,
                line_cells=2.5 if has_frac else 2.0,
            )
            cells_out.append(res)
            max_h_cells = max(max_h_cells, res["h_cells"] + 1)
        rendered_rows.append(cells_out)
        row_heights_cells.append(max_h_cells)

    h_cells = sum(row_heights_cells)
    pad_l, pad_t = int(round(CELL_PX)), int(round(CELL_PX))
    cw_px = int(round((w_cells + 2) * CELL_PX))
    ch_px = int(round((h_cells + 2) * CELL_PX))
    canvas = Image.new("RGBA", (cw_px, ch_px), (0, 0, 0, 0))
    pen = HandPen(canvas, f"tbl_{seed}", seed_base=seed)
    ox, oy = float(pad_l), float(pad_t)

    # Pass 1: Borders
    x_edges = [ox]
    for cw_c in col_widths:
        x_edges.append(x_edges[-1] + cw_c * CELL_PX)
    y_edges = [oy]
    for rh_c in row_heights_cells:
        y_edges.append(y_edges[-1] + rh_c * CELL_PX)

    pen.rect(x_edges[0], y_edges[0], x_edges[-1], y_edges[-1], stroke_class="main", seed=seed + 1)
    for ci in range(1, len(x_edges) - 1):
        pen.line((x_edges[ci], y_edges[0]), (x_edges[ci], y_edges[-1]), kind="table_inner", stroke_class="aux", seed=seed + 20 + ci)
    for ri in range(1, len(y_edges) - 1):
        st = "main" if (ri == 1 and headers) else "aux"
        pen.line((x_edges[0], y_edges[ri]), (x_edges[-1], y_edges[ri]), kind="table_inner", stroke_class=st, seed=seed + 60 + ri)

    # Pass 2: Cell text with subtle organic human cell alignment
    for ri, cells_out in enumerate(rendered_rows):
        y0, y1 = y_edges[ri], y_edges[ri + 1]
        for ci, res in enumerate(cells_out):
            x0, x1 = x_edges[ci], x_edges[ci + 1]
            im = res["image"]
            ax, ay = res["anchor_px"]
            jx = rng.uniform(0.18, 0.55) * CELL_PX
            jy = rng.uniform(0.10, 0.38) * CELL_PX
            dx = int(round(x0 + jx)) - ax
            dy = int(round(y0 + jy)) - ay
            sx0, sy0 = max(0, -dx), max(0, -dy)
            tx0, ty0 = max(0, dx), max(0, dy)
            wc = min(im.width - sx0, canvas.width - tx0)
            hc = min(im.height - sy0, canvas.height - ty0)
            if wc > 0 and hc > 0:
                canvas.alpha_composite(im.crop((sx0, sy0, sx0 + wc, sy0 + hc)), (tx0, ty0))

    return {
        "image": enforce_monochrome_black(canvas),
        "w_cells": w_cells,
        "h_cells": h_cells,
        "anchor_px": [pad_l, pad_t],
        "n_lines": len(all_rows),
    }


DIAGRAM_BUILDERS = {
    "diag_01_wave_fronts": build_diag_01_wave_fronts,
    "diag_02_wave_profile": build_diag_02_wave_profile,
    "diag_03_interference": build_diag_03_interference,
    "diag_04_standing_wave": build_diag_04_standing_wave,
}
