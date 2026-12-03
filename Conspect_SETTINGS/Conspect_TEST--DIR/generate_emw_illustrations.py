import math
import os
import random
from pathlib import Path
from PIL import Image, ImageFont

from conspect_engine import (
    FONT_PATH,
    HUMANIZE,
    HUMANIZE_LEVEL,
    IMG_ROOT,
    RULES_LOCK,
    enforce_monochrome_black,
    make_seed,
)
from stroke_engine import (
    AUX_KINDS,
    CANVAS_MARGIN_PX,
    SCALE,
    STROKE_AUX_MIN_PT,
    STROKE_MIN_PT,
    StrokeEngine,
)
from generate_illustrations import (
    CANVAS_W,
    INK_COLOR,
    DiagramBuilder,
    _render_math_text_img,
    _render_stacked_fraction_img,
    catmull_rom_spline,
    draw_quick_hand_arrow,
    draw_quick_hand_line,
    draw_fluid_curve,
    draw_hand_circle,
    draw_living_dashed_line,
)

OUTPUT_ROOT = IMG_ROOT


def _ellipse_points(cx, cy, rx, ry, n_pts=56, t0=0.0, t1=2.0 * math.pi, mod_amp=0.0, rng=None, occlude_back_x=None):
    """Generates smooth ellipse sample points, clipping back-half cleanly at cylinder walls [xL, xR]."""
    ph1 = rng.uniform(0.0, 2.0 * math.pi) if rng else 0.0
    ph2 = rng.uniform(0.0, 2.0 * math.pi) if rng else 1.1
    segments = [[]]
    n_steps = max(n_pts, 72)

    def _pt(ang):
        rm = 1.0 + mod_amp * (0.65 * math.sin(2.0 * ang + ph1) + 0.35 * math.cos(3.0 * ang + ph2))
        return cx + rx * rm * math.cos(ang), cy + ry * rm * math.sin(ang)

    prev_pt = None
    prev_hidden = False
    for i in range(n_steps + 1):
        t = i / float(n_steps)
        ang = t0 + (t1 - t0) * t
        x, y = _pt(ang)
        hidden = False
        if occlude_back_x is not None:
            xl, xr = occlude_back_x
            if math.sin(ang) < 0.0 and xl < x < xr:
                hidden = True
        if occlude_back_x is not None and prev_pt is not None and hidden != prev_hidden:
            xl, xr = occlude_back_x
            x0, y0 = prev_pt
            # Interpolate exact intersection with xl or xr cylinder wall
            for edge_x in (xl, xr):
                if (x0 - edge_x) * (x - edge_x) <= 0.0 and abs(x - x0) > 1e-6:
                    frac = (edge_x - x0) / (x - x0)
                    ix = edge_x
                    iy = y0 + frac * (y - y0)
                    if hidden:
                        segments[-1].append((ix, iy))
                        segments.append([])
                    else:
                        segments[-1].append((ix, iy))
                    break
            else:
                if hidden and segments[-1]:
                    segments.append([])
        if not hidden:
            segments[-1].append((x, y))
        prev_pt = (x, y)
        prev_hidden = hidden
    return [seg for seg in segments if len(seg) >= 2]


def _draw_hand_ellipse(b, cx, cy, rx, ry, width, rng, kind="curve", stroke_class=None,
                       occlude_back_x=None, double_front=False, start_ang=None):
    """Draws a realistic hand-drawn 3D tilted ellipse via StrokeEngine (with subtle overlap on back arc)."""
    lvl = b.level
    is_aux = (stroke_class == "aux") or (kind in AUX_KINDS)
    floor_px = b.px_for_page_pt(STROKE_AUX_MIN_PT if is_aux else STROKE_MIN_PT)
    w = max(float(width), floor_px)
    mod_amp = 0.011 * lvl if lvl > 0 else 0.0

    if occlude_back_x is not None:
        t0 = 0.0
        t1 = 2.0 * math.pi
    else:
        # Place start/overlap on back top arc (-pi/2) so front rim is always smooth & unbroken
        t0 = start_ang if start_ang is not None else (-0.5 * math.pi + rng.uniform(-0.35, 0.35))
        span = 2.0 * math.pi + rng.uniform(0.08, 0.24) * lvl
        t1 = t0 + span

    segs = _ellipse_points(cx, cy, rx, ry, n_pts=56, t0=t0, t1=t1, mod_amp=mod_amp, rng=rng, occlude_back_x=occlude_back_x)
    for seg in segs:
        pts_pt = [(px / SCALE, py / SCALE) for px, py in seg]
        b.engine.stroke(
            pts_pt, base_px=w, kind=kind, seed=rng, target=b.img,
            allow_overshoot_start=False, allow_overshoot_end=False,
            min_px=floor_px, stroke_class=stroke_class,
        )

    if double_front and lvl > 0:
        f_pts = _ellipse_points(cx, cy + 3.0 * lvl, rx * 0.995, ry * 1.03, n_pts=24,
                                t0=0.15, t1=math.pi - 0.15, mod_amp=mod_amp * 0.6, rng=rng)[0]
        pts_pt = [(px / SCALE, py / SCALE) for px, py in f_pts]
        b.engine.stroke(
            pts_pt, base_px=max(floor_px, w * 0.90), kind="main" if not is_aux else "aux",
            stroke_class=stroke_class or "main", seed=rng, target=b.img,
            allow_overshoot_start=False, allow_overshoot_end=False, min_px=floor_px,
        )


def _draw_barb_only(b, tip_x, tip_y, dir_x, dir_y, width, arrow_len, rng, kind="arrow_barb", stroke_class=None):
    """Draws two independent V-barbs pointing along unit-normalized (dir_x, dir_y) at (tip_x, tip_y)."""
    is_aux = (stroke_class == "aux") or (kind in AUX_KINDS)
    floor_px = b.px_for_page_pt(STROKE_AUX_MIN_PT if is_aux else STROKE_MIN_PT)
    w = max(float(width), floor_px)
    nrm = math.hypot(dir_x, dir_y) or 1.0
    ux, uy = dir_x / nrm, dir_y / nrm
    nx, ny = -uy, ux
    lvl = b.level
    asym = 0.08 * lvl
    for sgn in (1.0, -1.0):
        ang = math.radians(26.0 + rng.uniform(-3.0, 3.0) * lvl)
        alen = arrow_len * (1.0 + rng.uniform(-asym, asym))
        p_back = (
            (tip_x - alen * math.cos(ang) * ux + sgn * alen * math.sin(ang) * nx) / SCALE,
            (tip_y - alen * math.cos(ang) * uy + sgn * alen * math.sin(ang) * ny) / SCALE,
        )
        t_jit = 0.9 * lvl
        p_tip = ((tip_x + rng.uniform(-t_jit, t_jit)) / SCALE, (tip_y + rng.uniform(-t_jit, t_jit)) / SCALE)
        b.engine.stroke(
            [p_back, p_tip], base_px=w, kind=kind, stroke_class=stroke_class or ("aux" if is_aux else "main"),
            seed=rng, target=b.img, allow_overshoot_start=False, allow_overshoot_end=False, min_px=floor_px,
        )


def _draw_vertical_arrow(b, x, y_from, y_to, width, arrow_len, rng, kind="vector", stroke_class=None):
    draw_quick_hand_arrow(
        b.draw, x, y_from, x, y_to, width=width, arrow_len=arrow_len,
        overshoot_start=0, rng=rng, kind=kind, stroke_class=stroke_class,
    )


def _draw_wavy_edge(b, x1, x2, y0, amp, n_waves, width, rng):
    pts = []
    steps = n_waves * 4 + 1
    for k in range(steps):
        t = k / float(steps - 1)
        px = x1 + (x2 - x1) * t
        py = y0 + amp * math.sin(t * n_waves * 2.0 * math.pi) + rng.uniform(-3.0, 3.0) * b.level
        pts.append((px, py))
    draw_fluid_curve(b.draw, pts, width=width, rng=rng, kind="curve")


# ==============================================================================
# 1. MAGNET & INDUCED RING (Photo 1 top) + legend Ф ↑ -> B⃗ ↓ ↑ B⃗' (инд. тока)
# ==============================================================================
def generate_01_magnet_vortex(output_dir: Path):
    W, H = CANVAS_W, 990
    b = DiagramBuilder(W, H, "01_magnet_vortex", force_full_width=True)
    rng = b.child_rng("geom")
    w_main = b.w_main()
    w_aux = b.w_aux()
    w_bold = b.w_bold()

    # Scale typography at 100% page width (~8.0 px/pt): 216px=27.0pt (>=24pt), 160px=20.0pt (>=18pt)
    f_lbl = ImageFont.truetype(str(FONT_PATH), 216)
    f_sub = ImageFont.truetype(str(FONT_PATH), 160)
    f_big = ImageFont.truetype(str(FONT_PATH), 232)
    f_leg = ImageFont.truetype(str(FONT_PATH), 238)

    xL, xR = 390, 740
    cx = (xL + xR) // 2

    # N pole (top block with wavy upper cut)
    yN0, yN1 = 82, 316
    _draw_wavy_edge(b, xL, xR, yN0, amp=13.0, n_waves=3, width=w_main, rng=rng)
    draw_quick_hand_line(b.draw, xL, yN0, xL, yN1, width=w_main, overshoot_start=0, overshoot_end=0, rng=rng)
    draw_quick_hand_line(b.draw, xR, yN0, xR, yN1, width=w_main, overshoot_start=0, overshoot_end=0, rng=rng)
    draw_quick_hand_line(b.draw, xL, yN1, xR, yN1, width=w_main, overshoot_start=0, overshoot_end=0, rng=rng)
    b.place_text(cx, (yN0 + yN1) // 2 + 8, "N", f_base=f_big, anchor="mm")

    # S pole (bottom block with oblique hatching & wavy bottom edge)
    yS0, yS1 = 620, 896
    draw_quick_hand_line(b.draw, xL, yS0, xR, yS0, width=w_main, overshoot_start=0, overshoot_end=0, rng=rng)
    draw_quick_hand_line(b.draw, xL, yS0, xL, yS1, width=w_main, overshoot_start=0, overshoot_end=0, rng=rng)
    draw_quick_hand_line(b.draw, xR, yS0, xR, yS1, width=w_main, overshoot_start=0, overshoot_end=0, rng=rng)
    _draw_wavy_edge(b, xL, xR, yS1, amp=12.0, n_waves=3, width=w_main, rng=rng)

    s_box = b.place_text(cx, (yS0 + yS1) // 2 + 4, "S", f_base=f_big, anchor="mm")
    pad_h = 22
    sb_ex = (s_box[0] - pad_h, s_box[1] - pad_h, s_box[2] + pad_h, s_box[3] + pad_h)

    # Diagonal 45-deg hatching clipped strictly inside S block and skipping around "S" label
    for off in range(-280, 420, 42):
        # Line y - yS0 = (yS1 - yS0) - (x - xL - off) -> upward-right 45 deg
        pts_in = []
        for s_t in range(0, 120):
            t = s_t / 119.0
            px = xL + 10 + t * (xR - xL - 20)
            py = yS1 - 12 - (px - xL - off) * 0.92
            if yS0 + 10 <= py <= yS1 - 10:
                if not (sb_ex[0] <= px <= sb_ex[2] and sb_ex[1] <= py <= sb_ex[3]):
                    pts_in.append((px, py))
                else:
                    if len(pts_in) >= 2:
                        draw_quick_hand_line(b.draw, pts_in[0][0], pts_in[0][1], pts_in[-1][0], pts_in[-1][1],
                                             width=w_aux, overshoot_start=0, overshoot_end=0, rng=rng, kind="hatch")
                    pts_in = []
        if len(pts_in) >= 2:
            draw_quick_hand_line(b.draw, pts_in[0][0], pts_in[0][1], pts_in[-1][0], pts_in[-1][1],
                                 width=w_aux, overshoot_start=0, overshoot_end=0, rng=rng, kind="hatch")

    # 3 downward magnetic field arrows across N -> S gap
    for ax in (436, 565, 694):
        draw_quick_hand_arrow(b.draw, ax, yN1 + 8, ax, yS0 - 8, width=w_aux, arrow_len=36,
                              overshoot_start=0, rng=rng, kind="aux", stroke_class="aux")

    # Vertical dashed upward B' arrow inside conducting ring
    xd_up = 510
    draw_living_dashed_line(b.draw, xd_up, yS0 - 10, xd_up, yN1 + 26, width=w_aux, dash=32, gap=22, rng=rng)
    _draw_barb_only(b, xd_up, yN1 + 26, 0.0, -1.0, width=w_aux, arrow_len=30, rng=rng, kind="aux", stroke_class="aux")

    # Conducting ring in gap + doubled front stroke + opposing loop arrows matching photo
    rcy = (yN1 + yS0) // 2 + 2
    _draw_hand_ellipse(b, cx, rcy, rx=226, ry=54, width=w_main, rng=rng, kind="curve", double_front=True)
    # Front-left arrow pointing right/slightly down, back-right arrow pointing left/up (clear of ax=694)
    _draw_barb_only(b, cx - 105, rcy + 47, 1.0, 0.14, width=w_bold, arrow_len=40, rng=rng)
    _draw_barb_only(b, cx + 65, rcy - 52, -0.99, -0.07, width=w_bold, arrow_len=40, rng=rng)

    # Labels beside gap: {vec:B} + upward arrow, I_инд below
    b.place_text(880, 325, "{vec:B}", f_base=f_lbl, anchor="mm")
    _draw_vertical_arrow(b, 1005, 420, 215, width=w_main, arrow_len=42, rng=rng)
    b.place_text(865, 528, "I_инд", f_base=f_lbl, f_sub=f_sub, anchor="lm")

    # Right legend matching photo layout: Φ ↑ → B⃗ ↓ ↑ B⃗' (инд. тока)
    # Draw crisp handwritten capital physics Φ (vertical stem + oval) via StrokeEngine
    phi_x, phi_y = 1230, 445
    draw_quick_hand_line(b.draw, phi_x, phi_y - 72, phi_x, phi_y + 72, width=w_main, overshoot_start=0, overshoot_end=0, rng=rng, kind="glyph")
    _draw_hand_ellipse(b, phi_x, phi_y - 2, rx=46, ry=34, width=w_main, rng=rng, kind="glyph")
    b.place_text(1298, 445, "{sym:up} → {vec:B} {sym:down} {sym:up} {vec:B}' (инд. тока)", f_base=f_leg, f_sub=f_sub, anchor="lm")

    b.save(output_dir / "01_magnet_vortex.png")


# ==============================================================================
# 2. TWO SIDE-BY-SIDE VORTEX FIELD CONFIGURATIONS (Photo 1 middle)
# ==============================================================================
def generate_02_vortex_field_lines(output_dir: Path):
    W, H = CANVAS_W, 1020
    b = DiagramBuilder(W, H, "02_vortex_field_lines", force_full_width=True)
    rng = b.child_rng("geom")
    w_main = b.w_main()
    w_aux = b.w_aux()

    f_lbl = ImageFont.truetype(str(FONT_PATH), 216)

    # --- LEFT FIGURE: B⃗ ↑ (CCW electric field E⃗ loops around vertical arrows down) ---
    cxL, cyL = 680, 465
    rxL, ryL = 435, 118
    for r_scale, cls in ((1.0, "main"), (0.68, "aux"), (0.34, "aux")):
        _draw_hand_ellipse(
            b, cxL, cyL, rxL * r_scale, ryL * r_scale,
            width=w_main if cls == "main" else w_aux,
            rng=rng, kind="curve" if cls == "main" else "aux", stroke_class=cls,
        )
    # 3 vertical downward field lines through ellipses
    for ax in (cxL - 195, cxL, cxL + 195):
        _draw_vertical_arrow(b, ax, 175, 745, width=w_main, arrow_len=42, rng=rng)

    # CCW arrows on front arcs (bottom pointing right, lower-right pointing up-right, inner front pointing right)
    _draw_barb_only(b, cxL - 95, cyL + ryL * 0.96, 1.0, 0.08, width=w_main, arrow_len=36, rng=rng)
    _draw_barb_only(b, cxL + 295, cyL + 87, 0.97, -0.24, width=w_main, arrow_len=34, rng=rng)
    _draw_barb_only(b, cxL + 85, cyL + ryL * 0.31, 0.95, -0.25, width=w_main, arrow_len=32, rng=rng)

    # Tangent E⃗ vectors with anchor dots on outer ellipse
    # Left down-left tangent
    tx1, ty1 = cxL - 378, cyL + 56
    draw_hand_circle(b.draw, tx1, ty1, 10, fill=INK_COLOR, rng=rng)
    draw_quick_hand_arrow(b.draw, tx1, ty1, tx1 - 155, ty1 + 175, width=w_main, arrow_len=40, overshoot_start=0, rng=rng)
    b.place_text(tx1 - 210, ty1 + 130, "{vec:E}", f_base=f_lbl, anchor="mm")

    # Right up-right tangent
    tx2, ty2 = cxL + 378, cyL + 58
    draw_hand_circle(b.draw, tx2, ty2, 10, fill=INK_COLOR, rng=rng)
    draw_quick_hand_arrow(b.draw, tx2, ty2, tx2 + 165, ty2 - 145, width=w_main, arrow_len=40, overshoot_start=0, rng=rng)
    b.place_text(tx2 + 170, ty2 + 25, "{vec:E}", f_base=f_lbl, anchor="mm")

    b.place_text(cxL + 335, 115, "{vec:B} {sym:up}", f_base=f_lbl, anchor="mm")
    b.place_text(cxL - 285, 895, "МП {sym:up}", f_base=f_lbl, anchor="mm")

    # --- RIGHT FIGURE: B⃗ ↓ (CW electric field E⃗ loops around vertical arrows down) ---
    cxR, cyR = 2070, 450
    rxR, ryR = 445, 112
    for r_scale, cls in ((1.0, "main"), (0.58, "aux"), (0.26, "aux")):
        _draw_hand_ellipse(
            b, cxR, cyR, rxR * r_scale, ryR * r_scale,
            width=w_main if cls == "main" else w_aux,
            rng=rng, kind="curve" if cls == "main" else "aux", stroke_class=cls,
        )
    for ax in (cxR - 195, cxR, cxR + 195):
        _draw_vertical_arrow(b, ax, 175, 745, width=w_main, arrow_len=42, rng=rng)

    # CW arrows on front arcs pointing left
    _draw_barb_only(b, cxR - 315, cyR + 79, -0.97, -0.25, width=w_main, arrow_len=36, rng=rng)
    _draw_barb_only(b, cxR - 150, cyR + ryR * 0.50, -0.94, -0.22, width=w_main, arrow_len=32, rng=rng)
    _draw_barb_only(b, cxR - 45, cyR + ryR * 0.23, -0.98, -0.15, width=w_main, arrow_len=30, rng=rng)

    # Tangent E⃗ from left end of outer ellipse going up-right (clear of leftmost vertical arrow)
    tx3, ty3 = cxR - 438, cyR + 10
    draw_hand_circle(b.draw, tx3, ty3, 10, fill=INK_COLOR, rng=rng)
    draw_quick_hand_arrow(b.draw, tx3, ty3, tx3 + 150, ty3 - 235, width=w_main, arrow_len=42, overshoot_start=0, rng=rng)
    b.place_text(tx3 - 20, ty3 - 210, "{vec:E}", f_base=f_lbl, anchor="mm")

    b.place_text(cxR + 470, 125, "{vec:B} {sym:down}", f_base=f_lbl, anchor="mm")
    b.place_text(cxR - 175, 895, "МП {sym:down}", f_base=f_lbl, anchor="mm")

    b.save(output_dir / "02_vortex_field_lines.png")


# ==============================================================================
# 3. WIRE WITH CURRENT + 3 MAGNETIC FIELD RINGS + B_1=B_2=B_3 FORMULA (Photo 1 mid)
# ==============================================================================
def generate_03_wire_magnetic_field(output_dir: Path):
    W, H = CANVAS_W, 920
    b = DiagramBuilder(W, H, "03_wire_magnetic_field", force_full_width=True)
    rng = b.child_rng("geom")
    w_main = b.w_main()
    w_aux = b.w_aux()

    f_lbl = ImageFont.truetype(str(FONT_PATH), 216)
    f_sub = ImageFont.truetype(str(FONT_PATH), 160)
    f_big = ImageFont.truetype(str(FONT_PATH), 232)

    cx = 540
    cyl_hw = 105
    xL, xR = cx - cyl_hw, cx + cyl_hw
    y_top, y_bot = 130, 840

    # Wire cylinder + top elliptical cross section + downward I arrow
    _draw_hand_ellipse(b, cx, y_top, cyl_hw, 32, width=w_main, rng=rng, start_ang=0.4)
    draw_quick_hand_line(b.draw, xL, y_top, xL, y_bot, width=w_main, overshoot_start=0, overshoot_end=0, rng=rng)
    draw_quick_hand_line(b.draw, xR, y_top, xR, y_bot, width=w_main, overshoot_start=0, overshoot_end=0, rng=rng)
    _draw_vertical_arrow(b, cx, y_top + 115, y_top + 370, width=w_main, arrow_len=44, rng=rng)
    b.place_text(xR + 80, y_top + 15, "I", f_base=f_lbl, anchor="mm")

    # Three field rings (back occluded by opaque cylinder)
    # Ring 1: r arrow + dot 1 + B_1
    y1, rx1, ry1 = 295, 285, 82
    _draw_hand_ellipse(b, cx, y1, rx1, ry1, width=w_main, rng=rng, occlude_back_x=(xL - 8, xR + 8))
    dot1 = (cx + rx1 * 0.94, y1 + ry1 * 0.34)
    draw_quick_hand_arrow(b.draw, cx + 10, dot1[1], dot1[0] - 12, dot1[1], width=w_aux, arrow_len=32, overshoot_start=0, rng=rng, stroke_class="aux")
    draw_hand_circle(b.draw, dot1[0], dot1[1], 12, fill=INK_COLOR, rng=rng)
    b.place_text(cx + 175, dot1[1] - 46, "r", f_base=f_lbl, anchor="mm")
    b.place_text(dot1[0] + 68, dot1[1] - 58, "1", f_base=f_lbl, anchor="mm")
    b.place_text(dot1[0] + 84, dot1[1] + 58, "B_1", f_base=f_lbl, f_sub=f_sub, anchor="mm")

    # Ring 2: dot 2 + B_2
    y2, rx2, ry2 = 525, 255, 64
    _draw_hand_ellipse(b, cx, y2, rx2, ry2, width=w_main, rng=rng, occlude_back_x=(xL - 8, xR + 8))
    dot2 = (cx + rx2 * 0.72, y2 + ry2 * 0.69)
    draw_hand_circle(b.draw, dot2[0], dot2[1], 12, fill=INK_COLOR, rng=rng)
    b.place_text(cx + rx2 + 65, y2 - 26, "2", f_base=f_lbl, anchor="mm")
    b.place_text(dot2[0] + 104, dot2[1] + 40, "B_2", f_base=f_lbl, f_sub=f_sub, anchor="mm")

    # Ring 3: dot 3 + B_3
    y3, rx3, ry3 = 755, 285, 72
    _draw_hand_ellipse(b, cx, y3, rx3, ry3, width=w_main, rng=rng, occlude_back_x=(xL - 8, xR + 8))
    dot3 = (cx + rx3 * 0.68, y3 + ry3 * 0.73)
    draw_hand_circle(b.draw, dot3[0], dot3[1], 12, fill=INK_COLOR, rng=rng)
    b.place_text(cx + rx3 + 105, y3 + 6, "B_3", f_base=f_lbl, f_sub=f_sub, anchor="mm")
    b.place_text(dot3[0] + 24, y3 + 122, "3", f_base=f_lbl, anchor="mm")

    # Right formula (exact match to photo top-right)
    b.place_fraction_expr(
        1860, 445,
        ["B_1 = B_2 = B_3 = µ_0 ", ("frac", "I", "2πr")],
        f_base=f_big, f_sub=f_sub, anchor="mm",
    )

    b.save(output_dir / "03_wire_magnetic_field.png")


# ==============================================================================
# 4. CAPACITOR + POINTS B1..B3 + DISPLACEMENT CURRENT BRACED SYSTEM (Photo 1 bot)
# ==============================================================================
def _draw_curly_brace(b, x_spine, y_top, y_bot, x_tip, width, rng):
    """Draws a multi-segment vertical left curly brace '{' cleanly via StrokeEngine."""
    ym = 0.5 * (y_top + y_bot)
    h = y_bot - y_top
    pts = [
        (x_spine + 38, y_top),
        (x_spine + 10, y_top + h * 0.06),
        (x_spine + 2, y_top + h * 0.24),
        (x_spine - 4, ym - h * 0.08),
        (x_tip, ym),
        (x_spine - 4, ym + h * 0.08),
        (x_spine + 2, y_bot - h * 0.24),
        (x_spine + 12, y_bot - h * 0.06),
        (x_spine + 40, y_bot),
    ]
    draw_fluid_curve(b.draw, pts, width=width, rng=rng, kind="bracket")


def _draw_plus(b, cx, cy, half_sz, width, rng):
    draw_quick_hand_line(b.draw, cx - half_sz, cy, cx + half_sz, cy, width=width, overshoot_start=0, overshoot_end=0, rng=rng, kind="aux", stroke_class="aux")
    draw_quick_hand_line(b.draw, cx, cy - half_sz, cx, cy + half_sz, width=width, overshoot_start=0, overshoot_end=0, rng=rng, kind="aux", stroke_class="aux")


def _draw_minus(b, cx, cy, half_sz, width, rng):
    draw_quick_hand_line(b.draw, cx - half_sz, cy, cx + half_sz, cy, width=width, overshoot_start=0, overshoot_end=0, rng=rng, kind="aux", stroke_class="aux")


def generate_04_capacitor_displacement(output_dir: Path):
    W, H = CANVAS_W, 1040
    b = DiagramBuilder(W, H, "04_capacitor_displacement", force_full_width=True)
    b.extra_meta["has_brace"] = True
    rng = b.child_rng("geom")
    w_main = b.w_main()
    w_aux = b.w_aux()

    f_lbl = ImageFont.truetype(str(FONT_PATH), 212)
    f_sub = ImageFont.truetype(str(FONT_PATH), 158)
    f_big = ImageFont.truetype(str(FONT_PATH), 224)

    cx = 560
    hw = 58
    y_top, y_plate1, y_plate2, y_bot = 88, 410, 635, 955
    rx, ry = 245, 76

    # Top lead wire (opaque cylinder stopping cleanly at top plate)
    _draw_hand_ellipse(b, cx, y_top, hw, 20, width=w_main, rng=rng, start_ang=0.4)
    draw_quick_hand_line(b.draw, cx - hw, y_top, cx - hw, y_plate1 + 12, width=w_main, overshoot_start=0, overshoot_end=0, rng=rng)
    draw_quick_hand_line(b.draw, cx + hw, y_top, cx + hw, y_plate1 + 12, width=w_main, overshoot_start=0, overshoot_end=0, rng=rng)
    b.place_text(cx + hw + 60, y_top + 12, "I", f_base=f_lbl, anchor="mm")

    # Upper capacitor plate (+ signs) - back occluded behind top wire, kept safely clear inside rim
    _draw_hand_ellipse(b, cx, y_plate1, rx, ry, width=w_main, rng=rng, occlude_back_x=(cx - hw - 6, cx + hw + 6))
    for px, py in [(cx - 175, y_plate1 - 18), (cx - 190, y_plate1 + 14), (cx - 115, y_plate1 + 26),
                   (cx - 25, y_plate1 + 32), (cx + 110, y_plate1 - 24), (cx + 175, y_plate1 + 2), (cx + 125, y_plate1 + 28)]:
        _draw_plus(b, px, py, 14, width=w_aux, rng=rng)

    # Lower capacitor plate (- signs)
    _draw_hand_ellipse(b, cx, y_plate2, rx, ry, width=w_main, rng=rng)
    for mx, my in [(cx - 165, y_plate2 + 34), (cx - 60, y_plate2 + 44), (cx + 55, y_plate2 + 42), (cx + 165, y_plate2 + 32)]:
        _draw_minus(b, mx, my, 17, width=w_aux, rng=rng)

    # 4 vertical downward E arrows between plates
    for ax in (cx - 180, cx - 72, cx + 62, cx + 172):
        _draw_vertical_arrow(b, ax, y_plate1 + 78, y_plate2 + 6, width=w_aux, arrow_len=34, rng=rng, kind="aux", stroke_class="aux")
    b.place_text(cx - rx - 75, (y_plate1 + y_plate2) // 2 + 18, "{vec:E}", f_base=f_lbl, anchor="mm")

    # Bottom lead wire below lower plate
    draw_quick_hand_line(b.draw, cx - hw, y_plate2 + ry - 4, cx - hw, y_bot, width=w_main, overshoot_start=0, overshoot_end=0, rng=rng)
    draw_quick_hand_line(b.draw, cx + hw, y_plate2 + ry - 4, cx + hw, y_bot, width=w_main, overshoot_start=0, overshoot_end=0, rng=rng)

    # Three points • B_1, • B_2, • B_3 right of capacitor
    for dy, lbl in ((255, "B_1"), (545, "B_2"), (785, "B_3")):
        dx_pt = cx + rx + 85
        draw_hand_circle(b.draw, dx_pt, dy, 10, fill=INK_COLOR, rng=rng)
        b.place_text(dx_pt + 48, dy, lbl, f_base=f_lbl, f_sub=f_sub, anchor="lm")

    # Right side: I = dq/dt + curly brace system via StrokeEngine
    b.place_fraction_expr(1465, 225, ["I = ", ("frac", "dq", "dt")], f_base=f_big, f_sub=f_sub, anchor="lm")
    _draw_curly_brace(b, x_spine=1415, y_top=435, y_bot=910, x_tip=1362, width=w_main, rng=rng)
    b.place_fraction_expr(
        1495, 560,
        ["C = ", ("frac", "q", "U"), " ,  C = ", ("frac", "{sym:epsilon}{sym:epsilon}_0 S", "d")],
        f_base=f_lbl, f_sub=f_sub, anchor="lm",
    )
    b.place_text(1495, 830, "U = E d", f_base=f_lbl, anchor="lm")

    b.save(output_dir / "04_capacitor_displacement.png")


# ==============================================================================
# 5. VORTEX MAGNETIC FIELD GENERATED BY CHANGING E⃗ (Photo 2 upper left)
# ==============================================================================
def generate_05_displacement_vortex(output_dir: Path):
    W, H = CANVAS_W, 840
    b = DiagramBuilder(W, H, "05_displacement_vortex", force_full_width=True)
    rng = b.child_rng("geom")
    w_main = b.w_main()
    w_aux = b.w_aux()

    f_lbl = ImageFont.truetype(str(FONT_PATH), 216)

    cx, cy = 1380, 445
    rx, ry = 540, 128
    for r_scale, cls in ((1.0, "main"), (0.64, "aux"), (0.31, "aux")):
        _draw_hand_ellipse(
            b, cx, cy, rx * r_scale, ry * r_scale,
            width=w_main if cls == "main" else w_aux,
            rng=rng, kind="curve" if cls == "main" else "aux", stroke_class=cls,
        )

    for ax in (cx - 245, cx, cx + 245):
        _draw_vertical_arrow(b, ax, 145, 675, width=w_main, arrow_len=44, rng=rng)

    # Front outer ellipse arrow pointing left (<-) as in photo 2
    _draw_barb_only(b, cx - 395, cy + 87, -0.97, -0.24, width=w_main, arrow_len=40, rng=rng)

    # Top-left tangent B⃗ vector going up-right (stops cleanly left of leftmost vertical arrow)
    txL, tyL = cx - rx * 0.96, cy + 16
    draw_hand_circle(b.draw, txL, tyL, 10, fill=INK_COLOR, rng=rng)
    draw_quick_hand_arrow(b.draw, txL, tyL, cx - 295, tyL - 220, width=w_main, arrow_len=42, overshoot_start=0, rng=rng)
    b.place_text(txL + 20, tyL - 230, "{vec:B}", f_base=f_lbl, anchor="mm")

    # Bottom-right tangent B⃗ vector going down-left (clears vertical arrow tips)
    txR, tyR = cx + rx * 0.91, cy + 44
    draw_hand_circle(b.draw, txR, tyR, 10, fill=INK_COLOR, rng=rng)
    draw_quick_hand_arrow(b.draw, txR, tyR, cx + 295, tyR + 255, width=w_main, arrow_len=42, overshoot_start=0, rng=rng)
    b.place_text(cx + 425, tyR + 245, "{vec:B}", f_base=f_lbl, anchor="mm")

    # Top right label E⃗ ↑
    b.place_text(cx + rx + 115, 195, "{vec:E} {sym:up}", f_base=f_lbl, anchor="mm")

    b.save(output_dir / "05_displacement_vortex.png")


# ==============================================================================
# 6. MAXWELL EQUATIONS TABLE (Photo 2 lower half)
# ==============================================================================
def _render_cell_item_img(item, f_cell, f_sub, rng, level):
    """Renders either a wrapped line string or a mixed fraction-expr parts list into tight monochrome RGBA."""
    if isinstance(item, str):
        im, _ = _render_math_text_img(item, f_cell, f_sub, rng=rng, level=level)
        return im
    if isinstance(item, tuple) and item[0] == "expr":
        parts = item[1]
        rendered = []
        max_above = 0.0
        max_below = 0.0
        total_w = 0
        scale_ratio = f_cell.size / 272.0
        y_mid_off = 10.1 * SCALE * scale_ratio
        for p in parts:
            if isinstance(p, tuple) and p[0] == "frac":
                fim, bar_rel = _render_stacked_fraction_img(p[1], p[2], f_cell, f_sub, rng=rng, level=level)
                rendered.append((fim, bar_rel, 0))
                max_above = max(max_above, bar_rel)
                max_below = max(max_below, fim.size[1] - bar_rel)
                total_w += fim.size[0]
            else:
                lead = len(p) - len(p.lstrip(" "))
                lead_px = lead * int(round(14 * scale_ratio))
                tim, base_rel = _render_math_text_img(p.strip() or p, f_cell, f_sub, rng=rng, level=level)
                mid_rel = base_rel - y_mid_off
                rendered.append((tim, mid_rel, lead_px))
                max_above = max(max_above, mid_rel)
                max_below = max(max_below, tim.size[1] - mid_rel)
                total_w += tim.size[0] + lead_px
            total_w += int(round(10 * scale_ratio))
        total_w = max(10, total_w - int(round(10 * scale_ratio)))
        total_h = int(math.ceil(max_above + max_below))
        comp = Image.new("RGBA", (total_w + 16, total_h + 16), (0, 0, 0, 0))
        axis_y = max_above + 8
        cx = 4
        for rim, axis_rel, lead_px in rendered:
            cx += lead_px
            comp.alpha_composite(rim, (cx, int(round(axis_y - axis_rel))))
            cx += rim.size[0] + int(round(10 * scale_ratio))
        bb = comp.getbbox()
        return enforce_monochrome_black(comp.crop(bb) if bb else comp)
    raise ValueError(f"Unknown cell item: {item!r}")


def _apply_natural_tilt(im: Image.Image, angle_deg: float) -> Image.Image:
    """Applies subtle handwritten micro-tilt strictly in monochrome alpha (D18-safe)."""
    if abs(angle_deg) < 0.05:
        return im
    alpha = im.split()[3].rotate(angle_deg, resample=Image.BICUBIC, expand=True)
    rgba = Image.new("RGBA", alpha.size, (0, 0, 0, 0))
    rgba.paste((0, 0, 0, 255), mask=alpha)
    bb = rgba.getbbox()
    return enforce_monochrome_black(rgba.crop(bb) if bb else rgba)


def _hyphenate_table_word(word: str):
    """Syllable hyphenation table for long Russian words in wide-font table columns."""
    hyph_map = {
        "порождается": ["порожда-", "ется"],
        "показывает": ["показы-", "вает"],
        "рождается": ["рожда-", "ется"],
        "описывает": ["описы-", "вает"],
        "операция,": ["опера-", "ция,"],
        "меняется": ["меня-", "ется"],
        "вихревое.": ["вихре-", "вое."],
    }
    return hyph_map.get(word, [word])


def _wrap_prose_lines(text: str, max_w_px: int, f_cell, f_sub, rng, level):
    """Wraps cell prose on word boundaries with Russian syllable hyphenation fallback."""
    raw_words = text.split(" ")
    words = []
    for w in raw_words:
        im, _ = _render_math_text_img(w, f_cell, f_sub, rng=rng, level=level)
        if im.size[0] > max_w_px:
            words.extend(_hyphenate_table_word(w))
        else:
            words.append(w)

    lines = []
    cur = []
    for w in words:
        cand = " ".join(cur + [w])
        im, _ = _render_math_text_img(cand, f_cell, f_sub, rng=rng, level=level)
        if cur and im.size[0] > max_w_px:
            lines.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(" ".join(cur))
    return lines


def _render_maxwell_table_part(output_dir: Path, part_idx: int, rows_spec, col_bounds, f_cell, f_sub, f_note):
    """Renders one part of the Maxwell table (100% width, >=38pt cell text, natural human alignment)."""
    W = CANVAS_W
    x_outer_l, x_outer_r = col_bounds[0][0], col_bounds[-1][1]
    pad_x = 24
    pad_y = 32
    line_gap = 10
    drift_headroom_px = 40

    tbl_cfg = HUMANIZE.get("table", {})
    lvl = HUMANIZE_LEVEL
    rng_tbl = random.Random(make_seed("maxwell_table_layout", f"p{part_idx}"))
    rng_align = random.Random(make_seed("maxwell_table_align", f"p{part_idx}"))

    item_rot_max = float(tbl_cfg.get("item_rot_deg", 0.75)) * lvl
    gap_jit_lo, gap_jit_hi = tbl_cfg.get("line_gap_jitter_px", [-3, 7])
    hdr_x_jit = float(tbl_cfg.get("hdr_x_jitter_frac", 0.30))
    hdr_y_lo, hdr_y_hi = tbl_cfg.get("hdr_y_jitter_range_frac", [0.30, 0.65])
    cell_x_max = float(tbl_cfg.get("cell_x_jitter_max_frac", 0.55))
    cell_y_lo, cell_y_hi = tbl_cfg.get("cell_y_jitter_range_frac", [0.12, 0.58])
    prose_drift_px = float(tbl_cfg.get("prose_line_x_drift_px", 24.0)) * lvl

    # Pass 0: Render & tilt cell items and pre-roll vertical line gaps so row heights strictly fit
    rendered_rows = []
    for r_idx, row in enumerate(rows_spec):
        cell_renders = []
        row_h = 0
        is_hdr = bool(row.get("is_header", False))
        for c_idx, cell in enumerate(row["cells"]):
            cx1, cx2 = col_bounds[c_idx]
            usable_w = (cx2 - cx1) - 2 * pad_x
            cf = cell.get("font", f_cell)
            item_imgs = []
            if cell["align"] == "wrap":
                wrap_w = max(120, usable_w - drift_headroom_px)
                wrapped = _wrap_prose_lines(cell["text"], wrap_w, cf, f_sub, rng_tbl, lvl)
                for wl in wrapped:
                    im = _render_cell_item_img(wl, cf, f_sub, rng_tbl, lvl)
                    im = _apply_natural_tilt(im, rng_align.uniform(-item_rot_max, item_rot_max))
                    item_imgs.append(("img", im, wl, cf.size))
            else:
                for it in cell["items"]:
                    if isinstance(it, dict) and "note_row" in it:
                        notes = []
                        max_nh = 0
                        for ntxt, nx_off in it["note_row"]:
                            nim, _ = _render_math_text_img(ntxt, f_note, f_sub, rng=rng_tbl, level=lvl)
                            nim = _apply_natural_tilt(nim, rng_align.uniform(-item_rot_max, item_rot_max))
                            max_nh = max(max_nh, nim.size[1])
                            notes.append((nim, nx_off, ntxt))
                        item_imgs.append(("notes", notes, max_nh, f_note.size))
                    else:
                        im = _render_cell_item_img(it, cf, f_sub, rng_tbl, lvl)
                        im = _apply_natural_tilt(im, rng_align.uniform(-item_rot_max, item_rot_max))
                        item_imgs.append(("img", im, str(it), cf.size))

            pre_gaps = []
            content_h = 0
            for k_it, entry in enumerate(item_imgs):
                if entry[0] == "img":
                    if k_it > 0:
                        prev_was_note = (item_imgs[k_it - 1][0] == "notes")
                        g_val = (32 if prev_was_note else line_gap) + int(round(rng_align.uniform(gap_jit_lo, gap_jit_hi) * lvl))
                        g_val = max(4, g_val)
                        pre_gaps.append(g_val)
                        content_h += g_val
                    else:
                        pre_gaps.append(0)
                    content_h += entry[1].size[1]
                else:
                    g_val = int(round(rng_align.uniform(-6, 4) * lvl))
                    pre_gaps.append(g_val)
                    content_h += max(12, entry[2] + 18 + g_val)

            row_h = max(row_h, content_h + 2 * pad_y)
            cell_renders.append((item_imgs, pre_gaps, content_h, cell["align"], is_hdr))
        rendered_rows.append((row_h, cell_renders))

    y_top_outer = 34
    y_rows = [y_top_outer]
    for rh, _ in rendered_rows:
        y_rows.append(y_rows[-1] + rh)
    H = y_rows[-1] + 34

    fig_id = f"06_maxwell_table_p{part_idx}"
    b = DiagramBuilder(W, H, fig_id, force_full_width=True)
    w_main = b.w_main()
    w_aux = b.w_aux()
    rng = b.child_rng("tbl")

    # Pass 1: Outer border (table_outer -> main stroke class) + internal row/col lines (table_inner -> aux class)
    y_bot_outer = y_rows[-1]
    outer_edges = [
        (x_outer_l, y_top_outer, x_outer_r, y_top_outer),
        (x_outer_r, y_top_outer, x_outer_r, y_bot_outer),
        (x_outer_r, y_bot_outer, x_outer_l, y_bot_outer),
        (x_outer_l, y_bot_outer, x_outer_l, y_top_outer),
    ]
    for x1, y1, x2, y2 in outer_edges:
        draw_quick_hand_line(b.draw, x1, y1, x2, y2, width=w_main, rng=rng, kind="table_outer", stroke_class="main")

    for yr in y_rows[1:-1]:
        draw_quick_hand_line(b.draw, x_outer_l, yr, x_outer_r, yr, width=w_aux, rng=rng, kind="table_inner", stroke_class="aux")
    for xc, _ in col_bounds[1:]:
        draw_quick_hand_line(b.draw, xc, y_top_outer, xc, y_bot_outer, width=w_aux, rng=rng, kind="table_inner", stroke_class="aux")

    # Pass 2: Composite cell text with seeded organic random (x, y) placement + D35/D36 metadata
    cell_checks = []
    for r_idx, (row_h, cell_renders) in enumerate(rendered_rows):
        cy1, cy2 = y_rows[r_idx], y_rows[r_idx + 1]
        for c_idx, (item_imgs, pre_gaps, content_h, align_mode, is_hdr) in enumerate(cell_renders):
            cx1, cx2 = col_bounds[c_idx]
            cell_box = [cx1, cy1, cx2, cy2]
            v_slack = max(0, (cy2 - cy1) - 2 * pad_y - content_h)
            if is_hdr:
                y_frac = rng_align.uniform(hdr_y_lo, hdr_y_hi)
            else:
                y_frac = rng_align.uniform(cell_y_lo, cell_y_hi)
            curr_y = cy1 + pad_y + int(round(v_slack * y_frac * lvl))

            # Precompute cell-level organic horizontal base for prose & formulas
            img_widths = [e[1].size[0] for e in item_imgs if e[0] == "img"]
            min_h_slack = min([max(0, (cx2 - cx1) - 2 * pad_x - w) for w in img_widths], default=0)
            prose_base_dx = rng_align.uniform(0.0, min(36.0, min_h_slack * 0.60)) * lvl
            prose_drift = rng_align.uniform(-prose_drift_px * 0.5, prose_drift_px * 0.5)
            cell_style = rng_align.choice(["loose_left", "indented", "opt_center"])
            cell_base_frac = {"loose_left": rng_align.uniform(0.03, 0.22), "indented": rng_align.uniform(0.18, 0.42), "opt_center": rng_align.uniform(0.28, cell_x_max)}[cell_style]

            for k_it, entry in enumerate(item_imgs):
                if entry[0] == "notes":
                    _, notes, max_nh, fpx = entry
                    curr_y += pre_gaps[k_it]
                    for n_i, (nim, nx_off, ntxt) in enumerate(notes):
                        nx_jit = int(round(rng_align.uniform(-16.0, 22.0) * lvl))
                        px = min(cx2 - pad_x - nim.size[0], max(cx1 + pad_x, cx1 + pad_x + nx_off + nx_jit))
                        ny_jit = int(round(rng_align.uniform(-4.0, 5.0) * lvl))
                        py = min(cy2 - pad_y - nim.size[1], max(cy1 + pad_y, curr_y + ny_jit))
                        b.text_img.alpha_composite(nim, (px, py))
                        tbox = [px, py, px + nim.size[0], py + nim.size[1]]
                        b.text_boxes.append((ntxt, tuple(tbox)))
                        b.text_box_meta.append({"label": ntxt, "box": tbox, "role": "annotation", "font_px": int(fpx)})
                        cell_checks.append({
                            "row": r_idx, "col": c_idx, "role": "annotation",
                            "cell_box": cell_box, "text_box": tbox, "font_px": int(fpx), "label": ntxt[:36],
                        })
                    curr_y += max_nh + 18
                else:
                    _, im, lbl_txt, fpx = entry
                    curr_y += pre_gaps[k_it]
                    h_slack = max(0, (cx2 - cx1) - 2 * pad_x - im.size[0])
                    if align_mode == "center":
                        frac = 0.5 + rng_align.uniform(-hdr_x_jit, hdr_x_jit) * lvl
                        px = cx1 + pad_x + int(round(h_slack * max(0.08, min(0.92, frac))))
                    elif align_mode == "wrap":
                        prose_drift = max(-prose_drift_px, min(prose_drift_px, prose_drift + rng_align.uniform(-14.0, 14.0) * lvl))
                        extra_short = (h_slack * rng_align.uniform(0.05, 0.34) * lvl) if (k_it == len(item_imgs) - 1 and h_slack > 180) else 0.0
                        px = cx1 + pad_x + int(round(prose_base_dx + prose_drift + extra_short))
                    else:
                        item_frac = max(0.02, min(cell_x_max, cell_base_frac + rng_align.uniform(-0.16, 0.22) * lvl + (0.08 if k_it > 0 else 0.0)))
                        px = cx1 + pad_x + int(round(h_slack * item_frac))

                    px = max(cx1 + pad_x, min(cx2 - pad_x - im.size[0], px))
                    py = min(cy2 - pad_y - im.size[1], max(cy1 + pad_y, curr_y))
                    if px + im.size[0] > cx2 - 8:
                        raise RuntimeError(f"[{fig_id}] Cell overflow r={r_idx} c={c_idx}: {px+im.size[0]} > {cx2-8}")
                    b.text_img.alpha_composite(im, (px, py))
                    tbox = [px, py, px + im.size[0], py + im.size[1]]
                    b.text_boxes.append((lbl_txt, tuple(tbox)))
                    b.text_box_meta.append({"label": lbl_txt, "box": tbox, "role": "label", "font_px": int(fpx)})
                    cell_checks.append({
                        "row": r_idx,
                        "col": c_idx,
                        "role": "label",
                        "cell_box": cell_box,
                        "text_box": tbox,
                        "font_px": int(fpx),
                        "label": lbl_txt[:36],
                    })
                    curr_y += im.size[1]

    b.extra_meta.update({
        "is_table": True,
        "table_part_index": part_idx,
        "repeats_header": True,
        "split_on_row_boundary": True,
        "table_natural_align": True,
        "cell_checks": cell_checks,
    })

    b.save(output_dir / f"{fig_id}.png", max_geom_text_overlap_px=12)


def generate_06_maxwell_table(output_dir: Path):
    W = CANVAS_W
    x_outer_l, x_outer_r = 48, W - 48
    # Balanced columns scaled cleanly for +60% table typography (>=38.0pt) with horizontal jitter slack
    col_bounds = [
        (x_outer_l, 1080),
        (1080, 1800),
        (1800, x_outer_r),
    ]

    # +60% over old 194/202/150/160 -> 310 (38.73pt >= 38.0pt), 323 (40.35pt), 240 (29.98pt >= 28.8pt), 256 (31.98pt)
    tbl_font_px = int(RULES_LOCK["images"].get("table_font_px", 310))
    tbl_sub_px = int(RULES_LOCK["images"].get("table_sub_font_px", 240))
    tbl_hdr_px = int(RULES_LOCK["images"].get("table_hdr_font_px", 323))
    tbl_note_px = int(RULES_LOCK["images"].get("table_note_font_px", 256))

    f_cell = ImageFont.truetype(str(FONT_PATH), tbl_font_px)
    f_sub = ImageFont.truetype(str(FONT_PATH), tbl_sub_px)
    f_hdr = ImageFont.truetype(str(FONT_PATH), tbl_hdr_px)
    f_note = ImageFont.truetype(str(FONT_PATH), tbl_note_px)

    hdr_row = {
        "is_header": True,
        "cells": [
            {"align": "center", "items": ["Интеграль-", "ная ф-ма"], "font": f_hdr},
            {"align": "center", "items": ["Диф.", "ф-ма"], "font": f_hdr},
            {"align": "center", "items": ["Физич.", "смысл"], "font": f_hdr},
        ],
    }

    part1_rows = [
        hdr_row,
        {
            "is_header": False,
            "cells": [
                {"align": "left", "items": ["{sym:oint}_l {vec:E} dl =", ("expr", ["-", ("frac", "∂", "∂t"), "(∫_S {vec:B} dS)"])]},
                {"align": "left", "items": ["rot {vec:E} =", ("expr", ["-", ("frac", "∂{vec:B}", "∂t")])]},
                {"align": "wrap", "text": "rot*_{(OR)} мат. операция, кот. показывает что под rot описывает ВП. Если меняется МП, то появл. ВЭП."},
            ],
        },
        {
            "is_header": False,
            "cells": [
                {
                    "align": "left",
                    "items": [
                        "{sym:oint}_l {vec:H} dl =",
                        ("expr", ["∫_S({vec:j}+", ("frac", "∂{vec:D}", "∂t"), ")d{vec:S}"]),
                        {"note_row": [("МП", 105), ("ЭП", 515)]},
                        ("expr", ["H = ", ("frac", "B", "µµ_0"), ";"]),
                        "D = {sym:epsilon}{sym:epsilon}_0 E",
                    ],
                },
                {"align": "left", "items": ["rot {vec:H} =", ("expr", ["{vec:j} + ", ("frac", "∂{vec:D}", "∂t")])]},
                {"align": "wrap", "text": "ВМП порождается либо ЭТ, либо ПЭП (пер. ЭП)"},
            ],
        },
    ]

    part2_rows = [
        hdr_row,
        {
            "is_header": False,
            "cells": [
                {"align": "left", "items": ["{sym:oint} {vec:D} d{vec:S} =", "∫ {sym:rho} dV"]},
                {"align": "left", "items": ["div {vec:D} = {sym:rho}", "({sym:rho} - пл.", "эз)."]},
                {"align": "wrap", "text": "ЭП рождается ЭЗ."},
            ],
        },
        {
            "is_header": False,
            "cells": [
                {"align": "left", "items": ["{sym:oint} {vec:B} d{vec:S} = 0"]},
                {"align": "left", "items": ["div {vec:B} = 0."]},
                {"align": "wrap", "text": "У МП нет МЗ. МП всегда вихревое."},
            ],
        },
    ]

    # Clean stale single-part table files if present
    for stale_ext in (".png", ".json"):
        stale_p = output_dir / f"06_maxwell_table{stale_ext}"
        if stale_p.exists():
            stale_p.unlink()

    _render_maxwell_table_part(output_dir, 1, part1_rows, col_bounds, f_cell, f_sub, f_note)
    _render_maxwell_table_part(output_dir, 2, part2_rows, col_bounds, f_cell, f_sub, f_note)


def generate_all(attempt_n=11, output_dir=None):
    out = Path(output_dir) if output_dir else (OUTPUT_ROOT / f"Conspect_IMG--attempt_{attempt_n}")
    out.mkdir(parents=True, exist_ok=True)
    generate_01_magnet_vortex(out)
    generate_02_vortex_field_lines(out)
    generate_03_wire_magnetic_field(out)
    generate_04_capacitor_displacement(out)
    generate_05_displacement_vortex(out)
    generate_06_maxwell_table(out)
    return out


if __name__ == "__main__":
    n = int(os.environ.get("ATTEMPT_N", 11))
    generate_all(attempt_n=n)
