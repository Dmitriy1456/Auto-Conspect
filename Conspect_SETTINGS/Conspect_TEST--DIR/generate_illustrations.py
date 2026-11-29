import os
import json
import math
import random
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from conspect_engine import (
    HUMANIZE,
    HUMANIZE_LEVEL,
    SYMBOL_BANK,
    DocxConspectBuilder,
    enforce_monochrome_black,
    make_seed,
)
from stroke_engine import (
    AUX_KINDS,
    CANVAS_MARGIN_PX,
    RULES_LOCK,
    SCALE,
    STROKE_AUX,
    STROKE_AUX_MIN,
    STROKE_AUX_MIN_PT,
    STROKE_AUX_PT,
    STROKE_BOLD,
    STROKE_BOLD_PT,
    STROKE_MAIN,
    STROKE_MAIN_PT,
    STROKE_MIN,
    STROKE_MIN_PT,
    StrokeEngine,
)

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent.parent
SETTINGS_DIR = WORKSPACE_ROOT / "Conspect_SETTINGS"
FONT_PATH = SETTINGS_DIR / "Conspect_FONT" / "BOCHKAS.ttf"

# Exact proportional scale to document geometry from rules_lock.json
_ICFG = RULES_LOCK["images"]
CANVAS_W = int(_ICFG["canvas_w"])
INSERT_WIDTH_INCHES = float(_ICFG["insert_width_inches"])

# Typography inside illustrations (labels >= 24 pt, indices >= 18 pt even after 85% insert scaling)
font_title = ImageFont.truetype(str(FONT_PATH), int(_ICFG["font_title_px"]))
font_main = ImageFont.truetype(str(FONT_PATH), int(_ICFG["font_main_px"]))
font_label = ImageFont.truetype(str(FONT_PATH), int(_ICFG["font_label_px"]))
font_sub = ImageFont.truetype(str(FONT_PATH), int(_ICFG["font_sub_px"]))
font_sub_lbl = ImageFont.truetype(str(FONT_PATH), int(_ICFG["font_sub_lbl_px"]))

INK_COLOR = tuple(RULES_LOCK["typography"]["ink_rgba"])
SUB_CHARS = set('αβγδεζηθικλμνξοπρστυφχψωΔΩ')


class _CanvasHandle:
    """Lightweight handle binding an RGBA canvas and a StrokeEngine."""
    def __init__(self, img, engine, builder=None):
        self.img = img
        self.engine = engine
        self.builder = builder


def _resolve_target(draw_or_handle):
    if isinstance(draw_or_handle, _CanvasHandle):
        return draw_or_handle.img, draw_or_handle.engine, draw_or_handle.builder
    if isinstance(draw_or_handle, DiagramBuilder):
        return draw_or_handle.img, draw_or_handle.engine, draw_or_handle
    if isinstance(draw_or_handle, Image.Image):
        return draw_or_handle, StrokeEngine(canvas=draw_or_handle, scale=SCALE, config=HUMANIZE["images"]), None
    raise TypeError(f"Expected _CanvasHandle / DiagramBuilder / Image, got {type(draw_or_handle)}")


def _min_floor_px(builder, is_aux):
    if builder is not None:
        return builder.px_for_page_pt(STROKE_AUX_MIN_PT if is_aux else STROKE_MIN_PT)
    return float(STROKE_AUX_MIN if is_aux else STROKE_MIN)


def _clone_engine_for_level(engine, level):
    if level is None or abs(float(level) - engine.level) < 1e-6:
        return engine
    return StrokeEngine(
        canvas=engine.canvas,
        scale=engine.scale,
        level=level,
        config=engine.config,
        disabled_params=engine.disabled_params,
        margin_px=engine.margin_px,
        figure_id=engine.figure_id,
    )


def draw_quick_hand_line(draw, x1, y1, x2, y2, width=STROKE_MAIN, overshoot_start=None, overshoot_end=None,
                         rng=None, camber_pt=None, double_stroke=False, level=None,
                         kind="line", clip_mask=None, element_id=None, stroke_class=None):
    img, eng, bld = _resolve_target(draw)
    eff_eng = _clone_engine_for_level(eng, level)
    if rng is None:
        rng = random.Random(make_seed("line", round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)))
    is_aux = (stroke_class == "aux") or (kind in AUX_KINDS)
    floor_px = _min_floor_px(bld, is_aux)
    width = max(float(width), floor_px)
    dx = x2 - x1
    dy = y2 - y1
    dist = math.hypot(dx, dy)
    if dist < 0.5:
        return

    ov_s = (overshoot_start is None) or (float(overshoot_start) > 0)
    ov_e = (overshoot_end is None) or (float(overshoot_end) > 0)

    p1_pt = (x1 / SCALE, y1 / SCALE)
    p2_pt = (x2 / SCALE, y2 / SCALE)
    eff_eng.stroke(
        [p1_pt, p2_pt],
        base_px=width,
        kind=kind,
        seed=rng,
        target=img,
        allow_overshoot_start=ov_s,
        allow_overshoot_end=ov_e,
        clip_mask=clip_mask,
        element_id=element_id,
        min_px=floor_px,
        stroke_class=stroke_class,
    )
    if eff_eng is not eng:
        eng.records.extend(eff_eng.records)

    if double_stroke and eff_eng.level > 0:
        ux = dx / dist
        uy = dy / dist
        nx, ny = -uy, ux
        # Corner double pen touch near start or end
        from_start = rng.random() < 0.5
        t0 = rng.uniform(0.0, 0.14) if from_start else rng.uniform(0.55, 0.72)
        t1 = min(1.0, t0 + rng.uniform(0.20, 0.38))
        d_off = rng.uniform(1.0, 2.5) * eff_eng.level * rng.choice((-1.0, 1.0)) * SCALE * 0.18
        pa = ((x1 + ux * dist * t0 + nx * d_off) / SCALE, (y1 + uy * dist * t0 + ny * d_off) / SCALE)
        pb = ((x1 + ux * dist * t1 + nx * d_off * 0.4) / SCALE, (y1 + uy * dist * t1 + ny * d_off * 0.4) / SCALE)
        eff_eng.stroke(
            [pa, pb],
            base_px=max(floor_px, width - 0.8),
            kind=kind,
            seed=rng,
            target=img,
            allow_overshoot_start=False,
            allow_overshoot_end=False,
            clip_mask=clip_mask,
            min_px=floor_px,
            stroke_class=stroke_class,
        )


def draw_quick_hand_arrow(draw, x1, y1, x2, y2, width=STROKE_MAIN, arrow_len=None, overshoot_start=4,
                          rng=None, camber_pt=None, level=None, kind="vector", stroke_class=None):
    img, eng, bld = _resolve_target(draw)
    eff_eng = _clone_engine_for_level(eng, level)
    lvl = eff_eng.level
    if rng is None:
        rng = random.Random(make_seed("arrow", round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)))
    is_aux = (stroke_class == "aux") or (kind in AUX_KINDS)
    floor_px = _min_floor_px(bld, is_aux)
    width = max(float(width), floor_px)

    dx = x2 - x1
    dy = y2 - y1
    dist = math.hypot(dx, dy)
    if dist < 1.0:
        return
    ux = dx / dist
    uy = dy / dist
    nx, ny = -uy, ux

    # Shaft via StrokeEngine (kind="vector"/"ray"/"axis" guarantees <= 1 deg & <= 1 pt endpoint)
    eff_eng.stroke(
        [(x1 / SCALE, y1 / SCALE), (x2 / SCALE, y2 / SCALE)],
        base_px=width,
        kind=kind,
        seed=rng,
        target=img,
        allow_overshoot_start=bool(overshoot_start),
        allow_overshoot_end=False,
        min_px=floor_px,
        stroke_class=stroke_class,
    )
    if eff_eng is not eng:
        eng.records.extend(eff_eng.records)

    # Two distinct handwritten arrowhead strokes (32..44 px +-10%, +-6 deg asymmetry)
    acfg = HUMANIZE["images"]["arrow"]
    al_lo, al_hi = acfg["len_px"]
    if arrow_len is None:
        base_alen = rng.uniform(al_lo, al_hi)
    else:
        base_alen = max(14.0, min(float(al_hi), float(arrow_len)))

    if lvl > 0 and eff_eng.is_enabled("arrow"):
        jit_f = acfg["len_jitter_frac"] * lvl
        asym_deg = acfg["asym_deg"] * lvl
        alen_l = base_alen * (1.0 + rng.uniform(-jit_f, jit_f))
        alen_r = base_alen * (1.0 + rng.uniform(-jit_f, jit_f))
        ang_l = math.radians(26.0 + rng.uniform(-asym_deg, asym_deg))
        ang_r = math.radians(26.0 + rng.uniform(-asym_deg, asym_deg))
        tip_jit = 1.2 * lvl
        tip_l = (x2 + rng.uniform(-tip_jit, tip_jit), y2 + rng.uniform(-tip_jit, tip_jit))
        tip_r = (x2 + rng.uniform(-tip_jit, tip_jit), y2 + rng.uniform(-tip_jit, tip_jit))
    else:
        alen_l = alen_r = base_alen
        ang_l = ang_r = math.radians(26.0)
        tip_l = tip_r = (x2, y2)

    p1 = (x2 - alen_l * math.cos(ang_l) * ux + alen_l * math.sin(ang_l) * nx,
          y2 - alen_l * math.cos(ang_l) * uy + alen_l * math.sin(ang_l) * ny)
    p2 = (x2 - alen_r * math.cos(ang_r) * ux - alen_r * math.sin(ang_r) * nx,
          y2 - alen_r * math.cos(ang_r) * uy - alen_r * math.sin(ang_r) * ny)

    barb_w = max(floor_px, width * 0.92)
    eff_eng.stroke(
        [(p1[0] / SCALE, p1[1] / SCALE), (tip_l[0] / SCALE, tip_l[1] / SCALE)],
        base_px=barb_w, kind="arrow_barb", seed=rng, target=img,
        allow_overshoot_start=False, allow_overshoot_end=False, min_px=floor_px,
        stroke_class=stroke_class or "main",
    )
    eff_eng.stroke(
        [(p2[0] / SCALE, p2[1] / SCALE), (tip_r[0] / SCALE, tip_r[1] / SCALE)],
        base_px=barb_w, kind="arrow_barb", seed=rng, target=img,
        allow_overshoot_start=False, allow_overshoot_end=False, min_px=floor_px,
        stroke_class=stroke_class or "main",
    )


def draw_living_dashed_line(draw, x1, y1, x2, y2, width=STROKE_AUX, dash=38, gap=26, skip_boxes=None,
                            rng=None, level=None):
    img, eng, bld = _resolve_target(draw)
    eff_eng = _clone_engine_for_level(eng, level)
    lvl = eff_eng.level
    if rng is None:
        rng = random.Random(make_seed("dash", round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)))
    floor_px = _min_floor_px(bld, True)
    width = max(float(width), floor_px)
    dx = x2 - x1
    dy = y2 - y1
    dist = math.hypot(dx, dy)
    if dist < 1.0:
        return
    ux = dx / dist
    uy = dy / dist
    nx, ny = -uy, ux

    dcfg = HUMANIZE["images"]["dash"]
    dash_on = lvl > 0 and eff_eng.is_enabled("dash")
    d_jit = dcfg["dash_jitter_frac"] * lvl if dash_on else 0.0
    g_jit = dcfg["gap_jitter_frac"] * lvl if dash_on else 0.0
    curr = 0.0
    dash_idx = 0
    while curr < dist:
        actual_dash = dash * (1.0 + rng.uniform(-d_jit, d_jit))
        actual_gap = gap * (1.0 + rng.uniform(-g_jit, g_jit))
        if curr + actual_dash > dist:
            actual_dash = dist - curr
        if actual_dash < 10.0:
            break
        mid_s = curr + actual_dash / 2.0
        tilt = math.radians(rng.uniform(-2.4, 2.4) * lvl) if dash_on else 0.0
        n_off = rng.uniform(-2.0, 2.0) * lvl if dash_on else 0.0
        cx = x1 + ux * mid_s + nx * n_off
        cy = y1 + uy * mid_s + ny * n_off

        if skip_boxes:
            in_skip = False
            for bx1, by1, bx2, by2 in skip_boxes:
                if bx1 <= cx <= bx2 and by1 <= cy <= by2:
                    in_skip = True
                    break
            if in_skip:
                curr += actual_dash + actual_gap
                continue

        dux = ux * math.cos(tilt) - uy * math.sin(tilt)
        duy = ux * math.sin(tilt) + uy * math.cos(tilt)
        p_start = ((cx - dux * (actual_dash / 2.0)) / SCALE, (cy - duy * (actual_dash / 2.0)) / SCALE)
        p_end = ((cx + dux * (actual_dash / 2.0)) / SCALE, (cy + duy * (actual_dash / 2.0)) / SCALE)
        d_rng = random.Random(rng.getrandbits(32))
        eff_eng.stroke(
            [p_start, p_end],
            base_px=width,
            kind="dash",
            seed=d_rng,
            target=img,
            allow_overshoot_start=False,
            allow_overshoot_end=False,
            occurrence_idx=dash_idx,
            min_px=floor_px,
        )
        curr += actual_dash + actual_gap
        dash_idx += 1


def catmull_rom_spline(control_points, num_points_per_seg=24):
    if len(control_points) < 2:
        return control_points
    pts = [control_points[0]] + list(control_points) + [control_points[-1]]
    curve = []
    for i in range(1, len(pts) - 2):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[i + 1], pts[i + 2]
        for step in range(num_points_per_seg):
            t = step / float(num_points_per_seg)
            t2 = t * t
            t3 = t2 * t
            x = 0.5 * ((2 * p1[0]) +
                       (-p0[0] + p2[0]) * t +
                       (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
                       (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) +
                       (-p0[1] + p2[1]) * t +
                       (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
                       (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            curve.append((x, y))
    curve.append(control_points[-1])
    return curve


def draw_fluid_curve(draw, control_points, width=STROKE_MAIN, rng=None, level=None, kind="curve", stroke_class=None):
    img, eng, bld = _resolve_target(draw)
    eff_eng = _clone_engine_for_level(eng, level)
    is_aux = (stroke_class == "aux") or (kind in AUX_KINDS)
    floor_px = _min_floor_px(bld, is_aux)
    width = max(float(width), floor_px)
    if rng is None:
        rng = random.Random(make_seed("curve", len(control_points), round(control_points[0][0], 1)))
    spline = catmull_rom_spline(control_points)
    pts_pt = [(x / SCALE, y / SCALE) for x, y in spline]
    eff_eng.stroke(
        pts_pt,
        base_px=width,
        kind=kind,
        seed=rng,
        target=img,
        allow_overshoot_start=False,
        allow_overshoot_end=False,
        min_px=floor_px,
        stroke_class=stroke_class,
    )
    if eff_eng is not eng:
        eng.records.extend(eff_eng.records)


def draw_hand_circle(draw, cx, cy, radius, width=STROKE_MAIN, fill=None, rng=None, level=None, kind="circle", stroke_class=None):
    img, eng, bld = _resolve_target(draw)
    eff_eng = _clone_engine_for_level(eng, level)
    lvl = eff_eng.level
    if rng is None:
        rng = random.Random(make_seed("circle", round(cx, 1), round(cy, 1), round(radius, 1)))
    is_aux = (stroke_class == "aux") or (kind in AUX_KINDS)
    floor_px = _min_floor_px(bld, is_aux)
    width = max(float(width), floor_px)
    if fill is not None:
        eff_eng.fill_dot(cx / SCALE, cy / SCALE, radius / SCALE, seed=rng, target=img)
        return

    ccfg = HUMANIZE["images"]["circle"]
    c_on = lvl > 0 and eff_eng.is_enabled("circle")
    mod_amp = ccfg["radius_mod_frac"] * lvl if c_on else 0.0

    # Imperfect hand-drawn closure: slight gap or slight overlap with spiral offset
    ang0 = rng.uniform(0.0, 2.0 * math.pi) if c_on else 0.0
    if c_on:
        if rng.random() < 0.55:
            ov_lo, ov_hi = ccfg["overlap_deg"]
            span_rad = 2.0 * math.pi + math.radians(rng.uniform(ov_lo, ov_hi) * lvl)
        else:
            gp_lo, gp_hi = ccfg["gap_deg"]
            span_rad = 2.0 * math.pi - math.radians(rng.uniform(gp_lo, gp_hi) * lvl)
        spiral_pt = rng.uniform(-0.7, 0.7) * lvl
    else:
        span_rad = 2.0 * math.pi
        spiral_pt = 0.0

    n = max(48, int(2 * math.pi * radius // 18))
    ph1 = rng.uniform(0.0, 2 * math.pi)
    ph2 = rng.uniform(0.0, 2 * math.pi)
    pts_pt = []
    for i in range(n + 1):
        t = i / float(n)
        ang = ang0 + span_rad * t
        r_mod = 1.0 + mod_amp * (0.65 * math.sin(2.0 * ang + ph1) + 0.35 * math.cos(3.0 * ang + ph2))
        r_pt = (radius / SCALE) * r_mod + spiral_pt * (t - 0.5)
        pts_pt.append((cx / SCALE + r_pt * math.cos(ang), cy / SCALE + r_pt * math.sin(ang)))

    eff_eng.stroke(
        pts_pt,
        base_px=width,
        kind=kind,
        seed=rng,
        target=img,
        allow_overshoot_start=False,
        allow_overshoot_end=False,
        min_px=floor_px,
        stroke_class=stroke_class,
    )
    if eff_eng is not eng:
        eng.records.extend(eff_eng.records)


def draw_arrow_arc(draw, cx, cy, radius, ang1_deg, ang2_deg, width=STROKE_AUX, rng=None, level=None):
    img, eng, bld = _resolve_target(draw)
    eff_eng = _clone_engine_for_level(eng, level)
    lvl = eff_eng.level
    if rng is None:
        rng = random.Random(make_seed("arc", round(cx, 1), round(cy, 1), round(radius, 1)))
    floor_px = _min_floor_px(bld, True)
    width = max(float(width), floor_px)
    steps = max(16, int(abs(ang2_deg - ang1_deg) // 2))
    ph = rng.uniform(0.0, 2 * math.pi)
    ccfg = HUMANIZE["images"]["circle"]
    mod_amp = ccfg["radius_mod_frac"] * lvl if (lvl > 0 and eff_eng.is_enabled("circle")) else 0.0
    pts_pt = []
    for i in range(steps + 1):
        t = i / float(steps)
        a = math.radians(ang1_deg + (ang2_deg - ang1_deg) * t)
        r_pt = (radius / SCALE) * (1.0 + mod_amp * math.sin(math.pi * 2.0 * t + ph))
        pts_pt.append((cx / SCALE + r_pt * math.cos(a), cy / SCALE + r_pt * math.sin(a)))
    eff_eng.stroke(
        pts_pt,
        base_px=width,
        kind="arc",
        seed=rng,
        target=img,
        allow_overshoot_start=True,
        allow_overshoot_end=True,
        min_px=floor_px,
    )
    if eff_eng is not eng:
        eng.records.extend(eff_eng.records)


def _render_char_sprite_lbl(ch, font, scale_factor=1.0, rot_deg=0.0):
    pad = int(round(12 * SCALE))
    adv = max(4.0, font.getlength(ch))
    cw = int(math.ceil(adv + 2 * pad))
    ch_h = int(math.ceil(font.size * 1.8 + 2 * pad))
    base_y = int(round(font.size * 1.15 + pad))

    layer = Image.new("RGBA", (cw, ch_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.text((pad, base_y), ch, font=font, fill=INK_COLOR, anchor="ls")

    if abs(scale_factor - 1.0) > 1e-4:
        nw = max(4, int(round(cw * scale_factor)))
        nh = max(4, int(round(ch_h * scale_factor)))
        layer = layer.resize((nw, nh), Image.Resampling.BICUBIC)
        scaled_x = pad * scale_factor
        scaled_base_y = base_y * scale_factor
    else:
        scaled_x = float(pad)
        scaled_base_y = float(base_y)

    if abs(rot_deg) > 1e-3:
        layer = layer.rotate(rot_deg, resample=Image.Resampling.BICUBIC, expand=False,
                             center=(scaled_x + adv * scale_factor * 0.45, scaled_base_y - font.size * 0.3))
    return enforce_monochrome_black(layer), scaled_x, scaled_base_y


def _render_sym_sprite_lbl(sym_name, font_size_px, rng, lvl, lcfg):
    variants = [SYMBOL_BANK / f"sym_{sym_name}_{k}.png" for k in (1, 2, 3) if (SYMBOL_BANK / f"sym_{sym_name}_{k}.png").exists()]
    if not variants and (SYMBOL_BANK / f"sym_{sym_name}.png").exists():
        variants = [SYMBOL_BANK / f"sym_{sym_name}.png"]
    if not variants:
        return None
    im = Image.open(rng.choice(variants)).convert("RGBA")
    sf_base = font_size_px / (34.0 * 8.0)
    sf = sf_base * (1.0 + rng.uniform(-lcfg["char_scale_frac"], lcfg["char_scale_frac"]) * lvl)
    if abs(sf - 1.0) > 1e-3:
        im = im.resize((max(4, int(round(im.size[0] * sf))), max(4, int(round(im.size[1] * sf)))), Image.Resampling.LANCZOS)
    rot = rng.uniform(-lcfg["char_rot_deg"], lcfg["char_rot_deg"]) * lvl
    if abs(rot) > 1e-2:
        im = im.rotate(rot, resample=Image.Resampling.BICUBIC, expand=True)
    im = enforce_monochrome_black(im)
    bb = im.getbbox()
    return im.crop(bb) if bb else im


def _render_alpha_sprite_lbl(font_size_px, rng, lvl, lcfg):
    return _render_sym_sprite_lbl("alpha", font_size_px, rng, lvl, lcfg)


def _draw_lbl_epsilon(canvas, x, y_base, f_base, rng, lvl):
    scale_ratio = f_base.size / 272.0
    h = 10.6 * SCALE * scale_ratio
    w = 8.4 * SCALE * scale_ratio
    bot_y = y_base - 4.4 * SCALE * scale_ratio
    top_y = bot_y - h
    mid_y = bot_y - h * 0.51
    upper = [(x + w * 0.94, top_y + h * 0.16), (x + w * 0.50, top_y), (x + w * 0.14, (top_y + mid_y) * 0.5), (x + w * 0.46, mid_y), (x + w * 0.66, mid_y)]
    lower = [(x + w * 0.66, mid_y), (x + w * 0.42, mid_y), (x + w * 0.08, (mid_y + bot_y) * 0.52), (x + w * 0.48, bot_y), (x + w * 0.96, bot_y - h * 0.15)]
    eng = StrokeEngine(canvas=canvas, scale=SCALE, level=lvl, config=HUMANIZE["images"], margin_px=0, figure_id="lbl_eps")
    bw = max(float(STROKE_MIN) * scale_ratio, (STROKE_MAIN_PT * SCALE * scale_ratio - 0.5))
    eng.stroke_px(catmull_rom_spline(upper, 12), base_px=bw, kind="glyph", seed=rng, target=canvas, allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False, min_px=bw)
    eng.stroke_px(catmull_rom_spline(lower, 12), base_px=bw, kind="glyph", seed=rng, target=canvas, allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False, min_px=bw)
    return x + w + 1.2 * SCALE * scale_ratio


def _draw_lbl_vert_arrow(canvas, x, y_base, direction, f_base, rng, lvl):
    scale_ratio = f_base.size / 272.0
    h = 17.5 * SCALE * scale_ratio
    y_bot = y_base - 1.5 * SCALE * scale_ratio
    y_top = y_bot - h
    cx = x + 4.5 * SCALE * scale_ratio
    bw = max(float(STROKE_MIN) * scale_ratio, (STROKE_MAIN_PT * SCALE * scale_ratio - 0.5))
    eng = StrokeEngine(canvas=canvas, scale=SCALE, level=lvl, config=HUMANIZE["images"], margin_px=0, figure_id="lbl_varr")
    p_s, p_e = ((cx, y_bot), (cx, y_top)) if direction == "up" else ((cx, y_top), (cx, y_bot))
    eng.stroke_px([p_s, p_e], base_px=bw, kind="vector", seed=rng, target=canvas, allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False, min_px=bw)
    barb = 4.2 * SCALE * scale_ratio
    sgn = 1.0 if direction == "up" else -1.0
    eng.stroke_px([(p_e[0] - barb * 0.62, p_e[1] + sgn * barb), p_e], base_px=bw, kind="arrow_barb", seed=rng, target=canvas, allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False, min_px=bw)
    eng.stroke_px([(p_e[0] + barb * 0.62, p_e[1] + sgn * barb), p_e], base_px=bw, kind="arrow_barb", seed=rng, target=canvas, allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False, min_px=bw)
    return x + 10.0 * SCALE * scale_ratio


def _draw_lbl_vec_arrow(canvas, x0, x1, y_top, f_base, rng, lvl):
    scale_ratio = f_base.size / 272.0
    span = max(8.0 * SCALE * scale_ratio, (x1 - x0) * 0.94)
    cx = 0.5 * (x0 + x1)
    ax0 = cx - span * 0.52
    ax1 = cx + span * 0.54
    ay = y_top - 3.6 * SCALE * scale_ratio
    bw = max(float(STROKE_AUX_MIN) * scale_ratio, 8.2 * scale_ratio)
    eng = StrokeEngine(canvas=canvas, scale=SCALE, level=lvl, config=HUMANIZE["images"], margin_px=0, figure_id="lbl_vec")
    eng.stroke_px([(ax0, ay), (ax1, ay)], base_px=bw, kind="aux", seed=rng, target=canvas, allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False, min_px=bw)
    barb = 3.0 * SCALE * scale_ratio
    eng.stroke_px([(ax1 - barb, ay - barb * 0.62), (ax1, ay)], base_px=bw, kind="aux", seed=rng, target=canvas, allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False, min_px=bw)
    eng.stroke_px([(ax1 - barb, ay + barb * 0.62), (ax1, ay)], base_px=bw, kind="aux", seed=rng, target=canvas, allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False, min_px=bw)
    return ax1


def _draw_lbl_oint(canvas, x, y_base, f_base, rng, lvl):
    scale_ratio = f_base.size / 272.0
    sprite, sx, sy = _render_char_sprite_lbl('∫', f_base, 1.0, 0.0)
    canvas.alpha_composite(sprite, (int(round(x - sx)), int(round(y_base - sy))))
    adv = f_base.getlength('∫')
    cx = x + adv * 0.56
    cy = y_base - 9.5 * SCALE * scale_ratio
    rx = 3.3 * SCALE * scale_ratio
    ry = 3.1 * SCALE * scale_ratio
    pts = [(cx + rx * math.cos(2 * math.pi * k / 24.0), cy + ry * math.sin(2 * math.pi * k / 24.0)) for k in range(25)]
    bw = max(float(STROKE_AUX_MIN) * scale_ratio, 7.9 * scale_ratio)
    eng = StrokeEngine(canvas=canvas, scale=SCALE, level=lvl, config=HUMANIZE["images"], margin_px=0, figure_id="lbl_oint")
    eng.stroke_px(pts, base_px=bw, kind="aux", seed=rng, target=canvas, allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False, min_px=bw)
    return x + adv + 1.5 * SCALE * scale_ratio


def _render_math_text_img(text, f_base=font_main, f_sub=font_sub, rng=None, level=None, lbl_enabled=True):
    """Renders diagram label with per-glyph dx/dy/rot/scale noise, subscripts (_), superscripts (^), vectors, arrows, and sym_alpha."""
    text = text.replace("\u00A0", " ").replace("\u2212", "-").replace("\u03bc", "\u00b5")
    lvl = HUMANIZE_LEVEL if level is None else level
    if not lbl_enabled:
        lvl = 0.0
    if rng is None:
        rng = random.Random(make_seed("lbl", text))
    lcfg = HUMANIZE["images"]["labels"]

    pad_x = 120
    pad_y = 140
    est_w = max(800, int((len(text) + 4) * f_base.size * 1.05))
    est_h = int(f_base.size * 2.4 + 280)
    tmp = Image.new('RGBA', (est_w, est_h), (0, 0, 0, 0))

    curr_x = float(pad_x)
    y_base = float(pad_y + f_base.size)
    i = 0
    n = len(text)
    scale_ratio = f_base.size / 272.0  # relative to 34pt @ 8x
    prev_was_integral = False

    def _extract_script(idx_start):
        if idx_start < n and text[idx_start] == '{':
            depth = 1
            j = idx_start + 1
            while j < n and depth > 0:
                if text[j] == '{':
                    depth += 1
                elif text[j] == '}':
                    depth -= 1
                j += 1
            return text[idx_start + 1:j - 1], j
        s_chars = []
        j = idx_start
        if j < n and text[j] in '+-':
            s_chars.append(text[j])
            j += 1
        while j < n and (text[j].isalnum() or text[j] in SUB_CHARS):
            s_chars.append(text[j])
            j += 1
        return ''.join(s_chars), j

    while i < n:
        if text.startswith("{sym:epsilon}", i):
            curr_x = _draw_lbl_epsilon(tmp, curr_x, y_base, f_base, rng, lvl)
            i += len("{sym:epsilon}")
            continue
        if text.startswith("{sym:up}", i):
            curr_x = _draw_lbl_vert_arrow(tmp, curr_x, y_base, "up", f_base, rng, lvl)
            i += len("{sym:up}")
            continue
        if text.startswith("{sym:down}", i):
            curr_x = _draw_lbl_vert_arrow(tmp, curr_x, y_base, "down", f_base, rng, lvl)
            i += len("{sym:down}")
            continue
        if text.startswith("{sym:oint}", i):
            curr_x = _draw_lbl_oint(tmp, curr_x, y_base, f_base, rng, lvl)
            prev_was_integral = True
            i += len("{sym:oint}")
            continue
        if text.startswith("{sym:rho}", i):
            rim = _render_sym_sprite_lbl("rho", f_base.size, rng, lvl, lcfg)
            if rim is not None:
                dx_j = rng.uniform(-lcfg["char_dx_pt"], lcfg["char_dx_pt"]) * SCALE * lvl
                dy_j = rng.uniform(-lcfg["char_dy_pt"], lcfg["char_dy_pt"]) * SCALE * lvl
                py = int(round(y_base - 4.1 * SCALE * scale_ratio - 0.58 * rim.size[1] + dy_j))
                tmp.alpha_composite(rim, (int(round(curr_x + dx_j)), py))
                curr_x += rim.size[0] + 0.7 * SCALE * scale_ratio
            prev_was_integral = False
            i += len("{sym:rho}")
            continue
        if text.startswith("{vec:", i):
            end_v = text.find("}", i + 5)
            if end_v != -1:
                inner_v = text[i + 5:end_v]
                v_img, v_base_rel = _render_math_text_img(inner_v, f_base, f_sub, rng=rng, level=lvl, lbl_enabled=lbl_enabled)
                vx0 = curr_x
                v_top_y = int(round(y_base - v_base_rel))
                tmp.alpha_composite(v_img, (int(round(vx0)), v_top_y))
                vx1 = vx0 + v_img.size[0]
                ax_end = _draw_lbl_vec_arrow(tmp, vx0, vx1, float(v_top_y), f_base, rng, lvl)
                curr_x = max(vx1 + 0.8 * SCALE * scale_ratio, (ax_end + 0.6 * SCALE * scale_ratio) if ax_end is not None else vx1)
                prev_was_integral = False
                i = end_v + 1
                continue
        ch = text[i]
        if ch in ('_', '^'):
            is_sup = (ch == '^')
            sub_text, i = _extract_script(i + 1)
            extra_int_drop = (3.8 if (not is_sup and prev_was_integral) else 0.0)
            prev_was_integral = False
            sub_y = y_base + int(round((-9.5 if is_sup else (2.2 + extra_int_drop)) * SCALE * scale_ratio))
            for idx_s, sc in enumerate(sub_text):
                if sc == 'ε':
                    curr_x = _draw_lbl_epsilon(tmp, curr_x, sub_y, f_sub, rng, lvl)
                    continue
                dx_j = rng.uniform(-lcfg["sub_pos_jitter_pt"], lcfg["sub_pos_jitter_pt"]) * SCALE * lvl
                dy_j = rng.uniform(-lcfg["sub_pos_jitter_pt"], lcfg["sub_pos_jitter_pt"]) * SCALE * lvl
                rot_j = rng.uniform(-lcfg["char_rot_deg"], lcfg["char_rot_deg"]) * lvl
                sf_j = 1.0 + rng.uniform(-lcfg["char_scale_frac"], lcfg["char_scale_frac"]) * lvl
                sprite, sx, sy = _render_char_sprite_lbl(sc, f_sub, sf_j, rot_j)
                tmp.alpha_composite(sprite, (int(round(curr_x + dx_j - sx)), int(round(sub_y + dy_j - sy))))
                adv = f_sub.getlength(sc)
                is_cyr = '\u0400' <= sc <= '\u04FF'
                if idx_s < len(sub_text) - 1:
                    track = (-0.5 * SCALE if is_cyr else 0.4 * SCALE) * scale_ratio
                else:
                    track = 0.3 * SCALE * scale_ratio
                curr_x += max(adv + track, adv * 0.85)
            continue
        elif ch == ' ':
            curr_x += f_base.getlength(' ')
        elif ch == 'ε':
            curr_x = _draw_lbl_epsilon(tmp, curr_x, y_base, f_base, rng, lvl)
        elif ch == '↑':
            curr_x = _draw_lbl_vert_arrow(tmp, curr_x, y_base, "up", f_base, rng, lvl)
        elif ch == '↓':
            curr_x = _draw_lbl_vert_arrow(tmp, curr_x, y_base, "down", f_base, rng, lvl)
        elif ch == '∮':
            curr_x = _draw_lbl_oint(tmp, curr_x, y_base, f_base, rng, lvl)
            prev_was_integral = True
        elif ch == '∫':
            dx_j = rng.uniform(-lcfg["char_dx_pt"], lcfg["char_dx_pt"]) * SCALE * lvl
            dy_j = rng.uniform(-lcfg["char_dy_pt"], lcfg["char_dy_pt"]) * SCALE * lvl
            rot_j = rng.uniform(-lcfg["char_rot_deg"], lcfg["char_rot_deg"]) * lvl
            sf_j = 1.0 + rng.uniform(-lcfg["char_scale_frac"], lcfg["char_scale_frac"]) * lvl
            sprite, sx, sy = _render_char_sprite_lbl(ch, f_base, sf_j, rot_j)
            tmp.alpha_composite(sprite, (int(round(curr_x + dx_j - sx)), int(round(y_base + dy_j - sy))))
            curr_x += f_base.getlength(ch) + 0.2 * SCALE * scale_ratio
            prev_was_integral = True
        elif ch == 'α':
            aim = _render_alpha_sprite_lbl(f_base.size, rng, lvl, lcfg)
            if aim is not None:
                dx_j = rng.uniform(-lcfg["char_dx_pt"], lcfg["char_dx_pt"]) * SCALE * lvl
                dy_j = rng.uniform(-lcfg["char_dy_pt"], lcfg["char_dy_pt"]) * SCALE * lvl
                mid_y = y_base - 9.8 * SCALE * scale_ratio
                tmp.alpha_composite(aim, (int(round(curr_x + dx_j)), int(round(mid_y - aim.size[1] / 2.0 + dy_j))))
                curr_x += aim.size[0] + 0.5 * SCALE * scale_ratio
            else:
                curr_x += f_base.getlength(ch)
            prev_was_integral = False
        elif ch == 'ρ':
            rim = _render_sym_sprite_lbl("rho", f_base.size, rng, lvl, lcfg)
            if rim is not None:
                dx_j = rng.uniform(-lcfg["char_dx_pt"], lcfg["char_dx_pt"]) * SCALE * lvl
                dy_j = rng.uniform(-lcfg["char_dy_pt"], lcfg["char_dy_pt"]) * SCALE * lvl
                py = int(round(y_base - 4.1 * SCALE * scale_ratio - 0.58 * rim.size[1] + dy_j))
                tmp.alpha_composite(rim, (int(round(curr_x + dx_j)), py))
                curr_x += rim.size[0] + 0.7 * SCALE * scale_ratio
            else:
                curr_x += f_base.getlength(ch)
            prev_was_integral = False
        else:
            prev_was_integral = False
            is_cyr_upper = ('\u0410' <= ch <= '\u042f') or ch == '\u0401'
            is_cyr_lower = ('\u0430' <= ch <= '\u044f') or ch == '\u0451'
            track = (1.2 if is_cyr_upper else (-0.6 if is_cyr_lower else 0.5)) * SCALE * scale_ratio
            dx_j = rng.uniform(-lcfg["char_dx_pt"], lcfg["char_dx_pt"]) * SCALE * lvl
            dy_j = rng.uniform(-lcfg["char_dy_pt"], lcfg["char_dy_pt"]) * SCALE * lvl
            rot_j = rng.uniform(-lcfg["char_rot_deg"], lcfg["char_rot_deg"]) * lvl
            sf_j = 1.0 + rng.uniform(-lcfg["char_scale_frac"], lcfg["char_scale_frac"]) * lvl
            sprite, sx, sy = _render_char_sprite_lbl(ch, f_base, sf_j, rot_j)
            tmp.alpha_composite(sprite, (int(round(curr_x + dx_j - sx)), int(round(y_base + dy_j - sy))))
            curr_x += f_base.getlength(ch) + track
        i += 1

    bb = tmp.getbbox()
    if not bb:
        return Image.new('RGBA', (10, 10), (0, 0, 0, 0)), 0.0
    cropped = enforce_monochrome_black(tmp.crop(bb))
    baseline_rel = y_base - bb[1]
    return cropped, baseline_rel


def _render_stacked_fraction_img(num_str, den_str, f_base=font_main, f_sub=font_sub, rng=None, level=None):
    """Renders a vertical fraction image matched in stroke & scale to diagram typography."""
    num_img, _ = _render_math_text_img(num_str, f_base, f_sub, rng=rng, level=level)
    den_img, _ = _render_math_text_img(den_str, f_base, f_sub, rng=rng, level=level)
    wn, hn = num_img.size
    wd, hd = den_img.size

    scale_ratio = f_base.size / 272.0
    pad = int(round(4.5 * SCALE * scale_ratio))
    bar_len = max(wn, wd) + 2 * pad
    gap = int(round(2.4 * SCALE * scale_ratio))
    bar_w = max(float(STROKE_MIN), STROKE_MAIN_PT * SCALE * scale_ratio - 0.5)

    margin = 48
    cw = int(bar_len + 2 * margin)
    ch = int(hn + gap + bar_w + gap + hd + 2 * margin)
    img = Image.new('RGBA', (cw, ch), (0, 0, 0, 0))
    eng = StrokeEngine(canvas=img, scale=SCALE, level=level, config=HUMANIZE["images"], margin_px=0, figure_id="diag_frac")

    cx = cw / 2.0
    bar_y = margin + hn + gap + bar_width_safe(bar_w) / 2.0
    img.alpha_composite(num_img, (int(round(cx - wn / 2.0)), int(round(bar_y - bar_w / 2.0 - gap - hn))))
    eng.stroke_px(
        [(cx - bar_len / 2.0, bar_y), (cx + bar_len / 2.0, bar_y)],
        base_px=bar_w, kind="bar", seed=rng, target=img,
        allow_overshoot_start=False, allow_overshoot_end=False, enforce_margin=False,
    )
    img.alpha_composite(den_img, (int(round(cx - wd / 2.0)), int(round(bar_y + bar_w / 2.0 + gap))))

    bb = img.getbbox()
    cropped = enforce_monochrome_black(img.crop(bb))
    bar_rel = bar_y - bb[1]
    return cropped, bar_rel


def bar_width_safe(w):
    return max(STROKE_MIN, w)


class DiagramBuilder:
    """2-pass Z-index canvas backed by StrokeEngine, with page-scale stroke calibration, physics & overlap verification + ideal JSON export."""
    def __init__(self, width, height, name, level=None, disabled_params=None, force_full_width=False):
        self.W = width
        self.H = height
        self.name = name
        self.level = HUMANIZE_LEVEL if level is None else max(0.0, min(1.0, float(level)))
        self.rng = random.Random(make_seed("diagram", name))
        w_frac, eff_w_in, eff_w_pt, eff_scale, is_wide = DocxConspectBuilder.compute_diagram_insert_spec(
            f"{name}.png", width, height, level=self.level
        )
        if force_full_width or is_wide:
            w_frac = 1.0
            eff_w_in = float(RULES_LOCK["images"]["insert_width_inches"])
            eff_w_pt = eff_w_in * 72.0
            eff_scale = width / eff_w_pt
        self.insert_width_frac = w_frac
        self.eff_scale = eff_scale

        self.img = Image.new('RGBA', (width, height), (0, 0, 0, 0))        # Pass 1: Geometry layer
        self.engine = StrokeEngine(
            canvas=self.img,
            scale=SCALE,
            level=self.level,
            config=HUMANIZE["images"],
            disabled_params=disabled_params,
            margin_px=CANVAS_MARGIN_PX,
            figure_id=name,
        )
        self.draw = _CanvasHandle(self.img, self.engine, builder=self)
        self.text_img = Image.new('RGBA', (width, height), (0, 0, 0, 0))   # Pass 2: Text layer
        self.text_boxes = []
        self.text_box_meta = []
        self.extra_meta = {
            "pressure": HUMANIZE["images"]["pressure"],
            "insert_width_frac": round(self.insert_width_frac, 4),
            "eff_scale": round(self.eff_scale, 4),
        }

    def px_for_page_pt(self, target_page_pt: float, min_page_pt: float = None) -> float:
        """Converts desired PDF page stroke width (pt) into canvas px accounting for insertion scale & PIL +0.5px boundary."""
        eff_pt = max(float(min_page_pt), float(target_page_pt)) if min_page_pt is not None else float(target_page_pt)
        return max(4.5, eff_pt * self.eff_scale - 0.5)

    def w_main(self) -> float:
        return self.px_for_page_pt(STROKE_MAIN_PT, STROKE_MIN_PT)

    def w_aux(self) -> float:
        return self.px_for_page_pt(STROKE_AUX_PT, STROKE_AUX_MIN_PT)

    def w_bold(self) -> float:
        return self.px_for_page_pt(STROKE_BOLD_PT, STROKE_MAIN_PT)

    def child_rng(self, *tags):
        return random.Random(make_seed("diag_item", self.name, *tags))

    def place_text(self, x, y, text, f_base=font_label, f_sub=font_sub_lbl, anchor="lt",
                   register=True, seed_tag=None, allow_jitter=True, role="label"):
        lvl = self.level
        lbl_on = self.engine.is_enabled("labels")
        lbl_rng = self.child_rng("txt", len(self.text_boxes), text, seed_tag)
        txt_img, base_rel = _render_math_text_img(text, f_base, f_sub, rng=lbl_rng, level=lvl, lbl_enabled=lbl_on)

        if lvl > 0 and allow_jitter and lbl_on:
            dx = lbl_rng.uniform(-0.8, 0.8) * SCALE * lvl
            dy = lbl_rng.uniform(-0.8, 0.8) * SCALE * lvl
        else:
            dx = dy = 0.0

        tw, th = txt_img.size
        px = self._anchor_x(x + dx, tw, anchor)
        py = self._anchor_y(y + dy, th, anchor)
        self.text_img.alpha_composite(txt_img, (px, py))
        box = (px, py, px + tw, py + th)
        if register:
            self.text_boxes.append((text, box))
            self.text_box_meta.append({"label": text, "box": list(box), "role": role, "font_px": int(f_base.size)})
        return box

    def place_fraction_expr(self, x, y, parts, f_base=font_main, f_sub=font_sub, anchor="lt"):
        """
        Places an inline sequence of text strings and ('frac', num, den) tuples on a single axis.
        `y` aligns to center/top/mid depending on anchor.
        """
        lvl = self.level
        lbl_rng = self.child_rng("fexpr", len(self.text_boxes), str(parts))
        rendered = []
        max_above = 0.0
        max_below = 0.0
        total_w = 0
        scale_ratio = f_base.size / 272.0
        y_mid_off = 10.1 * SCALE * scale_ratio

        for item in parts:
            if isinstance(item, tuple) and item[0] == 'frac':
                fim, bar_rel = _render_stacked_fraction_img(item[1], item[2], f_base, f_sub, rng=lbl_rng, level=lvl)
                rendered.append(('frac', fim, bar_rel, 0))
                max_above = max(max_above, bar_rel)
                max_below = max(max_below, fim.size[1] - bar_rel)
                total_w += fim.size[0]
            else:
                lead = len(item) - len(item.lstrip(' '))
                lead_px = lead * int(round(18 * scale_ratio))
                tim, base_rel = _render_math_text_img(item.strip() or item, f_base, f_sub, rng=lbl_rng, level=lvl)
                mid_rel = base_rel - y_mid_off
                rendered.append(('txt', tim, mid_rel, lead_px))
                max_above = max(max_above, mid_rel)
                max_below = max(max_below, tim.size[1] - mid_rel)
                total_w += tim.size[0] + lead_px
            total_w += int(round(12 * scale_ratio))

        total_w = max(10, total_w - int(round(12 * scale_ratio)))
        total_h = int(math.ceil(max_above + max_below))
        comp = Image.new('RGBA', (total_w + 10, total_h + 10), (0, 0, 0, 0))
        axis_y = max_above + 5
        cx = 0
        for kind, rim, axis_rel, lead_px in rendered:
            cx += lead_px
            ry = int(round(axis_y - axis_rel))
            comp.alpha_composite(rim, (cx, ry))
            cx += rim.size[0] + int(round(12 * scale_ratio))

        bb = comp.getbbox()
        cropped = enforce_monochrome_black(comp.crop(bb) if bb else comp)
        cw, ch = cropped.size
        px = self._anchor_x(x, cw, anchor)
        py = self._anchor_y(y, ch, anchor)
        self.text_img.alpha_composite(cropped, (px, py))
        box = (px, py, px + cw, py + ch)
        self.text_boxes.append((str(parts), box))
        self.text_box_meta.append({"label": str(parts), "box": list(box), "role": "formula", "font_px": int(f_base.size)})
        return box

    def _anchor_x(self, x, w, anchor):
        if anchor[0] == 'm':
            return int(round(x - w / 2.0))
        if anchor[0] == 'r':
            return int(round(x - w))
        return int(round(x))

    def _anchor_y(self, y, h, anchor):
        if anchor[1] == 'm':
            return int(round(y - h / 2.0))
        if anchor[1] == 'b':
            return int(round(y - h))
        return int(round(y))

    def save(self, out_path, max_geom_text_overlap_px=18, save_json=True):
        # Verify bounds & text-on-text overlaps before saving
        for lbl, (x1, y1, x2, y2) in self.text_boxes:
            if x1 < CANVAS_MARGIN_PX or y1 < 8 or x2 > self.W - CANVAS_MARGIN_PX or y2 > self.H - 8:
                raise RuntimeError(f"[{self.name}] Text clipped/out of bounds: {lbl!r} box={(x1,y1,x2,y2)} canvas=({self.W},{self.H})")
        for i in range(len(self.text_boxes)):
            lbl1, b1 = self.text_boxes[i]
            for j in range(i + 1, len(self.text_boxes)):
                lbl2, b2 = self.text_boxes[j]
                ix1 = max(b1[0], b2[0])
                iy1 = max(b1[1], b2[1])
                ix2 = min(b1[2], b2[2])
                iy2 = min(b1[3], b2[3])
                if ix2 > ix1 + 2 and iy2 > iy1 + 2:
                    raise RuntimeError(f"[{self.name}] Text overlap between {lbl1!r} {b1} and {lbl2!r} {b2}")

        # Verify pixel-level text-on-geometry collision per label
        g_arr = np.array(self.img)[:, :, 3] > 64
        t_arr = np.array(self.text_img)[:, :, 3] > 64
        for lbl, (x1, y1, x2, y2) in self.text_boxes:
            cx1, cy1 = max(0, x1), max(0, y1)
            cx2, cy2 = min(self.W, x2), min(self.H, y2)
            ov_px = int(np.logical_and(g_arr[cy1:cy2, cx1:cx2], t_arr[cy1:cy2, cx1:cx2]).sum())
            if ov_px > max_geom_text_overlap_px:
                raise RuntimeError(f"[{self.name}] Text-on-geometry collision for {lbl!r} box={(x1,y1,x2,y2)}: {ov_px} px")

        # Automatic physics check on recorded vectors & rays
        phys_violations = self.engine.verify_physics(max_angle_deg=1.0, max_end_shift_pt=1.0)
        if phys_violations:
            raise RuntimeError(f"[{self.name}] Physics vector/ray violation (>1 deg or >1 pt): {phys_violations}")

        composed = Image.alpha_composite(self.img, self.text_img)
        composed = enforce_monochrome_black(composed)
        composed.save(str(out_path))

        if save_json:
            meta_path = Path(out_path).with_suffix(".json")
            meta = {
                "figure_id": self.name,
                "width_px": self.W,
                "height_px": self.H,
                "scale": SCALE,
                "insert_width_frac": round(self.insert_width_frac, 4),
                "eff_scale": round(self.eff_scale, 4),
                "humanize_level": self.level,
                "text_boxes": self.text_box_meta if len(self.text_box_meta) == len(self.text_boxes)
                else [{"label": lbl, "box": list(box)} for lbl, box in self.text_boxes],
                "strokes": [
                    {
                        "kind": r["kind"],
                        "stroke_class": r.get("stroke_class", "main"),
                        "ideal_start_pt": list(r["ideal_start_pt"]),
                        "ideal_end_pt": list(r["ideal_end_pt"]),
                        "ideal_len_pt": round(r.get("ideal_len_pt", 0.0), 4),
                        "actual_start_pt": list(r["actual_start_pt"]),
                        "actual_end_pt": list(r["actual_end_pt"]),
                        "ideal_pts_pt": [[round(px, 3), round(py, 3)] for px, py in r.get("ideal_pts_pt", [])],
                        "max_perp_dev_pt": round(r.get("max_perp_dev_pt", 0.0), 4),
                        "base_px": r["base_px"],
                    }
                    for r in self.engine.records
                ],
                "extra": self.extra_meta,
                "physics_violations": phys_violations,
            }
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

        print(f"Generated {out_path} ({self.W}x{self.H})")


def reflect_point_across_line(p, a, b):
    """Exact 2D reflection of point p across infinite line passing through a and b."""
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    d2 = dx * dx + dy * dy
    ux, uy = dx / d2, dy / d2
    t = (px - ax) * dx + (py - ay) * dy
    proj_x = ax + t * ux
    proj_y = ay + t * uy
    return (2 * proj_x - px, 2 * proj_y - py)


def line_x_intersection(p1, p2, target_x):
    x1, y1 = p1
    x2, y2 = p2
    t = (target_x - x1) / float(x2 - x1)
    return (target_x, y1 + t * (y2 - y1))


# ==============================================================================
# 1. INTERFERENCE GEOMETRY (Full width, clean, spacious, Photo 1 faithful)
# ==============================================================================
def generate_01_interference_geometry(output_dir):
    W, H = CANVAS_W, 1520
    c = DiagramBuilder(W, H, "01_interference_geometry")
    d = c.draw

    xs = 380
    ys1, ys2 = 450, 1070
    ymid = (ys1 + ys2) // 2  # 760
    xscreen = 2360
    yb = 310

    # Pass 1: Geometry
    # Screen + hatching
    draw_quick_hand_arrow(d, xscreen, 1260, xscreen, 140, width=STROKE_BOLD, arrow_len=54)
    for ty in range(210, 1220, 52):
        draw_quick_hand_line(d, xscreen, ty, xscreen + 46, ty + 32, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)

    # Dashed optical axis & projections
    draw_living_dashed_line(d, xs - 80, ymid, xscreen, ymid, width=STROKE_MIN)
    draw_living_dashed_line(d, xs, ys1, xscreen, ys1, width=STROKE_MIN)
    draw_living_dashed_line(d, xs, ys2, xscreen, ys2, width=STROKE_MIN)

    # Dimension bracket d (left)
    xd = 210
    draw_quick_hand_line(d, xd, ys1, xd, ys2, width=STROKE_MAIN)
    draw_quick_hand_line(d, xd - 26, ys1, xd + 26, ys1, width=STROKE_MAIN)
    draw_quick_hand_line(d, xd - 26, ys2, xd + 26, ys2, width=STROKE_MAIN)

    # Dimension bracket L (bottom)
    yl = 1320
    draw_quick_hand_line(d, xs, yl, xscreen, yl, width=STROKE_MAIN)
    draw_quick_hand_line(d, xs, yl - 28, xs, yl + 28, width=STROKE_MAIN)
    draw_quick_hand_line(d, xscreen, yl - 28, xscreen, yl + 28, width=STROKE_MAIN)

    # Dimension bracket x (right)
    xx = 2630
    draw_quick_hand_line(d, xx, ymid, xx, yb, width=STROKE_MAIN)
    draw_quick_hand_line(d, xx - 26, ymid, xx + 26, ymid, width=STROKE_MAIN)
    draw_quick_hand_line(d, xx - 26, yb, xx + 26, yb, width=STROKE_MAIN)

    # Rays S1 -> B and S2 -> B
    draw_quick_hand_line(d, xs, ys1, xscreen, yb, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0)
    draw_quick_hand_line(d, xs, ys2, xscreen, yb, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0)

    m1x = 1800
    m1y = ys1 + (yb - ys1) * ((m1x - xs) / float(xscreen - xs))
    draw_quick_hand_arrow(d, m1x - 45, m1y + 3, m1x + 45, m1y - 3, width=STROKE_MAIN, arrow_len=48)
    m2x = 1800
    m2y = ys2 + (yb - ys2) * ((m2x - xs) / float(xscreen - xs))
    draw_quick_hand_arrow(d, m2x - 45, m2y + 17, m2x + 45, m2y - 17, width=STROKE_MAIN, arrow_len=48)

    # Perpendicular S1 -> H on S2B
    dx = xscreen - xs
    dy = yb - ys2
    length = math.hypot(dx, dy)
    ux, uy = dx / length, dy / length
    dot = (ys1 - ys2) * uy
    hx = xs + ux * dot
    hy = ys2 + uy * dot
    draw_quick_hand_line(d, xs, ys1, hx, hy, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0)
    # Right-angle square at H
    sq = 32
    p_sq0 = (hx - sq * uy, hy + sq * ux)
    p_sq1 = (hx - sq * uy - sq * ux, hy + sq * ux - sq * uy)
    p_sq2 = (hx - sq * ux, hy - sq * uy)
    draw_quick_hand_line(d, p_sq0[0], p_sq0[1], p_sq1[0], p_sq1[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
    draw_quick_hand_line(d, p_sq1[0], p_sq1[1], p_sq2[0], p_sq2[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)

    # Source & screen dots
    for px, py in [(xs, ys1), (xs, ys2), (xscreen, yb)]:
        draw_hand_circle(d, px, py, 16, fill=INK_COLOR)

    # Pointer bracket under Δ segment (S2 .. H) -> leader down below S2B
    mx_d = (xs + hx) / 2.0 + 35
    my_d = (ys2 + hy) / 2.0 + 35
    draw_quick_hand_line(d, mx_d - 20, my_d - 15, mx_d + 40, my_d + 90, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)

    # Pass 2: Crisp 30–34 pt labels with zero collisions
    c.place_text(W // 2, 75, "Условия : d << L ,   x << L", f_base=font_label, anchor="mm")
    c.place_text(xd - 65, ymid, "d", f_base=font_main, anchor="rm")
    c.place_text(xs - 35, ys1 - 95, "S_1", f_base=font_main, f_sub=font_sub, anchor="mm")
    c.place_text(xs - 35, ys2 + 95, "S_2", f_base=font_main, f_sub=font_sub, anchor="mm")

    c.place_text(2475, yb - 20, "B", f_base=font_main, anchor="lm")
    c.place_text(2475, ys1 - 10, "A_1", f_base=font_main, f_sub=font_sub, anchor="lm")
    c.place_text(2475, ymid - 10, "O", f_base=font_main, anchor="lm")
    c.place_text(2475, ys2 - 10, "A_2", f_base=font_main, f_sub=font_sub, anchor="lm")
    c.place_text(2360, 75, "x", f_base=font_main, anchor="mm")
    c.place_text(xx + 45, (ymid + yb) // 2, "x", f_base=font_main, anchor="lm")

    c.place_text(1080, 260, "r_1", f_base=font_main, f_sub=font_sub, anchor="mm")
    c.place_text(1080, 620, "r_2", f_base=font_main, f_sub=font_sub, anchor="mm")
    c.place_text(mx_d + 60, my_d + 135, "Δ", f_base=font_main, anchor="lt")
    c.place_text((xs + xscreen) // 2, yl + 95, "L", f_base=font_main, anchor="mm")

    c.save(output_dir / "01_interference_geometry.png")


# ==============================================================================
# 2A. FRINGES AND INTENSITY E(x) (Full width, centered E axis at m=0)
# ==============================================================================
def generate_02a_fringes_and_intensity(output_dir):
    W, H = CANVAS_W, 1540
    c = DiagramBuilder(W, H, "02a_fringes_and_intensity")
    d = c.draw

    sx1, sx2 = 340, 660
    ymid = 770  # m = 0
    f_step = 300
    y_m1 = ymid - f_step   # 470
    y_m_1 = ymid + f_step  # 1070
    top_y, bot_y = 240, 1300

    # Pass 1: Geometry
    draw_quick_hand_line(d, sx1, top_y, sx2, top_y, width=STROKE_MAIN)
    draw_quick_hand_line(d, sx2, top_y, sx2, bot_y, width=STROKE_MAIN)
    draw_quick_hand_line(d, sx2, bot_y, sx1, bot_y, width=STROKE_MAIN)
    draw_quick_hand_line(d, sx1, bot_y, sx1, top_y, width=STROKE_MAIN)

    # Dark bands at ±0.5, ±1.5
    for cy_band in [ymid - 450, ymid - 150, ymid + 150, ymid + 450]:
        y1_b = max(top_y + 18, cy_band - 68)
        y2_b = min(bot_y - 18, cy_band + 68)
        for hy in range(int(y1_b), int(y2_b), 24):
            draw_quick_hand_line(d, sx1 + 14, hy, sx2 - 14, hy, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)

    # Bracket delta on left (generous clearance from left edge)
    dx = 235
    draw_quick_hand_line(d, dx, ymid, dx, y_m1, width=STROKE_MAIN)
    draw_quick_hand_line(d, dx - 22, ymid, dx + 22, ymid, width=STROKE_MAIN)
    draw_quick_hand_line(d, dx - 22, y_m1, dx + 22, y_m1, width=STROKE_MAIN)

    # Intensity axes: x vertical, E horizontal along m=0
    ox = 1320
    draw_quick_hand_arrow(d, ox, bot_y + 40, ox, 140, width=STROKE_MAIN, arrow_len=52)
    draw_quick_hand_arrow(d, ox - 40, ymid, 2500, ymid, width=STROKE_MAIN, arrow_len=52)

    # Smooth cos² intensity curve
    curve_pts = []
    for y_val in range(top_y + 20, bot_y - 15, 16):
        phase = (y_val - ymid) / float(f_step) * math.pi
        intensity = (math.cos(phase)) ** 2
        x_val = ox + 35 + intensity * 840
        curve_pts.append((x_val, y_val))
    draw_fluid_curve(d, curve_pts, width=STROKE_MAIN)

    # Dashed projection lines stopping cleanly before labels (labels placed at x=960)
    for ym in [y_m1, y_m_1]:
        draw_living_dashed_line(d, sx2, ym, 740, ym, width=STROKE_MIN)
        draw_living_dashed_line(d, 1180, ym, ox + 875, ym, width=STROKE_MIN)
    # m = 0 dashed link from strip to ox
    draw_living_dashed_line(d, sx2, ymid, 740, ymid, width=STROKE_MIN)
    draw_living_dashed_line(d, 1180, ymid, ox, ymid, width=STROKE_MIN)

    # Pass 2: Labels
    c.place_text(135, (ymid + y_m1) // 2, "δ", f_base=font_main, anchor="mm")
    c.place_text(960, y_m1, "m = 1", f_base=font_label, anchor="mm")
    c.place_text(960, ymid, "m = 0", f_base=font_label, anchor="mm")
    c.place_text(960, y_m_1, "m = -1", f_base=font_label, anchor="mm")

    c.place_text(ox, 70, "x", f_base=font_main, anchor="mm")
    c.place_text(2575, ymid - 65, "E", f_base=font_main, anchor="lm")
    c.place_text(2260, ymid + 135, "освещённость", f_base=font_label, anchor="mm")
    c.place_text(1400, 1435, "E_max = 4 · E_0 ,   E_min = 0", f_base=font_label, f_sub=font_sub_lbl, anchor="mm")

    c.save(output_dir / "02a_fringes_and_intensity.png")


# ==============================================================================
# 2B. RED VS VIOLET FRINGES (Full width, clean stacked fractions)
# ==============================================================================
def generate_02b_red_vs_violet_fringes(output_dir):
    W, H = CANVAS_W, 1780
    c = DiagramBuilder(W, H, "02b_red_vs_violet_fringes")
    d = c.draw

    rx1, rx2 = 340, 740
    vx1, vx2 = 2020, 2420
    top_y, bot_y = 650, 1390
    ymid = (top_y + bot_y) // 2  # 1020

    # Pass 1: Geometry
    for x1, x2 in [(rx1, rx2), (vx1, vx2)]:
        draw_quick_hand_line(d, x1, top_y, x2, top_y, width=STROKE_MAIN)
        draw_quick_hand_line(d, x2, top_y, x2, bot_y, width=STROKE_MAIN)
        draw_quick_hand_line(d, x2, bot_y, x1, bot_y, width=STROKE_MAIN)
        draw_quick_hand_line(d, x1, bot_y, x1, top_y, width=STROKE_MAIN)

    # Red wide fringes (period 280 px)
    for ry in [ymid - 280, ymid, ymid + 280]:
        for hy in range(ry - 56, ry + 57, 24):
            draw_quick_hand_line(d, rx1 + 14, hy, rx2 - 14, hy, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)

    # Bracket delta_kr on left of red strip
    draw_quick_hand_line(d, rx1 - 60, ymid, rx1 - 60, ymid - 280, width=STROKE_MAIN)
    draw_quick_hand_line(d, rx1 - 80, ymid, rx1 - 40, ymid, width=STROKE_MAIN)
    draw_quick_hand_line(d, rx1 - 80, ymid - 280, rx1 - 40, ymid - 280, width=STROKE_MAIN)

    # Violet narrow fringes (period 140 px -> half width!)
    for vy in [ymid - 280, ymid - 140, ymid, ymid + 140, ymid + 280]:
        for hy in range(vy - 28, vy + 29, 22):
            draw_quick_hand_line(d, vx1 + 14, hy, vx2 - 14, hy, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)

    # Bracket delta_f on right of violet strip
    draw_quick_hand_line(d, vx2 + 60, ymid, vx2 + 60, ymid - 140, width=STROKE_MAIN)
    draw_quick_hand_line(d, vx2 + 40, ymid, vx2 + 80, ymid, width=STROKE_MAIN)
    draw_quick_hand_line(d, vx2 + 40, ymid - 140, vx2 + 80, ymid - 140, width=STROKE_MAIN)

    # Pass 2: Labels
    c.place_fraction_expr(W // 2, 165, ["δ =", ("frac", "λ · L", "d"), "   =>   δ ~ λ"], f_base=font_main, f_sub=font_sub, anchor="mm")

    c.place_text((rx1 + rx2) // 2, 390, "Красный свет", f_base=font_label, anchor="mm")
    c.place_text((rx1 + rx2) // 2, 545, "λ_кр = 760 нм", f_base=font_label, f_sub=font_sub_lbl, anchor="mm")
    c.place_text(rx1 - 165, ymid - 140, "δ_кр", f_base=font_label, f_sub=font_sub_lbl, anchor="mm")
    c.place_text((rx1 + rx2) // 2, 1560, "широкие полосы", f_base=font_label, anchor="mm")

    c.place_text((vx1 + vx2) // 2, 390, "Фиолетовый", f_base=font_label, anchor="mm")
    c.place_text((vx1 + vx2) // 2, 545, "λ_ф = 380 нм", f_base=font_label, f_sub=font_sub_lbl, anchor="mm")
    c.place_text(vx2 + 165, ymid - 70, "δ_ф", f_base=font_label, f_sub=font_sub_lbl, anchor="mm")
    c.place_fraction_expr((vx1 + vx2) // 2, 1560, ["δ_ф =", ("frac", "δ_кр", "2")], f_base=font_label, f_sub=font_sub_lbl, anchor="mm")

    # Center concise physical takeaway
    c.place_text(W // 2, 850, "Белый свет :", f_base=font_label, anchor="mm")
    c.place_text(W // 2, 1000, "радужные края ,", f_base=font_label, anchor="mm")
    c.place_text(W // 2, 1150, "m = 0 — белая", f_base=font_label, anchor="mm")

    c.save(output_dir / "02b_red_vs_violet_fringes.png")


# ==============================================================================
# 3A. YOUNG'S SCHEME (1801)
# ==============================================================================
def generate_03a_young_scheme(output_dir):
    W, H = CANVAS_W, 1380
    c = DiagramBuilder(W, H, "03a_young_scheme")
    d = c.draw

    s0 = (260, 680)
    x_slit0 = 560
    x_bar = 1140
    ys1, ys2 = 480, 880
    x_scr = 2320

    # Pass 1: Geometry
    draw_hand_circle(d, s0[0], s0[1], 16, fill=INK_COLOR)
    # Single slit barrier
    draw_quick_hand_line(d, x_slit0, 320, x_slit0, 635, width=STROKE_BOLD)
    draw_quick_hand_line(d, x_slit0, 725, x_slit0, 1040, width=STROKE_BOLD)

    # Double slit barrier
    draw_quick_hand_line(d, x_bar, 240, x_bar, ys1 - 45, width=STROKE_BOLD)
    draw_quick_hand_line(d, x_bar, ys1 + 45, x_bar, ys2 - 45, width=STROKE_BOLD)
    draw_quick_hand_line(d, x_bar, ys2 + 45, x_bar, 1120, width=STROKE_BOLD)

    # Screen + fringes marks on screen
    draw_quick_hand_line(d, x_scr, 220, x_scr, 1140, width=STROKE_BOLD)
    for fy in [440, 560, 680, 800, 920]:
        draw_quick_hand_line(d, x_scr, fy - 20, x_scr + 42, fy + 10, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)

    # Rays
    draw_quick_hand_line(d, s0[0], s0[1], x_bar, ys1, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
    draw_quick_hand_line(d, s0[0], s0[1], x_bar, ys2, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
    draw_quick_hand_line(d, x_bar, ys1, x_scr, 680, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
    draw_quick_hand_line(d, x_bar, ys2, x_scr, 680, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
    draw_quick_hand_line(d, x_bar, ys1, x_scr, 460, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
    draw_quick_hand_line(d, x_bar, ys2, x_scr, 460, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)

    # Bracket d and L
    draw_quick_hand_line(d, x_bar - 75, ys1, x_bar - 75, ys2, width=STROKE_MAIN)
    draw_quick_hand_line(d, x_bar - 95, ys1, x_bar - 55, ys1, width=STROKE_MAIN)
    draw_quick_hand_line(d, x_bar - 95, ys2, x_bar - 55, ys2, width=STROKE_MAIN)

    yl = 1200
    draw_quick_hand_line(d, x_bar, yl, x_scr, yl, width=STROKE_MAIN)
    draw_quick_hand_line(d, x_bar, yl - 25, x_bar, yl + 25, width=STROKE_MAIN)
    draw_quick_hand_line(d, x_scr, yl - 25, x_scr, yl + 25, width=STROKE_MAIN)

    # Pass 2: Labels
    c.place_text(140, 80, "1. Схема Юнга (1801 г.)", f_base=font_title, anchor="lt")
    c.place_text(s0[0] - 85, s0[1], "S_0", f_base=font_main, f_sub=font_sub, anchor="mm")
    c.place_text(x_slit0, 1125, "узкая щель", f_base=font_label, anchor="mm")
    c.place_text(x_bar - 135, 680, "d", f_base=font_main, anchor="mm")
    c.place_text(x_bar + 95, ys1 - 90, "S_1", f_base=font_main, f_sub=font_sub, anchor="mm")
    c.place_text(x_bar + 95, ys2 + 90, "S_2", f_base=font_main, f_sub=font_sub, anchor="mm")
    c.place_text(x_scr + 235, 680, "Экран", f_base=font_label, anchor="mm")
    c.place_text((x_bar + x_scr) // 2, yl + 85, "L", f_base=font_main, anchor="mm")

    c.save(output_dir / "03a_young_scheme.png")


# ==============================================================================
# 3B. FRESNEL BIPRISM (Exact collinear rays & virtual sources S', S")
# ==============================================================================
def generate_03b_fresnel_biprism(output_dir):
    W, H = CANVAS_W, 1360
    c = DiagramBuilder(W, H, "03b_fresnel_biprism")
    d = c.draw

    s_pos = (320, 720)
    s1_v = (320, 410)   # S'
    s2_v = (320, 1030)  # S"
    bp_x = 1040
    bp_apex = (1180, 720)
    bp_top = (1040, 270)
    bp_bot = (1040, 1170)
    x_scr = 2320

    # Compute collinear exit rays from S' through upper prism and S" through lower prism
    # Upper ray 1 & 2 from S': pass through prism exit points around y_mid_u=520 and y_low_u=660
    def prism_exit_x(y_val):
        # Linear edge between bp_top (1040,270) / bp_bot (1040,1170) and bp_apex (1180,720)
        frac = 1.0 - abs(y_val - 720) / 450.0
        return bp_x + frac * (bp_apex[0] - bp_x)

    u_hits_in = [(bp_x, 380), (bp_x, 620)]
    u_hits_out = [(prism_exit_x(405), 405), (prism_exit_x(640), 640)]
    u_scr_pts = [line_x_intersection(s1_v, u_out, x_scr) for u_out in u_hits_out]

    l_hits_in = [(bp_x, 820), (bp_x, 1060)]
    l_hits_out = [(prism_exit_x(800), 800), (prism_exit_x(1035), 1035)]
    l_scr_pts = [line_x_intersection(s2_v, l_out, x_scr) for l_out in l_hits_out]

    # Pass 1: Geometry
    # Biprism
    draw_quick_hand_line(d, bp_top[0], bp_top[1], bp_apex[0], bp_apex[1], width=STROKE_MAIN)
    draw_quick_hand_line(d, bp_apex[0], bp_apex[1], bp_bot[0], bp_bot[1], width=STROKE_MAIN)
    draw_quick_hand_line(d, bp_bot[0], bp_bot[1], bp_top[0], bp_top[1], width=STROKE_MAIN)

    # Screen
    draw_quick_hand_line(d, x_scr, 220, x_scr, 1220, width=STROKE_BOLD)

    # Dots for S, S', S"
    draw_hand_circle(d, s_pos[0], s_pos[1], 16, fill=INK_COLOR)
    draw_hand_circle(d, s1_v[0], s1_v[1], 14, width=STROKE_MIN)
    draw_hand_circle(d, s2_v[0], s2_v[1], 14, width=STROKE_MIN)

    # Rays: solid S -> in -> out -> screen, dashed S'/S" -> out (strictly collinear!)
    for p_in, p_out, p_scr in zip(u_hits_in, u_hits_out, u_scr_pts):
        draw_quick_hand_line(d, s_pos[0], s_pos[1], p_in[0], p_in[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
        draw_quick_hand_line(d, p_in[0], p_in[1], p_out[0], p_out[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
        draw_quick_hand_line(d, p_out[0], p_out[1], p_scr[0], p_scr[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
        draw_living_dashed_line(d, s1_v[0], s1_v[1], p_out[0], p_out[1], width=STROKE_MIN)

    for p_in, p_out, p_scr in zip(l_hits_in, l_hits_out, l_scr_pts):
        draw_quick_hand_line(d, s_pos[0], s_pos[1], p_in[0], p_in[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
        draw_quick_hand_line(d, p_in[0], p_in[1], p_out[0], p_out[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
        draw_quick_hand_line(d, p_out[0], p_out[1], p_scr[0], p_scr[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
        draw_living_dashed_line(d, s2_v[0], s2_v[1], p_out[0], p_out[1], width=STROKE_MIN)

    # Highlight interference overlap zone on screen
    y_ov_top = max(u_scr_pts[0][1], l_scr_pts[0][1])
    y_ov_bot = min(u_scr_pts[1][1], l_scr_pts[1][1])
    for fy in range(int(y_ov_top), int(y_ov_bot) + 1, 45):
        draw_quick_hand_line(d, x_scr, fy - 15, x_scr + 40, fy + 10, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)

    # Pass 2: Labels
    c.place_text(140, 80, "2. Бипризма Френеля", f_base=font_title, anchor="lt")
    c.place_text(s_pos[0] - 85, s_pos[1], "S", f_base=font_main, anchor="mm")
    c.place_text(s1_v[0] - 85, s1_v[1], "S'", f_base=font_main, anchor="mm")
    c.place_text(s2_v[0] - 95, s2_v[1], 'S"', f_base=font_main, anchor="mm")
    c.place_text(2590, 720, "Экран", f_base=font_label, anchor="mm")
    c.place_text(1750, 1255, 'мнимые S\' , S"', f_base=font_label, anchor="mm")

    c.save(output_dir / "03b_fresnel_biprism.png")


# ==============================================================================
# 3C. FRESNEL BIMIRROR (Exact geometric reflection + proper shield placement)
# ==============================================================================
def generate_03c_fresnel_bimirror(output_dir):
    W, H = CANVAS_W, 1480
    c = DiagramBuilder(W, H, "03c_fresnel_bimirror")
    d = c.draw

    # Concave obtuse bimirror (~148° visually for clarity, opening toward right)
    v = (760, 740)
    m_top = (900, 260)
    m_bot = (900, 1220)
    s_pos = (1150, 740)
    s1_v = reflect_point_across_line(s_pos, v, m_top)
    s2_v = reflect_point_across_line(s_pos, v, m_bot)
    x_scr = 2320

    def on_seg(a, b, t):
        return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))

    u_hits = [on_seg(v, m_top, 0.38), on_seg(v, m_top, 0.60)]
    l_hits = [on_seg(v, m_bot, 0.38), on_seg(v, m_bot, 0.60)]

    u_scr = [line_x_intersection(s1_v, h, x_scr) for h in u_hits]
    l_scr = [line_x_intersection(s2_v, h, x_scr) for h in l_hits]

    # Pass 1: Geometry
    draw_quick_hand_line(d, m_top[0], m_top[1], v[0], v[1], width=STROKE_BOLD)
    draw_quick_hand_line(d, v[0], v[1], m_bot[0], m_bot[1], width=STROKE_BOLD)
    for t in [0.15, 0.30, 0.45, 0.60, 0.75, 0.90]:
        pt = on_seg(v, m_top, t)
        draw_quick_hand_line(d, pt[0], pt[1], pt[0] - 42, pt[1] - 14, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
        pb = on_seg(v, m_bot, t)
        draw_quick_hand_line(d, pb[0], pb[1], pb[0] - 42, pb[1] + 14, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)

    # Screen + interference hatching in overlap zone
    draw_quick_hand_line(d, x_scr, 220, x_scr, 1260, width=STROKE_BOLD)
    y_ov_top = max(u_scr[1][1], l_scr[0][1])
    y_ov_bot = min(u_scr[0][1], l_scr[1][1])
    for fy in range(int(y_ov_top), int(y_ov_bot) + 1, 45):
        draw_quick_hand_line(d, x_scr, fy - 15, x_scr + 40, fy + 10, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)

    # Dots for S, S', S"
    draw_hand_circle(d, s_pos[0], s_pos[1], 16, fill=INK_COLOR)
    draw_hand_circle(d, s1_v[0], s1_v[1], 14, width=STROKE_MIN)
    draw_hand_circle(d, s2_v[0], s2_v[1], 14, width=STROKE_MIN)

    # Incident + exact reflected rays + collinear dashed virtual extensions
    for h, ps in zip(u_hits, u_scr):
        draw_quick_hand_line(d, s_pos[0], s_pos[1], h[0], h[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
        draw_quick_hand_line(d, h[0], h[1], ps[0], ps[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
        draw_living_dashed_line(d, s1_v[0], s1_v[1], h[0], h[1], width=STROKE_MIN)

    for h, ps in zip(l_hits, l_scr):
        draw_quick_hand_line(d, s_pos[0], s_pos[1], h[0], h[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
        draw_quick_hand_line(d, h[0], h[1], ps[0], ps[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
        draw_living_dashed_line(d, s2_v[0], s2_v[1], h[0], h[1], width=STROKE_MIN)

    # Opaque shield placed right behind S (between upper & lower cones at x=1365, y=675..805)
    sh_x = 1365
    draw_quick_hand_line(d, sh_x, 675, sh_x, 805, width=STROKE_BOLD, overshoot_start=0, overshoot_end=0)
    # Leader from label "перегородка" cleanly placed in wide-open upper-right wedge (clear of 'р')
    draw_quick_hand_arrow(d, 1595, 560, sh_x + 14, 675, width=STROKE_MIN, arrow_len=36, overshoot_start=0)

    # Pass 2: Labels
    c.place_text(140, 80, "3. Бизеркало Френеля", f_base=font_title, anchor="lt")
    c.place_text(s_pos[0] + 105, s_pos[1], "S", f_base=font_main, anchor="mm")
    c.place_text(s1_v[0] - 90, s1_v[1], "S'", f_base=font_main, anchor="mm")
    c.place_text(s2_v[0] - 95, s2_v[1], 'S"', f_base=font_main, anchor="mm")
    c.place_text(1775, 480, "перегородка", f_base=font_label, anchor="mm")
    c.place_text(2590, 740, "Экран", f_base=font_label, anchor="mm")
    c.place_text(1650, 1360, 'мнимые S\' , S"', f_base=font_label, anchor="mm")

    c.save(output_dir / "03c_fresnel_bimirror.png")


# ==============================================================================
# 3D. LLOYD'S MIRROR (Exact reflection geometry + stacked λ/2)
# ==============================================================================
def generate_03d_lloyd_mirror(output_dir):
    W, H = CANVAS_W, 1340
    c = DiagramBuilder(W, H, "03d_lloyd_mirror")
    d = c.draw

    my = 840
    s_pos = (360, 560)
    s_virt = (360, 1120)  # exact reflection across y = 840
    m_x1, m_x2 = 720, 1820
    x_scr = 2320

    hit_1 = (1080, my)
    hit_2 = (1460, my)
    scr_r1 = line_x_intersection(s_virt, hit_1, x_scr)
    scr_r2 = line_x_intersection(s_virt, hit_2, x_scr)

    # Pass 1: Geometry
    draw_quick_hand_line(d, m_x1, my, m_x2, my, width=STROKE_BOLD)
    for hx in range(m_x1 + 30, m_x2 - 10, 52):
        draw_quick_hand_line(d, hx, my, hx - 34, my + 42, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)

    # Screen
    draw_quick_hand_line(d, x_scr, 200, x_scr, 1100, width=STROKE_BOLD)

    # Dots
    draw_hand_circle(d, s_pos[0], s_pos[1], 16, fill=INK_COLOR)
    draw_hand_circle(d, s_virt[0], s_virt[1], 14, width=STROKE_MIN)

    # Vertical dashed link S -> S'
    draw_living_dashed_line(d, s_pos[0], s_pos[1], s_virt[0], s_virt[1], width=STROKE_MIN)

    # Direct rays S -> screen
    draw_quick_hand_line(d, s_pos[0], s_pos[1], x_scr, scr_r1[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
    draw_quick_hand_line(d, s_pos[0], s_pos[1], x_scr, my - 30, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)

    # Reflected rays (strictly collinear with S'!)
    for hit, scr_p in [(hit_1, scr_r1), (hit_2, scr_r2)]:
        draw_quick_hand_line(d, s_pos[0], s_pos[1], hit[0], hit[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
        draw_quick_hand_line(d, hit[0], hit[1], scr_p[0], scr_p[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
        draw_living_dashed_line(d, s_virt[0], s_virt[1], hit[0], hit[1], width=STROKE_MIN)

    # Pass 2: Labels
    c.place_text(140, 80, "4. Зеркало Ллойда", f_base=font_title, anchor="lt")
    c.place_text(s_pos[0] - 80, s_pos[1], "S", f_base=font_main, anchor="mm")
    c.place_text(s_virt[0] - 80, s_virt[1], "S'", f_base=font_main, anchor="mm")
    c.place_text(1610, my + 115, "зеркало", f_base=font_label, anchor="mm")
    c.place_text(2580, 640, "Экран", f_base=font_label, anchor="mm")
    c.place_fraction_expr(1700, 1175, ["потеря", ("frac", "λ", "2"), "=> на краю min"], f_base=font_label, f_sub=font_sub_lbl, anchor="mm")

    c.save(output_dir / "03d_lloyd_mirror.png")


# ==============================================================================
# 3E. BILLET BILENS (Biconvex lens halves + central shield + real S', S")
# ==============================================================================
def generate_03e_billet_bilens(output_dir):
    W, H = CANVAS_W, 1380
    c = DiagramBuilder(W, H, "03e_billet_bilens")
    d = c.draw

    s_pos = (240, 740)
    lx = 880
    s1_real = (1560, 580)   # S'
    s2_real = (1560, 900)   # S"
    x_scr = 2320

    # Lens halves (biconvex!)
    def draw_biconvex_half(y_top, y_bot):
        h_half = (y_bot - y_top) / 2.0
        yc = (y_top + y_bot) / 2.0
        bulge = 55
        left_arc = []
        right_arc = []
        for k in range(21):
            t = k / 20.0
            y = y_top + t * (y_bot - y_top)
            dx = bulge * math.sin(t * math.pi)
            left_arc.append((lx - dx, y))
            right_arc.append((lx + dx, y))
        draw_fluid_curve(d, left_arc, width=STROKE_MAIN)
        draw_fluid_curve(d, right_arc, width=STROKE_MAIN)

    # Pass 1: Geometry
    draw_biconvex_half(320, 680)
    draw_biconvex_half(800, 1160)

    # Gap bracket d
    draw_quick_hand_line(d, lx, 680, lx, 800, width=STROKE_MAIN)
    # Central opaque shield (перегородка) right after gap
    draw_quick_hand_line(d, lx + 120, 740, lx + 340, 740, width=STROKE_BOLD)

    # Screen
    draw_quick_hand_line(d, x_scr, 220, x_scr, 1240, width=STROKE_BOLD)

    # Dots
    draw_hand_circle(d, s_pos[0], s_pos[1], 16, fill=INK_COLOR)
    draw_hand_circle(d, s1_real[0], s1_real[1], 15, fill=INK_COLOR)
    draw_hand_circle(d, s2_real[0], s2_real[1], 15, fill=INK_COLOR)

    # Rays: S -> upper lens -> S' -> screen; S -> lower lens -> S" -> screen
    for ly_u in [380, 620]:
        scr_p = line_x_intersection((lx, ly_u), s1_real, x_scr)
        # Continue cone from S' to screen symmetrically/realistically
        scr_p2 = line_x_intersection(s1_real, (lx, ly_u), x_scr) if False else scr_p
        draw_quick_hand_line(d, s_pos[0], s_pos[1], lx, ly_u, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
        draw_quick_hand_line(d, lx, ly_u, scr_p[0], scr_p[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)

    for ly_l in [860, 1100]:
        scr_p = line_x_intersection((lx, ly_l), s2_real, x_scr)
        draw_quick_hand_line(d, s_pos[0], s_pos[1], lx, ly_l, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
        draw_quick_hand_line(d, lx, ly_l, scr_p[0], scr_p[1], width=STROKE_MIN, overshoot_start=0, overshoot_end=0)

    # Leader arrow pointing cleanly left of S' down to shield (completely clear of S' and rays!)
    draw_quick_hand_arrow(d, 1340, 395, lx + 225, 725, width=STROKE_MIN, arrow_len=36, overshoot_start=0)

    # Pass 2: Labels
    c.place_text(140, 80, "5. Билинза Бийе", f_base=font_title, anchor="lt")
    c.place_text(s_pos[0] - 75, s_pos[1], "S", f_base=font_main, anchor="mm")
    c.place_text(lx - 115, 740, "d", f_base=font_main, anchor="mm")
    c.place_text(1450, 315, "перегородка", f_base=font_label, anchor="mm")
    c.place_text(s1_real[0] + 5, s1_real[1] - 95, "S'", f_base=font_main, anchor="mm")
    c.place_text(s2_real[0] + 5, s2_real[1] + 95, 'S"', f_base=font_main, anchor="mm")
    c.place_text(2590, 740, "Экран", f_base=font_label, anchor="mm")
    c.place_text(1700, 1275, 'S\' , S" — действительные', f_base=font_label, anchor="mm")

    c.save(output_dir / "03e_billet_bilens.png")


# ==============================================================================
# 4A. THIN FILM INTERFERENCE (Normal + angle i_2 + zero collisions)
# ==============================================================================
def generate_04a_thin_film_interference(output_dir):
    W, H = CANVAS_W, 1480
    c = DiagramBuilder(W, H, "04a_thin_film_interference")
    d = c.draw

    fx1, fx2 = 260, 2540
    fy_top = 560
    fy_bot = 1100

    p_inc = (600, 160)
    p_hit1 = (1060, fy_top)
    p_refl1 = (1520, 160)
    p_bot = (1320, fy_bot)
    p_hit2 = (1580, fy_top)
    p_refl2 = (2040, 160)

    # Pass 1: Geometry
    draw_quick_hand_line(d, fx1, fy_top, fx2, fy_top, width=STROKE_BOLD)
    draw_quick_hand_line(d, fx1, fy_bot, fx2, fy_bot, width=STROKE_BOLD)

    # Thickness bracket d
    dx_b = 350
    draw_quick_hand_line(d, dx_b, fy_top, dx_b, fy_bot, width=STROKE_MAIN)
    draw_quick_hand_line(d, dx_b - 24, fy_top, dx_b + 24, fy_top, width=STROKE_MAIN)
    draw_quick_hand_line(d, dx_b - 24, fy_bot, dx_b + 24, fy_bot, width=STROKE_MAIN)

    # Normal at p_hit1
    draw_living_dashed_line(d, p_hit1[0], 260, p_hit1[0], fy_bot - 40, width=STROKE_MIN)

    # Incident, refracted, reflected rays
    draw_quick_hand_arrow(d, p_inc[0], p_inc[1], p_hit1[0], p_hit1[1], width=STROKE_MAIN, arrow_len=48)
    draw_quick_hand_arrow(d, p_hit1[0], p_hit1[1], p_refl1[0], p_refl1[1], width=STROKE_MAIN, arrow_len=48)
    draw_quick_hand_arrow(d, p_hit1[0], p_hit1[1], p_bot[0], p_bot[1], width=STROKE_MIN, arrow_len=44)
    draw_quick_hand_arrow(d, p_bot[0], p_bot[1], p_hit2[0], p_hit2[1], width=STROKE_MIN, arrow_len=44)
    draw_quick_hand_arrow(d, p_hit2[0], p_hit2[1], p_refl2[0], p_refl2[1], width=STROKE_MAIN, arrow_len=48)

    # Angle arc for i_2 inside film (between downward normal 90° and refracted ray)
    ang_refr = math.degrees(math.atan2(p_bot[1] - p_hit1[1], p_bot[0] - p_hit1[0]))
    draw_arrow_arc(d, p_hit1[0], p_hit1[1], 210, ang_refr, 90, width=STROKE_MIN)

    # Leader arrow pointing cleanly to p_hit1 from empty space below incident ray 1 (no ray crossings!)
    draw_quick_hand_arrow(d, 735, 495, p_hit1[0] - 48, fy_top - 10, width=STROKE_MIN, arrow_len=36, overshoot_start=0)

    # Pass 2: Labels
    c.place_text(dx_b - 90, (fy_top + fy_bot) // 2, "d", f_base=font_main, anchor="mm")
    c.place_text(2290, 445, "Воздух (n_0 = 1)", f_base=font_label, f_sub=font_sub_lbl, anchor="mm")
    c.place_text(670, 815, "Плёнка n", f_base=font_label, anchor="mm")
    c.place_text(670, 955, "(n > n_0)", f_base=font_label, f_sub=font_sub_lbl, anchor="mm")
    c.place_text(1590, 120, "1", f_base=font_main, anchor="mm")
    c.place_text(2110, 120, "2", f_base=font_main, anchor="mm")
    c.place_text(1190, 895, "i_2", f_base=font_label, f_sub=font_sub_lbl, anchor="mm")
    c.place_fraction_expr(390, 415, ["потеря", ("frac", "λ", "2")], f_base=font_label, f_sub=font_sub_lbl, anchor="mm")
    c.place_fraction_expr(W // 2, 1320, ["Δ = 2 · d · n · cos i_2 -", ("frac", "λ", "2")], f_base=font_main, f_sub=font_sub, anchor="mm")

    c.save(output_dir / "04a_thin_film_interference.png")


# ==============================================================================
# 4B. NEWTON'S RINGS (Photo 4 full circle C, B, O, A + separate ring pattern)
# ==============================================================================
def generate_04b_newtons_rings(output_dir):
    W, H = CANVAS_W, 1800
    c = DiagramBuilder(W, H, "04b_newtons_rings")
    d = c.draw

    # Left side: Geometry of curvature circle + lens + flat glass
    cx_c, cy_c = 860, 660
    R_px = 580
    gy = cy_c + R_px  # 1240 (contact point O = (860, 1240))
    gx1, gx2 = 220, 1560

    # Pass 1: Geometry
    # Flat glass plate + hatching
    draw_quick_hand_line(d, gx1, gy, gx2, gy, width=STROKE_BOLD)
    for hx in range(gx1 + 30, gx2 - 10, 56):
        draw_quick_hand_line(d, hx, gy, hx - 34, gy + 44, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)

    # Full thin curvature circle (radius R)
    draw_hand_circle(d, cx_c, cy_c, R_px, width=STROKE_MIN)

    # Thick plano-convex lens lower profile + flat lens top
    dx_lens = 450
    y_lens_top = cy_c + math.sqrt(R_px**2 - dx_lens**2)  # ~1025
    lens_arc = []
    for xv in range(cx_c - dx_lens, cx_c + dx_lens + 1, 20):
        yv = cy_c + math.sqrt(max(0.0, R_px**2 - (xv - cx_c)**2))
        lens_arc.append((xv, yv))
    draw_fluid_curve(d, lens_arc, width=STROKE_BOLD)
    draw_quick_hand_line(d, cx_c - dx_lens, y_lens_top, cx_c + dx_lens, y_lens_top, width=STROKE_MAIN)

    # Vertical diameter C -> O
    draw_living_dashed_line(d, cx_c, cy_c, cx_c, gy, width=STROKE_MIN)
    # Radius vector R from C to upper-left circle rim
    ang_r = math.radians(215)
    rx_rim = cx_c + R_px * math.cos(ang_r)
    ry_rim = cy_c + R_px * math.sin(ang_r)
    draw_quick_hand_arrow(d, cx_c, cy_c, rx_rim, ry_rim, width=STROKE_MAIN, arrow_len=44, overshoot_start=0)

    # Ring radius r -> point D on lens, B on axis, A on glass
    r_px = 310
    xa = cx_c + r_px  # 1170
    yd = cy_c + math.sqrt(R_px**2 - r_px**2)  # ~1150
    draw_quick_hand_line(d, cx_c, yd, xa, yd, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)  # B - D
    draw_quick_hand_line(d, xa, gy, xa, yd, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0)    # A - D (gap d)

    # Reflected rays 1 & 2 going up at x = xa - 55 and xa
    draw_quick_hand_arrow(d, xa - 45, yd, xa - 45, 760, width=STROKE_MIN, arrow_len=42, overshoot_start=0)
    draw_quick_hand_arrow(d, xa, gy, xa, 760, width=STROKE_MIN, arrow_len=42, overshoot_start=0)

    # Dimension bracket r below plate (pushed to gy+165 so O, A sit completely clear of hatch ticks)
    yr = gy + 170
    draw_quick_hand_line(d, cx_c, yr, xa, yr, width=STROKE_MAIN)
    draw_quick_hand_line(d, cx_c, yr - 24, cx_c, yr + 24, width=STROKE_MAIN)
    draw_quick_hand_line(d, xa, yr - 24, xa, yr + 24, width=STROKE_MAIN)

    # Leader for gap d
    draw_quick_hand_arrow(d, 1340, 1140, xa + 12, (gy + yd) / 2.0, width=STROKE_MIN, arrow_len=32, overshoot_start=0)

    # Dots C, O, A
    for px, py in [(cx_c, cy_c), (cx_c, gy), (xa, gy)]:
        draw_hand_circle(d, px, py, 14, fill=INK_COLOR)

    # Right side (completely separate!): Top-down Newton's rings sketch
    rx_c, ry_c = 2220, 740
    draw_hand_circle(d, rx_c, ry_c, 42, fill=INK_COLOR)
    for r_ring in [125, 215, 300, 380]:
        draw_hand_circle(d, rx_c, ry_c, r_ring, width=STROKE_MAIN)

    # Pass 2: Labels
    c.place_text(cx_c + 45, cy_c - 65, "C", f_base=font_label, anchor="mm")
    c.place_text(670, 395, "R", f_base=font_main, anchor="mm")
    c.place_text(350, 1085, "линза", f_base=font_label, anchor="rm")
    c.place_text(440, gy + 155, "плоское", f_base=font_label, anchor="mm")
    c.place_text(440, gy + 270, "стекло", f_base=font_label, anchor="mm")
    c.place_text(cx_c - 55, gy + 115, "O", f_base=font_label, anchor="rm")
    c.place_text(xa + 65, gy + 115, "A", f_base=font_label, anchor="lm")
    c.place_text(cx_c - 45, yd - 35, "B", f_base=font_label, anchor="rm")
    c.place_text(1395, 1130, "d", f_base=font_main, anchor="lm")
    c.place_text((cx_c + xa) // 2, yr + 85, "r", f_base=font_main, anchor="mm")
    c.place_text(xa - 80, 705, "1", f_base=font_label, anchor="mm")
    c.place_text(xa + 45, 705, "2", f_base=font_label, anchor="mm")
    c.place_fraction_expr(1120, 1645, ["потеря", ("frac", "λ", "2")], f_base=font_label, f_sub=font_sub_lbl, anchor="mm")

    c.place_text(rx_c, 220, "Картина колец", f_base=font_label, anchor="mm")
    c.place_text(rx_c, 1280, "центр (m = 0) —", f_base=font_label, anchor="mm")
    c.place_text(rx_c, 1410, "тёмное пятно", f_base=font_label, anchor="mm")

    c.save(output_dir / "04b_newtons_rings.png")


# ==============================================================================
# 5A. TEMPORAL COHERENCE (Spacious wave train)
# ==============================================================================
def generate_05a_temporal_coherence(output_dir):
    W, H = CANVAS_W, 1240
    c = DiagramBuilder(W, H, "05a_temporal_coherence")
    d = c.draw

    cy = 600
    wx1, wx2 = 240, 2560

    # Pass 1: Geometry
    draw_living_dashed_line(d, wx1 - 40, cy, wx2 + 40, cy, width=STROKE_MIN)

    wave_pts = []
    L_train = wx2 - wx1
    for x_val in range(wx1, wx2 + 1, 12):
        t = (x_val - wx1) / float(L_train)
        envelope = math.sin(t * math.pi) ** 1.4
        y_val = cy + envelope * 220 * math.sin(t * 14 * math.pi)
        wave_pts.append((x_val, y_val))
    draw_fluid_curve(d, wave_pts, width=STROKE_MAIN)

    # Bracket l_kog
    dy_l = 930
    draw_quick_hand_line(d, wx1 + 60, dy_l, wx2 - 60, dy_l, width=STROKE_MAIN)
    draw_quick_hand_line(d, wx1 + 60, dy_l - 26, wx1 + 60, dy_l + 26, width=STROKE_MAIN)
    draw_quick_hand_line(d, wx2 - 60, dy_l - 26, wx2 - 60, dy_l + 26, width=STROKE_MAIN)

    # Pass 2: Labels
    c.place_text(W // 2, 160, "Волновой цуг (длительность τ_ког)", f_base=font_main, f_sub=font_sub, anchor="mm")
    c.place_text(W // 2, 1085, "l_ког = c · τ_ког", f_base=font_main, f_sub=font_sub, anchor="mm")

    c.save(output_dir / "05a_temporal_coherence.png")


# ==============================================================================
# 5B. SPATIAL COHERENCE (Clean open interior for P_1, P_2, r_ког)
# ==============================================================================
def generate_05b_spatial_coherence(output_dir):
    W, H = CANVAS_W, 1460
    c = DiagramBuilder(W, H, "05b_spatial_coherence")
    d = c.draw

    sx, sy = 360, 720
    wx_scr = 2120
    cx_coh, cy_coh = 2170, 720
    r_coh = 350

    p1 = (cx_coh - 145, cy_coh - 110)
    p2 = (cx_coh + 95, cy_coh + 135)

    # Pass 2 coordinates precomputed so hatching/lines skip label areas cleanly!
    # Label zones (with generous clearance)
    skip_boxes = [
        (p1[0] - 165, p1[1] - 115, p1[0] + 60, p1[1] + 55),     # P_1
        (p2[0] + 20, p2[1] - 75, p2[0] + 205, p2[1] + 65),      # P_2
        (cx_coh + 95, cy_coh - 175, cx_coh + 325, cy_coh - 25), # r_ког
    ]

    # Pass 1: Geometry
    # Extended source oval
    c.engine.fill_oval(sx / SCALE, sy / SCALE, 26.0 / SCALE, 65.0 / SCALE, seed=c.child_rng("src_oval"))

    # Cone rays + optical axis
    draw_quick_hand_line(d, sx + 22, sy - 58, wx_scr - 60, 260, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
    draw_quick_hand_line(d, sx + 22, sy + 58, wx_scr - 60, 1180, width=STROKE_MIN, overshoot_start=0, overshoot_end=0)
    draw_living_dashed_line(d, sx, sy, cx_coh - r_coh, sy, width=STROKE_MIN)

    # Angle arc φ cleanly spanning from upper cone ray (-25.5°) to lower cone ray (+25.5°)
    draw_arrow_arc(d, sx, sy, 250, -25, 25, width=STROKE_MIN)
    draw_quick_hand_arrow(d, 745, 465, 610, 675, width=STROKE_MIN, arrow_len=36, overshoot_start=0)

    # Wavefront arc
    wf_pts = [(wx_scr - 60, 210), (wx_scr + 50, sy), (wx_scr - 60, 1230)]
    draw_fluid_curve(d, wf_pts, width=STROKE_MAIN)

    # Coherence circle + clean non-colliding horizontal dashes (masked around P_1, P_2, r_ког!)
    draw_hand_circle(d, cx_coh, cy_coh, r_coh, width=STROKE_MAIN)
    for hy in range(cy_coh - r_coh + 48, cy_coh + r_coh - 35, 54):
        h_half = math.sqrt(max(0.0, r_coh**2 - (hy - cy_coh)**2))
        x_l = cx_coh - h_half + 14
        x_r = cx_coh + h_half - 14
        if x_r > x_l + 40:
            draw_living_dashed_line(d, x_l, hy, x_r, hy, width=STROKE_MIN, dash=34, gap=24, skip_boxes=skip_boxes)

    # Radius arrow r_ког pointing cleanly steeper up-right (-65°) well clear of r_ког text
    ang_rad = math.radians(-68)
    rx_e = cx_coh + r_coh * math.cos(ang_rad)
    ry_e = cy_coh + r_coh * math.sin(ang_rad)
    draw_quick_hand_arrow(d, cx_coh, cy_coh, rx_e, ry_e, width=STROKE_MAIN, arrow_len=44, overshoot_start=0)

    # Points P_1, P_2
    draw_hand_circle(d, p1[0], p1[1], 15, fill=INK_COLOR)
    draw_hand_circle(d, p2[0], p2[1], 15, fill=INK_COLOR)

    # Pass 2: Labels
    c.place_text(sx, 495, "Источник", f_base=font_label, anchor="mm")
    c.place_text(780, 395, "φ", f_base=font_main, anchor="mm")
    c.place_text(p1[0] - 85, p1[1] - 35, "P_1", f_base=font_label, f_sub=font_sub_lbl, anchor="mm")
    c.place_text(p2[0] + 100, p2[1] - 5, "P_2", f_base=font_label, f_sub=font_sub_lbl, anchor="mm")
    c.place_text(cx_coh + 215, cy_coh - 105, "r_ког", f_base=font_label, f_sub=font_sub_lbl, anchor="mm")
    c.place_fraction_expr(860, 1275, ["r_ког ~", ("frac", "λ", "φ")], f_base=font_main, f_sub=font_sub, anchor="mm")

    c.save(output_dir / "05b_spatial_coherence.png")


def generate_all_illustrations(attempt_n=None):
    if attempt_n is None:
        attempt_n = 3
    output_dir = SETTINGS_DIR / "Conspect_IMG" / f"Conspect_IMG--attempt_{attempt_n}"
    output_dir.mkdir(parents=True, exist_ok=True)
    print(f"Generating proportional, collision-free monochrome illustrations into {output_dir}...")
    generate_01_interference_geometry(output_dir)
    generate_02a_fringes_and_intensity(output_dir)
    generate_02b_red_vs_violet_fringes(output_dir)
    generate_03a_young_scheme(output_dir)
    generate_03b_fresnel_biprism(output_dir)
    generate_03c_fresnel_bimirror(output_dir)
    generate_03d_lloyd_mirror(output_dir)
    generate_03e_billet_bilens(output_dir)
    generate_04a_thin_film_interference(output_dir)
    generate_04b_newtons_rings(output_dir)
    generate_05a_temporal_coherence(output_dir)
    generate_05b_spatial_coherence(output_dir)
    print("All 12 illustrations generated successfully.")


if __name__ == "__main__":
    generate_all_illustrations(attempt_n=3)
