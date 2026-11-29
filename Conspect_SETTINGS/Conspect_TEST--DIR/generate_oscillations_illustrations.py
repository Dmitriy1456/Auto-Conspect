import math
import random
from pathlib import Path
import numpy as np

from conspect_engine import HUMANIZE, HUMANIZE_LEVEL, make_seed
from generate_illustrations import (
    CANVAS_W,
    INK_COLOR,
    INSERT_WIDTH_INCHES,
    SCALE,
    SETTINGS_DIR,
    STROKE_BOLD,
    STROKE_MAIN,
    STROKE_MIN,
    DiagramBuilder,
    draw_arrow_arc,
    draw_fluid_curve,
    draw_hand_circle,
    draw_living_dashed_line,
    draw_quick_hand_arrow,
    draw_quick_hand_line,
    font_label,
    font_main,
    font_sub,
    font_sub_lbl,
)


def draw_hatched_wall_vertical(builder, x, y1, y2, hatch_len=55, step=42, tag="wall"):
    lvl = builder.level
    hcfg = HUMANIZE["images"]["hatch"]
    h_on = lvl > 0 and builder.engine.is_enabled("hatch")
    rng = builder.child_rng("vwall", tag)
    d = builder.draw
    draw_quick_hand_line(d, x, y1, x, y2, width=STROKE_BOLD, rng=rng, level=lvl, kind="line")

    # Mask hatches strictly to wall-back side (x <= wall_x + 2)
    clip_mask = np.zeros((builder.H, builder.W), dtype=bool)
    x_bound = min(builder.W, max(0, int(round(x)) + 2))
    clip_mask[:, :x_bound] = True

    hy = y1 + (rng.uniform(14.0, 26.0) if h_on else 20.0)
    idx = 0
    while hy < y2 - 8:
        t_rng = builder.child_rng("vwall_tick", tag, idx)
        ang_j = t_rng.uniform(-hcfg["angle_jitter_deg"], hcfg["angle_jitter_deg"]) * lvl if h_on else 0.0
        len_j = t_rng.uniform(-hcfg["len_jitter_frac"], hcfg["len_jitter_frac"]) * lvl if h_on else 0.0
        step_j = t_rng.uniform(-hcfg["step_jitter_frac"], hcfg["step_jitter_frac"]) * lvl if h_on else 0.0
        ang = math.radians(142.0 + ang_j)
        hlen = hatch_len * (1.0 + len_j)
        sx = x + (t_rng.uniform(-1.5, 1.5) * lvl if h_on else 0.0)
        sy = hy + (t_rng.uniform(-1.5, 1.5) * lvl if h_on else 0.0)
        ex = sx + hlen * math.cos(ang)
        ey = sy + hlen * math.sin(ang)
        draw_quick_hand_line(
            d, sx, sy, ex, ey, width=STROKE_MIN,
            overshoot_start=0, overshoot_end=1, rng=t_rng, level=lvl,
            kind="hatch", clip_mask=clip_mask,
        )
        hy += step * (1.0 + step_j)
        idx += 1


def draw_hatched_ceiling(builder, x1, x2, y, hatch_len=52, step=44, tag="ceil"):
    lvl = builder.level
    hcfg = HUMANIZE["images"]["hatch"]
    h_on = lvl > 0 and builder.engine.is_enabled("hatch")
    rng = builder.child_rng("ceil", tag)
    d = builder.draw
    draw_quick_hand_line(d, x1, y, x2, y, width=STROKE_BOLD, rng=rng, level=lvl, kind="line")

    # Mask hatches strictly above ceiling line (y <= ceil_y + 2)
    clip_mask = np.zeros((builder.H, builder.W), dtype=bool)
    y_bound = min(builder.H, max(0, int(round(y)) + 2))
    clip_mask[:y_bound, :] = True

    hx = x1 + (rng.uniform(14.0, 26.0) if h_on else 20.0)
    idx = 0
    while hx < x2 - 8:
        t_rng = builder.child_rng("ceil_tick", tag, idx)
        ang_j = t_rng.uniform(-hcfg["angle_jitter_deg"], hcfg["angle_jitter_deg"]) * lvl if h_on else 0.0
        len_j = t_rng.uniform(-hcfg["len_jitter_frac"], hcfg["len_jitter_frac"]) * lvl if h_on else 0.0
        step_j = t_rng.uniform(-hcfg["step_jitter_frac"], hcfg["step_jitter_frac"]) * lvl if h_on else 0.0
        ang = math.radians(-52.0 + ang_j)
        hlen = hatch_len * (1.0 + len_j)
        sx = hx + (t_rng.uniform(-1.5, 1.5) * lvl if h_on else 0.0)
        sy = y + (t_rng.uniform(-1.2, 1.2) * lvl if h_on else 0.0)
        ex = sx + hlen * math.cos(ang)
        ey = sy + hlen * math.sin(ang)
        draw_quick_hand_line(
            d, sx, sy, ex, ey, width=STROKE_MIN,
            overshoot_start=0, overshoot_end=1, rng=t_rng, level=lvl,
            kind="hatch", clip_mask=clip_mask,
        )
        hx += step * (1.0 + step_j)
        idx += 1


def _draw_spring(builder, x1, x2, y, coils=7, amp=44, tag="sp"):
    """Draws an asymmetric hand-drawn helical spring with pitch drift, pitch/amp +-12% & varied peak roundness."""
    lvl = builder.level
    scfg = HUMANIZE["images"]["spring"]
    s_on = lvl > 0 and builder.engine.is_enabled("spring")
    rng = builder.child_rng("spring", tag)
    d = builder.draw

    lead = 45.0 + (rng.uniform(-6.0, 6.0) * lvl if s_on else 0.0)
    sx1 = x1 + lead
    sx2 = x2 - lead
    draw_quick_hand_line(d, x1, y, sx1, y, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0,
                         rng=builder.child_rng("sp_lead1", tag), level=lvl, kind="line")

    span = max(80.0, sx2 - sx1)
    half_coils = coils * 2

    # Gradual pitch drift + per-coil +-15% pitch jitter (applied per full coil so two halves don't cancel!)
    drift_slope = rng.choice((-1.0, 1.0)) * rng.uniform(0.12, scfg["drift_max"]) * lvl if s_on else 0.0
    p_jit = scfg["pitch_jitter_frac"] * lvl if s_on else 0.0
    a_jit = scfg["amp_jitter_frac"] * lvl if s_on else 0.0
    skew_lim = scfg["skew_max"] * lvl if s_on else 0.0

    weights = []
    for c_i in range(coils):
        t_pos = (c_i + 0.5) / float(coils) - 0.5
        drift_f = 1.0 + drift_slope * (2.0 * t_pos)
        coil_w = max(0.4, drift_f * (1.0 + rng.uniform(-p_jit, p_jit)))
        # Split full coil weight into two slightly asymmetric halves
        h_asym = rng.uniform(-0.08, 0.08) * lvl if s_on else 0.0
        weights.append(coil_w * (0.5 + h_asym))
        weights.append(coil_w * (0.5 - h_asym))
    w_sum = sum(weights)
    cum_t = [0.0]
    for w in weights:
        cum_t.append(cum_t[-1] + w / w_sum)

    # Record full-coil pitches (in pt) for QA audit
    coil_pitches_pt = [((cum_t[2 * c + 2] - cum_t[2 * c]) * span) / SCALE for c in range(coils)]
    builder.extra_meta.setdefault("springs", {})[tag] = {
        "coil_pitches_pt": [round(p, 4) for p in coil_pitches_pt],
    }

    # Build asymmetric coil control points (varying skew & sharpness/rounding per half-coil)
    pts = [(sx1, y)]
    for i in range(1, half_coils):
        base_x = sx1 + cum_t[i] * span
        local_half_w = 0.5 * (cum_t[min(half_coils, i + 1)] - cum_t[max(0, i - 1)]) * span
        skew = rng.uniform(-skew_lim, skew_lim) * local_half_w
        px = base_x + skew
        sgn = 1.0 if i % 2 == 1 else -1.0
        amp_i = amp * (1.0 + rng.uniform(-a_jit, a_jit))
        py = y + sgn * amp_i + (rng.uniform(-3.0, 3.0) * lvl if s_on else 0.0)

        # Asymmetric shoulders: vary roundness vs pointiness per peak
        if s_on:
            sh_w = local_half_w * rng.uniform(0.18, 0.36)
            sh_y_frac = rng.uniform(0.68, 0.86)
            pts.append((px - sh_w, y + sgn * amp_i * sh_y_frac))
            pts.append((px, py))
            pts.append((px + sh_w * rng.uniform(0.80, 1.20), y + sgn * amp_i * sh_y_frac))
        else:
            pts.append((px, py))
    pts.append((sx2, y))

    draw_fluid_curve(d, pts, width=STROKE_MAIN, rng=rng, level=lvl, kind="spring")
    draw_quick_hand_line(d, sx2, y, x2, y, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0,
                         rng=builder.child_rng("sp_lead2", tag), level=lvl, kind="line")


def draw_spring_with_mass(builder, wall_x, box_cx, y, box_w=220, box_h=130, coils=7, amp=40, label="m", tag="1"):
    """Draws a spring attached to wall_x and an individually perturbed 4-stroke mass box with label."""
    lvl = builder.level
    ivcfg = HUMANIZE["images"]["instance_variation"]
    iv_on = lvl > 0 and builder.engine.is_enabled("instance_variation")
    rng = builder.child_rng("mass_box", tag)
    d = builder.draw

    # Per-instance slight rotation (+-1 deg) and scale (+-3%)
    rot = math.radians(rng.uniform(-ivcfg["rot_deg"], ivcfg["rot_deg"]) * lvl) if iv_on else 0.0
    sc_x = 1.0 + (rng.uniform(-ivcfg["scale_frac"], ivcfg["scale_frac"]) * lvl if iv_on else 0.0)
    sc_y = 1.0 + (rng.uniform(-ivcfg["scale_frac"], ivcfg["scale_frac"]) * lvl if iv_on else 0.0)
    hw = (box_w * sc_x) / 2.0
    hh = (box_h * sc_y) / 2.0

    def xform(lx, ly):
        return (box_cx + lx * math.cos(rot) - ly * math.sin(rot),
                y + lx * math.sin(rot) + ly * math.cos(rot))

    # Connect spring cleanly to left edge center of box
    attach_x, attach_y = xform(-hw, 0.0)
    _draw_spring(builder, wall_x, attach_x, attach_y, coils=coils, amp=amp, tag=tag)

    # 4 separate box strokes with endpoint mismatch (0.5-1.5 pt) & corner_double_stroke_prob=0.35
    vj = 4.5 * lvl
    tl = xform(-hw + rng.uniform(-vj, vj), -hh + rng.uniform(-vj, vj))
    tr = xform(hw + rng.uniform(-vj, vj), -hh + rng.uniform(-vj, vj))
    br = xform(hw + rng.uniform(-vj, vj), hh + rng.uniform(-vj, vj))
    bl = xform(-hw + rng.uniform(-vj, vj), hh + rng.uniform(-vj, vj))

    edges = [(tl, tr), (tr, br), (br, bl), (bl, tl)]
    dbl_prob = HUMANIZE["images"]["corner_double_stroke_prob"]
    dbl_on = lvl > 0 and builder.engine.is_enabled("corner_double_stroke")
    for ei, (p1, p2) in enumerate(edges):
        e_rng = builder.child_rng("box_edge", tag, ei)
        # Small corner position offset (0.5-1.5 pt) so corners don't close identically
        cj = 0.8 * SCALE * lvl
        p1_j = (p1[0] + e_rng.uniform(-cj, cj), p1[1] + e_rng.uniform(-cj, cj))
        p2_j = (p2[0] + e_rng.uniform(-cj, cj), p2[1] + e_rng.uniform(-cj, cj))
        has_dbl = dbl_on and (e_rng.random() < dbl_prob)
        draw_quick_hand_line(
            d, p1_j[0], p1_j[1], p2_j[0], p2_j[1], width=STROKE_MAIN,
            rng=e_rng, double_stroke=has_dbl, level=lvl, kind="box_edge",
        )

    builder.place_text(box_cx, y, label, f_base=font_label, anchor="mm", seed_tag=f"mass_lbl_{tag}")
    return (box_cx - hw - 10, y - hh - 10, box_cx + hw + 10, y + hh + 10)


def draw_angle_arc_with_label(builder, cx, cy, radius, ang1_deg, ang2_deg, lx, ly, label_text, f_base=font_label, tag="ang"):
    rng = builder.child_rng("angle_arc", tag)
    draw_arrow_arc(builder.draw, cx, cy, radius, ang1_deg, ang2_deg, width=STROKE_MIN, rng=rng, level=builder.level)
    builder.place_text(lx, ly, label_text, f_base=f_base, anchor="mm", seed_tag=f"ang_lbl_{tag}")


def draw_force_vector(builder, x1, y1, x2, y2, label_text, lx, ly, width=STROKE_MAIN,
                      f_base=font_label, f_sub=font_sub_lbl, anchor="mm", tag="vec"):
    rng = builder.child_rng("vec", tag)
    draw_quick_hand_arrow(builder.draw, x1, y1, x2, y2, width=width, rng=rng, level=builder.level, kind="vector")
    if label_text:
        builder.place_text(lx, ly, label_text, f_base=f_base, f_sub=f_sub, anchor=anchor, seed_tag=f"vec_lbl_{tag}")


def draw_symmetry_axis_with_ticks(builder, eq_x, eq_y1, eq_y2, axis_x1, axis_x2, axis_y,
                                  skip_boxes=None, zero_lbl_y=None, axis_lbl="x", tag="sym"):
    d = builder.draw
    lvl = builder.level
    draw_living_dashed_line(d, eq_x, eq_y1, eq_x, eq_y2, width=STROKE_MIN, dash=34, gap=24,
                            skip_boxes=skip_boxes, rng=builder.child_rng("sym_dash", tag), level=lvl)
    draw_quick_hand_arrow(d, axis_x1, axis_y, axis_x2, axis_y, width=STROKE_MAIN,
                          rng=builder.child_rng("sym_axis", tag), level=lvl, kind="axis")
    # Crisp vertical tick mark at equilibrium 0
    draw_quick_hand_line(d, eq_x, axis_y - 16, eq_x, axis_y + 16, width=STROKE_MIN,
                         overshoot_start=0, overshoot_end=0, rng=builder.child_rng("sym_tick0", tag), level=lvl)
    if zero_lbl_y is not None:
        builder.place_text(eq_x, zero_lbl_y, "0", f_base=font_label, anchor="mm", seed_tag=f"{tag}_zero")
    builder.place_text(axis_x2 + 65, axis_y, axis_lbl, f_base=font_main, anchor="mm", seed_tag=f"{tag}_ax")


def draw_sinusoid_plot(builder, ox, oy, width, amp, periods=1.5, x_label="t", y_label="x",
                       amp_label="A", tag="sin"):
    """Reusable hand-drawn harmonic oscillation sinusoid plot style in pure monochrome via StrokeEngine."""
    d = builder.draw
    lvl = builder.level
    rng = builder.child_rng("sin_plot", tag)
    # Axes
    draw_quick_hand_arrow(d, ox, oy + amp + 140, ox, oy - amp - 140, width=STROKE_MAIN,
                          rng=builder.child_rng("sin_y", tag), level=lvl, kind="axis")
    draw_quick_hand_arrow(d, ox - 60, oy, ox + width + 90, oy, width=STROKE_MAIN,
                          rng=builder.child_rng("sin_x", tag), level=lvl, kind="axis")
    # Ticks at +A and -A on y-axis
    draw_quick_hand_line(d, ox - 14, oy - amp, ox + 14, oy - amp, width=STROKE_MIN,
                         overshoot_start=0, overshoot_end=0, rng=builder.child_rng("sin_tick_p", tag), level=lvl)
    draw_quick_hand_line(d, ox - 14, oy + amp, ox + 14, oy + amp, width=STROKE_MIN,
                         overshoot_start=0, overshoot_end=0, rng=builder.child_rng("sin_tick_m", tag), level=lvl)
    # Dashed +-A bounds
    draw_living_dashed_line(d, ox, oy - amp, ox + width, oy - amp, width=STROKE_MIN,
                            skip_boxes=None, rng=builder.child_rng("sin_top", tag), level=lvl)
    draw_living_dashed_line(d, ox, oy + amp, ox + width, oy + amp, width=STROKE_MIN,
                            skip_boxes=None, rng=builder.child_rng("sin_bot", tag), level=lvl)
    # Sinusoid Catmull-Rom curve
    pts = []
    n_pts = 32
    for i in range(n_pts + 1):
        t = i / float(n_pts)
        px = ox + t * width
        py = oy - amp * math.cos(2.0 * math.pi * periods * t)
        pts.append((px, py))
    draw_fluid_curve(d, pts, width=STROKE_MAIN, rng=rng, level=lvl, kind="curve")
    # Labels
    builder.place_text(ox - 55, oy - amp - 125, y_label, f_base=font_main, anchor="rm", seed_tag=f"{tag}_yl")
    builder.place_text(ox + width + 135, oy, x_label, f_base=font_main, anchor="lm", seed_tag=f"{tag}_xl")
    builder.place_text(ox - 50, oy - amp, amp_label, f_base=font_label, anchor="rm", seed_tag=f"{tag}_Ap")
    builder.place_text(ox - 50, oy + amp, f"-{amp_label}", f_base=font_label, anchor="rm", seed_tag=f"{tag}_Am")


def generate_01_oscillation_types(output_dir, level=None):
    c = DiagramBuilder(CANVAS_W, 800, "01_oscillation_types", level=level)
    d = c.draw
    lvl = c.level

    # Pass 1: Branching arrows with crisp two-stroke arrowheads (not wedges)
    draw_quick_hand_arrow(d, 1210, 140, 515, 300, width=STROKE_MAIN, arrow_len=40, rng=c.child_rng("arr1"), level=lvl, kind="vector")
    draw_quick_hand_arrow(d, 1400, 145, 1345, 295, width=STROKE_MAIN, arrow_len=38, rng=c.child_rng("arr2"), level=lvl, kind="vector")
    draw_quick_hand_arrow(d, 1590, 140, 2170, 300, width=STROKE_MAIN, arrow_len=40, rng=c.child_rng("arr3"), level=lvl, kind="vector")

    # Sub-branches under "свободные"
    draw_quick_hand_arrow(d, 415, 445, 455, 585, width=STROKE_MAIN, arrow_len=38, rng=c.child_rng("arr4"), level=lvl, kind="vector")
    draw_quick_hand_arrow(d, 565, 445, 1175, 590, width=STROKE_MAIN, arrow_len=40, rng=c.child_rng("arr5"), level=lvl, kind="vector")

    # Pass 2: Labels (29-30 pt for crisp scale parity on page 1)
    c.place_text(1400, 78, "колебания", f_base=font_main, anchor="mm", seed_tag="root")
    c.place_text(420, 375, "свободные", f_base=font_main, anchor="mm", seed_tag="free")
    c.place_text(1330, 375, "вынужденные", f_base=font_main, anchor="mm", seed_tag="forced")
    c.place_text(2280, 375, "автоколебания", f_base=font_main, anchor="mm", seed_tag="auto")

    c.place_text(520, 675, "незатухающие", f_base=font_main, anchor="mm", seed_tag="undamp")
    c.place_text(1460, 675, "затухающие", f_base=font_main, anchor="mm", seed_tag="damp")

    c.save(output_dir / "01_oscillation_types.png")


def generate_02_spring_pendulum(output_dir, level=None):
    c = DiagramBuilder(CANVAS_W, 1150, "02_spring_pendulum", level=level)
    d = c.draw
    lvl = c.level

    wall_x = 340
    eq_x = 1480
    y1, y2, y3 = 215, 505, 830
    box_w, box_h = 220, 130
    cx2, cx3 = 1880, 1080

    # Pass 1: Wall, 3 springs + unique mass boxes, force arrows, symmetry axis (skipping boxes!)
    draw_hatched_wall_vertical(c, wall_x, 75, 965, tag="spring_wall")

    skip_b1 = draw_spring_with_mass(c, wall_x, eq_x, y1, box_w, box_h, coils=7, amp=40, label="m", tag="eq")
    skip_b2 = draw_spring_with_mass(c, wall_x, cx2, y2, box_w, box_h, coils=7, amp=34, label="m", tag="right")
    skip_b3 = draw_spring_with_mass(c, wall_x, cx3, y3, box_w, box_h, coils=7, amp=48, label="m", tag="left")

    # Motion & restoring force arrows
    draw_quick_hand_arrow(d, 1640, 380, 1900, 380, width=STROKE_MAIN, rng=c.child_rng("dir_r"), level=lvl, kind="vector")
    draw_force_vector(c, cx2 - box_w // 2 - 15, 620, 1495, 620,
                      "F_упр", 1690, 730, width=STROKE_MAIN, tag="f_upr")
    draw_quick_hand_arrow(d, 1240, 710, 980, 710, width=STROKE_MAIN, rng=c.child_rng("dir_l"), level=lvl, kind="vector")

    # Dashed symmetry axis skips mass boxes & F_упр cleanly
    draw_symmetry_axis_with_ticks(
        c, eq_x, 105, 995, wall_x - 30, 2450, 1030,
        skip_boxes=[skip_b1, skip_b2, skip_b3, (1470, 595, 1820, 815)],
        zero_lbl_y=1092, axis_lbl="x", tag="sp_ax",
    )

    # Pass 2: Remaining label k
    c.place_text(860, 105, "k", f_base=font_main, anchor="mm", seed_tag="stiff_k")

    c.save(output_dir / "02_spring_pendulum.png")


def build_math_pendulum(level=None, disabled_params=None):
    c = DiagramBuilder(CANVAS_W, 1040, "03_math_pendulum", level=level, disabled_params=disabled_params)
    d = c.draw
    lvl = c.level

    ox, oy = 1260, 88
    ang = math.radians(34.0)
    length = 590.0
    bx = ox + length * math.sin(ang)
    by = oy + length * math.cos(ang)

    # Pass 1: Ceiling, equilibrium dashed line, string, angle arc, vectors & parallelogram
    draw_hatched_ceiling(c, ox - 320, ox + 360, oy, tag="math_ceil")
    draw_living_dashed_line(d, ox, oy, ox, 945, width=STROKE_MIN, dash=34, gap=24,
                            rng=c.child_rng("eq_dash"), level=lvl)
    draw_quick_hand_line(d, ox, oy, bx, by, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0,
                         rng=c.child_rng("string"), level=lvl, kind="ray")

    draw_angle_arc_with_label(c, ox, oy, 210, 56, 90, 1340, 345, "α", f_base=font_label, tag="math_alpha")

    # Gravity F_т = mg
    mg_len = 340.0
    gx, gy = bx, by + mg_len
    draw_force_vector(c, bx, by, gx, gy, "mg", bx + 90, by + mg_len * 0.62,
                      width=STROKE_MAIN, f_base=font_label, anchor="lm", tag="mg")

    # Tension F_н = mg * cos(α) along string upward
    fn_len = mg_len * math.cos(ang)
    nx_tip = bx - fn_len * math.sin(ang)
    ny_tip = by - fn_len * math.cos(ang)
    draw_force_vector(c, bx, by, nx_tip, ny_tip, "F_н", 1685, 395,
                      width=STROKE_MAIN, f_base=font_label, f_sub=font_sub_lbl, anchor="mm", tag="f_n")

    # Resultant F_р = F_т + F_н (tangential down-left)
    rx_tip = bx + (nx_tip - bx)
    ry_tip = by + mg_len + (ny_tip - by)
    draw_force_vector(c, bx, by, rx_tip, ry_tip, "F_р", 1345, 615,
                      width=STROKE_MAIN, f_base=font_label, f_sub=font_sub_lbl, anchor="mm", tag="f_r")

    # Parallelogram dashed projections
    draw_living_dashed_line(d, gx, gy, rx_tip, ry_tip, width=STROKE_MIN, dash=28, gap=22,
                            rng=c.child_rng("para1"), level=lvl)
    draw_living_dashed_line(d, nx_tip, ny_tip, rx_tip, ry_tip, width=STROKE_MIN, dash=28, gap=22,
                            rng=c.child_rng("para2"), level=lvl)

    # Tangential acceleration a_τ parallel to F_р slightly offset downward
    ax1, ay1 = bx - 15, by + 90
    ax2, ay2 = rx_tip - 15, ry_tip + 90
    draw_force_vector(c, ax1, ay1, ax2, ay2, "a_τ", ax2 - 90, ay2 + 45,
                      width=STROKE_MIN, f_base=font_label, f_sub=font_sub_lbl, anchor="mm", tag="a_tau")

    # Pendulum bob
    draw_hand_circle(d, bx, by, 28, fill=INK_COLOR, rng=c.child_rng("bob"), level=lvl)

    # Pass 2: String length label l
    c.place_text(1515, 255, "l", f_base=font_main, anchor="mm", seed_tag="len_l")
    return c


def generate_03_math_pendulum(output_dir, level=None):
    c = build_math_pendulum(level=level)
    c.save(output_dir / "03_math_pendulum.png")


def generate_04_physical_pendulum(output_dir, level=None):
    c = DiagramBuilder(CANVAS_W, 990, "04_physical_pendulum", level=level)
    d = c.draw
    lvl = c.level

    ox, oy = 1240, 88
    ang = math.radians(37.0)
    ux, uy = math.sin(ang), math.cos(ang)
    px, py = -uy, ux  # perpendicular unit vector

    # Pass 1: Ceiling, vertical equilibrium dashed line, rigid body contour
    draw_hatched_ceiling(c, ox - 320, ox + 380, oy, tag="phys_ceil")
    draw_living_dashed_line(d, ox, oy, ox, 920, width=STROKE_MIN, dash=34, gap=24,
                            rng=c.child_rng("phys_dash"), level=lvl)

    def pt_body(s, w):
        return (ox + s * ux + w * px, oy + s * uy + w * py)

    body_pts = [
        pt_body(-20, 0),
        pt_body(45, -26),
        pt_body(240, -48),
        pt_body(460, -74),
        pt_body(640, -60),
        pt_body(710, 0),
        pt_body(640, 60),
        pt_body(460, 74),
        pt_body(240, 48),
        pt_body(45, 26),
        pt_body(-20, 0),
    ]
    draw_fluid_curve(d, body_pts, width=STROKE_MAIN, rng=c.child_rng("phys_body"), level=lvl, kind="curve")

    # Center of mass C at s = 435
    cx = ox + 435 * ux
    cy = oy + 435 * uy
    draw_quick_hand_line(d, ox, oy, cx, cy, width=STROKE_MIN, overshoot_start=0, overshoot_end=0,
                         rng=c.child_rng("phys_axis"), level=lvl, kind="ray")
    draw_hand_circle(d, ox, oy, 16, fill=INK_COLOR, rng=c.child_rng("pivot"), level=lvl)
    draw_hand_circle(d, cx, cy, 18, fill=INK_COLOR, rng=c.child_rng("com"), level=lvl)

    # Angle arc φ between vertical (90°) and centerline (53°)
    draw_angle_arc_with_label(c, ox, oy, 250, 53, 90, ox + 98, oy + 390, "φ", f_base=font_label, tag="phys_phi")

    # Gravity vector mg from C extending cleanly below body
    draw_force_vector(c, cx, cy, cx, cy + 410, "mg", cx + 65, cy + 345,
                      width=STROKE_MAIN, f_base=font_label, anchor="lm", tag="phys_mg")

    # Pass 2: Length label l
    c.place_text(1585, 250, "l", f_base=font_main, anchor="mm", seed_tag="phys_l")

    c.save(output_dir / "04_physical_pendulum.png")


def generate_oscillations_illustrations(attempt_n=4):
    output_dir = SETTINGS_DIR / "Conspect_IMG" / f"Conspect_IMG--attempt_{attempt_n}"
    output_dir.mkdir(parents=True, exist_ok=True)
    print(f"Generating living monochrome oscillations illustrations into {output_dir} (HUMANIZE_LEVEL={HUMANIZE_LEVEL})...")
    generate_01_oscillation_types(output_dir)
    generate_02_spring_pendulum(output_dir)
    generate_03_math_pendulum(output_dir)
    generate_04_physical_pendulum(output_dir)
    print("All 4 oscillations illustrations generated successfully.")


if __name__ == "__main__":
    generate_oscillations_illustrations(attempt_n=4)
