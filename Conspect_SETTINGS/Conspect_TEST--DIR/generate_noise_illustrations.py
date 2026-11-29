import math
import random
from pathlib import Path
from PIL import Image

from conspect_engine import (
    HUMANIZE,
    HUMANIZE_LEVEL,
    enforce_monochrome_black,
    make_seed,
)
from generate_illustrations import (
    CANVAS_W,
    DiagramBuilder,
    FONT_PATH,
    INK_COLOR,
    _render_math_text_img,
    draw_fluid_curve,
    draw_hand_circle,
    draw_living_dashed_line,
    draw_quick_hand_line,
    font_label,
    font_main,
    font_sub,
    font_sub_lbl,
    font_title,
)
from PIL import Image, ImageFont
from stroke_engine import SCALE, STROKE_BOLD, STROKE_MAIN, STROKE_MIN

font_body_diag = ImageFont.truetype(str(FONT_PATH), 264)
font_body_sub_diag = ImageFont.truetype(str(FONT_PATH), 192)
font_tick_diag = ImageFont.truetype(str(FONT_PATH), 196)
STROKE_HEAVY = 21


def _place_rotated_text(builder: DiagramBuilder, x: float, y: float, text: str, angle_deg: float = 90.0,
                        f_base=font_label, f_sub=font_sub_lbl, anchor: str = "mm", seed_tag=None):
    lvl = builder.level
    lbl_on = builder.engine.is_enabled("labels")
    lbl_rng = builder.child_rng("rot_txt", len(builder.text_boxes), text, seed_tag)
    txt_img, _ = _render_math_text_img(text, f_base, f_sub, rng=lbl_rng, level=lvl, lbl_enabled=lbl_on)
    rot = txt_img.rotate(angle_deg, resample=Image.Resampling.BICUBIC, expand=True)
    rot = enforce_monochrome_black(rot)
    bb = rot.getbbox()
    if bb:
        rot = rot.crop(bb)

    if lvl > 0 and lbl_on:
        dx = lbl_rng.uniform(-0.6, 0.6) * SCALE * lvl
        dy = lbl_rng.uniform(-0.6, 0.6) * SCALE * lvl
    else:
        dx = dy = 0.0

    tw, th = rot.size
    px = builder._anchor_x(x + dx, tw, anchor)
    py = builder._anchor_y(y + dy, th, anchor)
    builder.text_img.alpha_composite(rot, (px, py))
    box = (px, py, px + tw, py + th)
    builder.text_boxes.append((text, box))
    return box


def generate_01_sound_pressure_levels(out_dir: Path):
    """Photo 3: 5 frequency-level rows grouped by hand-drawn curly brace '}' -> L_1."""
    H = 920
    b = DiagramBuilder(CANVAS_W, H, "01_sound_pressure_levels")
    d = b.draw
    lvl = b.level

    rows = [
        ("63 Гц", "63", 130),
        ("125 Гц", "65", 295),
        ("250 Гц", "64", 460),
        ("500 Гц", "57", 625),
        ("1 кГц", "54", 790),
    ]

    for freq, val, ry in rows:
        b.place_text(210, ry, freq, f_base=font_body_diag, f_sub=font_body_sub_diag, anchor="lm")
        draw_quick_hand_line(
            d, 850, ry + 8, 920, ry + 8,
            width=STROKE_BOLD, overshoot_start=0, overshoot_end=0,
            rng=b.child_rng("dash", freq), level=lvl,
        )
        b.place_text(995, ry, val, f_base=font_body_diag, f_sub=font_body_sub_diag, anchor="lm")

    # Hand-drawn curly brace '}' spanning all 5 rows
    bx0 = 1295
    bx_mid = 1355
    bx_tip = 1425
    top_y = 85
    mid_y = 460
    bot_y = 835

    upper_brace = [
        (bx0, top_y),
        (bx_mid + 12, top_y + 28),
        (bx_mid, (top_y + mid_y) / 2.0),
        (bx_mid - 6, mid_y - 60),
        (bx_tip, mid_y),
    ]
    lower_brace = [
        (bx_tip, mid_y),
        (bx_mid - 4, mid_y + 60),
        (bx_mid + 2, (mid_y + bot_y) / 2.0),
        (bx_mid + 10, bot_y - 28),
        (bx0 - 4, bot_y),
    ]
    draw_fluid_curve(d, upper_brace, width=STROKE_BOLD, rng=b.child_rng("brace_up"), level=lvl)
    draw_fluid_curve(d, lower_brace, width=STROKE_BOLD, rng=b.child_rng("brace_lo"), level=lvl)

    b.place_text(1525, mid_y, "L_1", f_base=font_body_diag, f_sub=font_body_sub_diag, anchor="lm")
    b.save(out_dir / "01_sound_pressure_levels.png")


def generate_02_screen_attenuation(out_dir: Path):
    """Photo 4 (top): Снижение уровня звукового давления ΔL_экр (дБ)."""
    H = 1480
    b = DiagramBuilder(CANVAS_W, H, "02_screen_attenuation")
    d = b.draw
    lvl = b.level

    # 2-line centered title
    b.place_text(CANVAS_W // 2, 16, "Снижение уровня звукового", f_base=font_title, f_sub=font_sub, anchor="mt")
    b.place_text(CANVAS_W // 2, 178, "давления ΔL_экр (дБ)", f_base=font_title, f_sub=font_sub, anchor="mt")

    ox, oy = 480, 965
    y_axis_top = 340
    x_axis_end = 2290

    # Pass 1: Axes
    draw_quick_hand_line(d, ox, y_axis_top, ox, oy + 65, width=STROKE_HEAVY, overshoot_start=0, overshoot_end=0, rng=b.child_rng("y_ax"), level=lvl, kind="axis")
    draw_quick_hand_line(d, ox - 135, oy, x_axis_end, oy, width=STROKE_HEAVY, overshoot_start=0, overshoot_end=0, rng=b.child_rng("x_ax"), level=lvl, kind="axis")

    # Ray for shadow angle θ ≈ 6-7°
    ray_p0 = (ox, oy - 22)
    ray_p1 = (2245, 430)
    draw_quick_hand_line(d, ray_p0[0], ray_p0[1], ray_p1[0], ray_p1[1], width=STROKE_HEAVY, overshoot_start=0, overshoot_end=0, rng=b.child_rng("ray"), level=lvl, kind="ray")

    def _ray_y(x_val):
        t = (x_val - ray_p0[0]) / float(ray_p1[0] - ray_p0[0])
        return ray_p0[1] + t * (ray_p1[1] - ray_p0[1])

    # 5 points matching Photo 4: (x_pos, x_label, y_label)
    pts = [
        (615, "0,3", "4,2"),
        (780, "0,59", "4,5"),
        (960, "1,18", "5"),
        (1290, "2,2", "6,6"),
        (1830, "4,7", "8,43"),
    ]

    for xp, x_lbl, _ in pts:
        yp = _ray_y(xp)
        # Vertical dashed line down to X-axis + tick
        draw_living_dashed_line(d, xp, yp, xp, oy, width=STROKE_BOLD, dash=26, gap=20, rng=b.child_rng("vd", x_lbl), level=lvl)
        draw_quick_hand_line(d, xp, oy - 16, xp, oy + 16, width=STROKE_BOLD, overshoot_start=0, overshoot_end=0, rng=b.child_rng("xt", x_lbl), level=lvl)
        # Horizontal dashed line left to Y-axis + tick
        draw_living_dashed_line(d, xp, yp, ox, yp, width=STROKE_BOLD, dash=30, gap=24, rng=b.child_rng("hd", x_lbl), level=lvl)
        draw_quick_hand_line(d, ox - 16, yp, ox + 16, yp, width=STROKE_BOLD, overshoot_start=0, overshoot_end=0, rng=b.child_rng("yt", x_lbl), level=lvl)

    # Y-axis value labels (aligned along left of Y-axis with clean vertical clearance)
    b.place_text(ox - 45, oy + 72, "4,2", f_base=font_tick_diag, f_sub=font_sub_lbl, anchor="rm")
    b.place_text(ox - 45, 905, "4,5", f_base=font_tick_diag, f_sub=font_sub_lbl, anchor="rm")
    b.place_text(ox - 45, 780, "5", f_base=font_tick_diag, f_sub=font_sub_lbl, anchor="rm")
    b.place_text(ox - 45, 655, "6,6", f_base=font_tick_diag, f_sub=font_sub_lbl, anchor="rm")
    b.place_text(ox - 45, 520, "8,43", f_base=font_tick_diag, f_sub=font_sub_lbl, anchor="rm")
    b.place_text(ox - 45, 385, "10", f_base=font_tick_diag, f_sub=font_sub_lbl, anchor="rm")

    # Rotated X-axis tick labels
    for xp, x_lbl, _ in pts:
        _place_rotated_text(b, xp, oy + 26, x_lbl, angle_deg=78.0, f_base=font_tick_diag, f_sub=font_sub_lbl, anchor="mt", seed_tag=x_lbl)

    # Right-side shadow angle dots & labels (0°, 2°, 4°, 6°, 7°)
    angle_marks = [
        ("0°", oy - 20),
        ("2°", 815),
        ("4°", 675),
        ("6°", 530),
        ("7°", 390),
    ]
    dot_x = 2315
    for a_lbl, ay in angle_marks:
        draw_hand_circle(d, dot_x, ay, 12, width=STROKE_MAIN, fill=INK_COLOR, rng=b.child_rng("adot", a_lbl), level=lvl)
        b.place_text(dot_x + 32, ay, a_lbl, f_base=font_tick_diag, f_sub=font_sub_lbl, anchor="lm")

    _place_rotated_text(b, 2655, 660, "угол звуковой тени", angle_deg=90.0, f_base=font_tick_diag, f_sub=font_sub_lbl, anchor="mm", seed_tag="theta_lbl")

    # Bottom X-axis title (2 lines)
    b.place_text(CANVAS_W // 2, 1148, "эффективная высота барьера", f_base=font_label, f_sub=font_sub_lbl, anchor="mt")
    b.place_text(CANVAS_W // 2, 1295, "в длинах волн (h_эфф / λ)", f_base=font_label, f_sub=font_sub_lbl, anchor="mt")

    b.save(out_dir / "02_screen_attenuation.png")


def generate_03_noise_spectrum(out_dir: Path):
    """Photo 4 (bottom): Спектр шума L(f)."""
    H = 1280
    b = DiagramBuilder(CANVAS_W, H, "03_noise_spectrum")
    d = b.draw
    lvl = b.level

    # Title with handwritten underline
    b.place_text(CANVAS_W // 2, 18, "Спектр шума", f_base=font_title, f_sub=font_sub, anchor="mt")
    draw_quick_hand_line(d, 1345, 182, 1745, 178, width=STROKE_BOLD, overshoot_start=0, overshoot_end=0, rng=b.child_rng("title_ul"), level=lvl)

    ox, oy = 460, 895
    y_top = 210
    x_end = 2520

    # Axes
    draw_quick_hand_line(d, ox, y_top, ox, oy + 65, width=STROKE_HEAVY, overshoot_start=0, overshoot_end=0, rng=b.child_rng("y_ax"), level=lvl, kind="axis")
    draw_quick_hand_line(d, ox - 135, oy, x_end, oy, width=STROKE_HEAVY, overshoot_start=0, overshoot_end=0, rng=b.child_rng("x_ax"), level=lvl, kind="axis")

    # Y-axis rotated label + tick numbers (20, 40, 50)
    _place_rotated_text(b, 145, 550, "L (дБ)", angle_deg=90.0, f_base=font_label, f_sub=font_sub_lbl, anchor="mm", seed_tag="y_lbl")

    px_per_db = 11.2
    for db_val in (20, 40, 50):
        yy = oy - db_val * px_per_db
        draw_quick_hand_line(d, ox - 16, yy, ox + 16, yy, width=STROKE_BOLD, overshoot_start=0, overshoot_end=0, rng=b.child_rng("ytick", db_val), level=lvl)
        b.place_text(ox - 40, yy, str(db_val), f_base=font_tick_diag, f_sub=font_sub_lbl, anchor="rm")

    # X-axis ticks (63, 125, 200, 250, 400, 500, 600, 800, 1000)
    xticks = [
        (600, "63"),
        (785, "125"),
        (985, "200"),
        (1175, "250"),
        (1425, "400"),
        (1635, "500"),
        (1845, "600"),
        (2125, "800"),
        (2415, "1000"),
    ]
    for xt, x_lbl in xticks:
        draw_quick_hand_line(d, xt, oy - 16, xt, oy + 16, width=STROKE_BOLD, overshoot_start=0, overshoot_end=0, rng=b.child_rng("xt", x_lbl), level=lvl)
        _place_rotated_text(b, xt, oy + 26, x_lbl, angle_deg=30.0, f_base=font_tick_diag, f_sub=font_sub_lbl, anchor="mt", seed_tag=x_lbl)

    # Data points from Photo 4: (x_px, L_dB)
    data_pts = [
        (600, 41.0, "63"),
        (785, 46.8, "125"),
        (1175, 43.3, "250"),
        (1635, 33.5, "500"),
        (2415, 27.5, "1000"),
    ]
    curve_xy = [(px, oy - db * px_per_db) for px, db, _ in data_pts]

    # Intermediate Catmull-Rom guide points for authentic smooth tail
    smooth_pts = [
        curve_xy[0],
        curve_xy[1],
        (985, oy - 45.4 * px_per_db),
        curve_xy[2],
        curve_xy[3],
        (2020, oy - 29.5 * px_per_db),
        curve_xy[4],
    ]
    draw_fluid_curve(d, smooth_pts, width=STROKE_HEAVY, rng=b.child_rng("spec_curve"), level=lvl)

    # Horizontal dashed lines across chart + vertical dashed drops + black dots
    for (px, py), (_, _, tag) in zip(curve_xy, data_pts):
        draw_living_dashed_line(d, ox, py, x_end - 25, py, width=STROKE_MAIN, dash=32, gap=24, rng=b.child_rng("hspec", tag), level=lvl)
        draw_living_dashed_line(d, px, py, px, oy, width=STROKE_MAIN, dash=26, gap=20, rng=b.child_rng("vspec", tag), level=lvl)
        draw_hand_circle(d, px, py, 14, width=STROKE_MAIN, fill=INK_COLOR, rng=b.child_rng("dot", tag), level=lvl)

    # Bottom X-axis title
    b.place_text(CANVAS_W // 2, oy + 205, "f (Гц)", f_base=font_label, f_sub=font_sub_lbl, anchor="mt")

    b.save(out_dir / "03_noise_spectrum.png")


def generate_noise_illustrations(attempt_n=10):
    out_dir = Path(__file__).resolve().parent.parent / "Conspect_IMG" / f"Conspect_IMG--attempt_{attempt_n}"
    out_dir.mkdir(parents=True, exist_ok=True)
    generate_01_sound_pressure_levels(out_dir)
    generate_02_screen_attenuation(out_dir)
    generate_03_noise_spectrum(out_dir)
    print(f"Generated 3 noise illustrations in {out_dir}")


if __name__ == "__main__":
    generate_noise_illustrations(10)
