import math
from pathlib import Path

from conspect_engine import HUMANIZE, HUMANIZE_LEVEL
from generate_illustrations import (
    CANVAS_W,
    INSERT_WIDTH_INCHES,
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
    font_title,
)


def _draw_hand_rect(builder, x1, y1, x2, y2, width=STROKE_MAIN, tag="rect"):
    lvl = builder.level
    d = builder.draw
    draw_quick_hand_line(d, x1, y1, x2, y1, width=width, rng=builder.child_rng(tag, "t"), level=lvl)
    draw_quick_hand_line(d, x2, y1, x2, y2, width=width, rng=builder.child_rng(tag, "r"), level=lvl)
    draw_quick_hand_line(d, x2, y2, x1, y2, width=width, rng=builder.child_rng(tag, "b"), level=lvl)
    draw_quick_hand_line(d, x1, y2, x1, y1, width=width, rng=builder.child_rng(tag, "l"), level=lvl)


def _draw_hatched_band(builder, x1, y1, x2, y2, step=22, tag="band"):
    lvl = builder.level
    d = builder.draw
    _draw_hand_rect(builder, x1, y1, x2, y2, width=STROKE_MAIN, tag=tag)
    y = y1 + step * 0.6
    idx = 0
    while y < y2 - 6:
        y_end = min(y2 - 4, y + (x2 - x1) * 0.9)
        draw_quick_hand_line(
            d, x1 + 4, y, x2 - 4, y_end, width=STROKE_MIN,
            overshoot_start=0, overshoot_end=0,
            rng=builder.child_rng(tag, "h", idx), level=lvl, kind="hatch",
        )
        y += step
        idx += 1


def generate_01_compton_experiment(out_dir: Path):
    H = 960
    b = DiagramBuilder(CANVAS_W, H, "01_compton_experiment")
    lvl = b.level
    d = b.draw

    # Title
    b.place_text(CANVAS_W // 2, 55, "Схема опыта Комптона", f_base=font_title, f_sub=font_sub, anchor="mt")

    # Source star on the left
    sx, sy = 420, 390
    for ang_deg in (0, 60, 120):
        rad = math.radians(ang_deg)
        dx = 36 * math.cos(rad)
        dy = 36 * math.sin(rad)
        draw_quick_hand_line(
            d, sx - dx, sy - dy, sx + dx, sy + dy,
            width=STROKE_MAIN, overshoot_start=0, overshoot_end=0,
            rng=b.child_rng("star", ang_deg), level=lvl,
        )
    b.place_text(420, 465, "источник", f_base=font_label, f_sub=font_sub_lbl, anchor="mt")
    b.place_text(420, 585, "рентген.", f_base=font_label, f_sub=font_sub_lbl, anchor="mt")
    b.place_text(420, 705, "излучения", f_base=font_label, f_sub=font_sub_lbl, anchor="mt")

    # Diaphragm D (vertical dashed line with gap)
    dx_pos = 1000
    draw_living_dashed_line(d, dx_pos, 220, dx_pos, 350, width=STROKE_MAIN, dash=36, gap=24, rng=b.child_rng("D_top"), level=lvl)
    draw_living_dashed_line(d, dx_pos, 430, dx_pos, 600, width=STROKE_MAIN, dash=36, gap=24, rng=b.child_rng("D_bot"), level=lvl)
    b.place_text(dx_pos + 35, 220, "D", f_base=font_main, f_sub=font_sub, anchor="lt")
    b.place_text(2180, 220, "D — фокус. диафр.", f_base=font_label, f_sub=font_sub_lbl, anchor="mt")

    # Incident ray: source -> D -> scattering target
    draw_quick_hand_arrow(d, sx + 45, sy, dx_pos - 25, sy, width=STROKE_MAIN, arrow_len=46, rng=b.child_rng("ray1"), level=lvl)
    draw_quick_hand_arrow(d, dx_pos - 25, sy, 1360, sy, width=STROKE_MAIN, arrow_len=46, rng=b.child_rng("ray2"), level=lvl)
    b.place_text(1150, 325, "λ", f_base=font_main, f_sub=font_sub, anchor="mb")

    # Scattering target box
    tx1, ty1, tx2, ty2 = 1360, 335, 1570, 445
    _draw_hand_rect(b, tx1, ty1, tx2, ty2, width=STROKE_MAIN, tag="target")
    draw_living_dashed_line(d, tx1 + 15, sy, tx2 - 15, sy, width=STROKE_MIN, dash=26, gap=20, rng=b.child_rng("target_mid"), level=lvl)
    b.place_text(1495, 470, "рассеив.", f_base=font_label, f_sub=font_sub_lbl, anchor="rt")
    b.place_text(1495, 615, "вещ-во", f_base=font_label, f_sub=font_sub_lbl, anchor="rt")

    # Straight unscattered ray continuing right
    draw_quick_hand_arrow(d, tx2, sy, 2320, sy, width=STROKE_MAIN, arrow_len=48, rng=b.child_rng("ray_straight"), level=lvl)

    # Scattered ray going down-right at angle theta
    ang_rad = math.radians(34)
    sc_x1, sc_y1 = tx2 - 20, sy + 10
    sc_x2, sc_y2 = 2030, 725
    draw_quick_hand_arrow(d, sc_x1, sc_y1, sc_x2, sc_y2, width=STROKE_MAIN, arrow_len=48, rng=b.child_rng("ray_scat"), level=lvl)

    # Angle arc theta
    draw_arrow_arc(d, sc_x1, sc_y1 - 10, 270, 0, 34, width=STROKE_MIN, rng=b.child_rng("theta_arc"), level=lvl)
    b.place_text(1865, 475, "θ", f_base=font_main, f_sub=font_sub, anchor="lm")
    b.place_text(2030, 595, "λ'", f_base=font_main, f_sub=font_sub, anchor="lb")

    # Spectrograph box
    sx1, sy1, sx2, sy2 = 2030, 685, 2410, 795
    _draw_hand_rect(b, sx1, sy1, sx2, sy2, width=STROKE_MAIN, tag="spec")
    b.place_text((sx1 + sx2) // 2, 815, "спектрограф", f_base=font_label, f_sub=font_sub_lbl, anchor="mt")

    b.save(out_dir / "01_compton_experiment.png")


def generate_02_compton_momentum(out_dir: Path):
    H = 960
    b = DiagramBuilder(CANVAS_W, H, "02_compton_momentum")
    lvl = b.level
    d = b.draw

    b.place_text(CANVAS_W // 2, 48, "Импульсы при эффекте Комптона", f_base=font_title, f_sub=font_sub, anchor="mt")

    # Origin on left-center
    ox, oy = 560, 580
    # Incident photon momentum h/lambda (horizontal)
    p0_x, p0_y = 1480, oy
    # Scattered photon momentum h/lambda' (up-right)
    p1_x, p1_y = 1020, 315
    # Electron recoil momentum p = p0 - p1
    pe_x = ox + (p0_x - p1_x)
    pe_y = oy + (p0_y - p1_y)

    # Vectors
    draw_quick_hand_arrow(d, ox, oy, p0_x, p0_y, width=STROKE_BOLD, arrow_len=52, rng=b.child_rng("vec_p0"), level=lvl)
    draw_quick_hand_arrow(d, ox, oy, p1_x, p1_y, width=STROKE_BOLD, arrow_len=52, rng=b.child_rng("vec_p1"), level=lvl)
    draw_quick_hand_arrow(d, ox, oy, pe_x, pe_y, width=STROKE_BOLD, arrow_len=52, rng=b.child_rng("vec_pe"), level=lvl)

    # Dashed parallelogram completion
    draw_living_dashed_line(d, p1_x, p1_y, p0_x, p0_y, width=STROKE_MIN, dash=34, gap=24, rng=b.child_rng("dash1"), level=lvl)
    draw_living_dashed_line(d, pe_x, pe_y, p0_x, p0_y, width=STROKE_MIN, dash=34, gap=24, rng=b.child_rng("dash2"), level=lvl)

    # Angle arc theta
    draw_arrow_arc(d, ox, oy, 260, -30, 0, width=STROKE_MIN, rng=b.child_rng("theta"), level=lvl)
    b.place_text(ox + 340, oy - 75, "θ", f_base=font_main, f_sub=font_sub, anchor="lm")

    # Fraction labels for vectors
    b.place_fraction_expr(p0_x + 35, p0_y, [("frac", "h", "λ")], f_base=font_main, f_sub=font_sub, anchor="lm")
    b.place_fraction_expr(1250, 315, [("frac", "h", "λ'")], f_base=font_main, f_sub=font_sub, anchor="lm")
    b.place_text(pe_x + 35, pe_y + 15, "p", f_base=font_main, f_sub=font_sub, anchor="lt")

    # Right side: summary of conservation laws
    rx = 1780
    b.place_text(rx, 240, "ЗСИ:", f_base=font_main, f_sub=font_sub, anchor="lt")
    b.place_text(rx, 365, "p_ф = p_ф' + p", f_base=font_main, f_sub=font_sub, anchor="lt")
    b.place_text(rx, 495+45, "(теорема cos)", f_base=font_label, f_sub=font_sub_lbl, anchor="lt")

    b.save(out_dir / "02_compton_momentum.png")


def generate_03a_thomson_atom(out_dir: Path):
    H = 740
    b = DiagramBuilder(CANVAS_W, H, "03a_thomson_atom")
    lvl = b.level
    d = b.draw

    cx1, cy1, r1 = CANVAS_W // 2, 430, 215
    b.place_text(cx1, 55, "Модель Томсона", f_base=font_title, f_sub=font_sub, anchor="mt")
    draw_hand_circle(d, cx1, cy1, r1, width=STROKE_BOLD, rng=b.child_rng("thomson_c"), level=lvl)
    draw_quick_hand_line(d, cx1 - r1, cy1, cx1 + r1, cy1, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0, rng=b.child_rng("th_h"), level=lvl)
    draw_quick_hand_line(d, cx1, cy1 - r1, cx1, cy1 + r1, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0, rng=b.child_rng("th_v"), level=lvl)
    b.place_text(cx1 - 92, cy1 - 92, "e^-", f_base=font_main, f_sub=font_sub, anchor="mm")
    b.place_text(cx1 + 92, cy1 - 92, "e^-", f_base=font_main, f_sub=font_sub, anchor="mm")
    b.place_text(cx1 - 92, cy1 + 92, "e^-", f_base=font_main, f_sub=font_sub, anchor="mm")
    b.place_text(cx1 + 92, cy1 + 92, "e^-", f_base=font_main, f_sub=font_sub, anchor="mm")

    b.save(out_dir / "03a_thomson_atom.png")


def generate_03b_rutherford_atom(out_dir: Path):
    H = 890
    b = DiagramBuilder(CANVAS_W, H, "03b_rutherford_atom")
    lvl = b.level
    d = b.draw

    cx2, cy2 = CANVAS_W // 2, 425
    b.place_text(cx2, 45, "Модель Резерфорда", f_base=font_title, f_sub=font_sub, anchor="mt")
    draw_hand_circle(d, cx2, cy2, 44, width=STROKE_BOLD, rng=b.child_rng("nuc"), level=lvl)
    b.place_text(cx2, cy2, "+", f_base=font_main, f_sub=font_sub, anchor="mm")

    draw_hand_circle(d, cx2, cy2, 140, width=STROKE_MIN, rng=b.child_rng("orb1"), level=lvl)
    draw_hand_circle(d, cx2, cy2, 225, width=STROKE_MIN, rng=b.child_rng("orb2"), level=lvl)

    e1x, e1y = cx2 + int(225 * math.cos(math.radians(-30))), cy2 + int(225 * math.sin(math.radians(-30)))
    e2x, e2y = cx2 + int(225 * math.cos(math.radians(150))), cy2 + int(225 * math.sin(math.radians(150)))
    draw_hand_circle(d, e1x, e1y, 24, width=STROKE_MAIN, fill=(255, 255, 255, 0), rng=b.child_rng("e1"), level=lvl)
    draw_hand_circle(d, e2x, e2y, 24, width=STROKE_MAIN, fill=(255, 255, 255, 0), rng=b.child_rng("e2"), level=lvl)
    b.place_text(e1x + 58, e1y - 22, "e^-", f_base=font_label, f_sub=font_sub_lbl, anchor="lm")
    b.place_text(e2x - 58, e2y + 22, "e^-", f_base=font_label, f_sub=font_sub_lbl, anchor="rm")
    b.place_text(cx2, 855, "d_я ~ 10^-15 — 10^-14 м;  d_а ~ 10^-10 м", f_base=font_label, f_sub=font_sub_lbl, anchor="mb")

    b.save(out_dir / "03b_rutherford_atom.png")


def generate_04_line_spectrum(out_dir: Path):
    H = 460
    b = DiagramBuilder(CANVAS_W, H, "04_line_spectrum")

    b.place_text(CANVAS_W // 2, 38, "Линейчатый спектр испускания", f_base=font_title, f_sub=font_sub, anchor="mt")

    rx1, ry1, rx2, ry2 = 580, 200, 2220, 325
    _draw_hand_rect(b, rx1, ry1, rx2, ry2, width=STROKE_BOLD, tag="spec_strip")

    # Three distinct spectral lines with varying monochrome hatch density
    _draw_hatched_band(b, 830, ry1, 915, ry2, step=16, tag="line_k")
    b.place_text(872, ry2 + 18, "К", f_base=font_main, f_sub=font_sub, anchor="mt")

    _draw_hatched_band(b, 1460, ry1, 1525, ry2, step=22, tag="line_zh")
    b.place_text(1492, ry2 + 18, "Ж", f_base=font_main, f_sub=font_sub, anchor="mt")

    _draw_hatched_band(b, 1930, ry1, 1995, ry2, step=28, tag="line_z")
    b.place_text(1962, ry2 + 18, "З", f_base=font_main, f_sub=font_sub, anchor="mt")

    b.save(out_dir / "04_line_spectrum.png")


def generate_05_franck_hertz_setup(out_dir: Path):
    H = 890
    b = DiagramBuilder(CANVAS_W, H, "05_franck_hertz_setup")
    lvl = b.level
    d = b.draw

    b.place_text(CANVAS_W // 2, 35, "Схема опыта Франка — Герца", f_base=font_title, f_sub=font_sub, anchor="mt")

    # Main tube rectangle
    tx1, ty1, tx2, ty2 = 340, 320, 1620, 635
    _draw_hand_rect(b, tx1, ty1, tx2, ty2, width=STROKE_BOLD, tag="tube")

    # Heater + Cathode on left
    draw_quick_hand_line(d, 180, 440, 465, 440, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0, rng=b.child_rng("h1"), level=lvl)
    draw_quick_hand_line(d, 180, 520, 465, 520, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0, rng=b.child_rng("h2"), level=lvl)
    draw_quick_hand_line(d, 465, 440, 545, 480, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0, rng=b.child_rng("h3"), level=lvl)
    draw_quick_hand_line(d, 465, 520, 545, 480, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0, rng=b.child_rng("h4"), level=lvl)
    # Cathode plate
    kx = 580
    draw_quick_hand_line(d, kx, 360, kx, 595, width=STROKE_BOLD, rng=b.child_rng("cathode"), level=lvl)
    b.place_text(kx, 185, "Катод", f_base=font_label, f_sub=font_sub_lbl, anchor="mt")

    # Grid 1 (between region 1 and 2)
    g1x = 870
    draw_living_dashed_line(d, g1x, ty1 + 15, g1x, ty2 - 15, width=STROKE_MAIN, dash=30, gap=22, rng=b.child_rng("g1"), level=lvl)
    b.place_text(g1x, 660, "Сетка", f_base=font_label, f_sub=font_sub_lbl, anchor="mt")

    # Grid 2 (between region 2 and 3)
    g2x = 1310
    draw_living_dashed_line(d, g2x, ty1 + 15, g2x, ty2 - 15, width=STROKE_MAIN, dash=30, gap=22, rng=b.child_rng("g2"), level=lvl)
    b.place_text(g2x, 660, "Сетка", f_base=font_label, f_sub=font_sub_lbl, anchor="mt")

    # Anode plate
    ax = 1500
    draw_quick_hand_line(d, ax, 360, ax, 595, width=STROKE_BOLD, rng=b.child_rng("anode"), level=lvl)
    b.place_text(ax, 185, "Анод", f_base=font_label, f_sub=font_sub_lbl, anchor="mt")

    # Region labels 1, 2, 3
    b.place_text(725, 565, "1", f_base=font_main, f_sub=font_sub, anchor="mb")
    b.place_text(1090, 565, "2", f_base=font_main, f_sub=font_sub, anchor="mb")
    b.place_text(1405, 565, "3", f_base=font_main, f_sub=font_sub, anchor="mb")

    # External circuit from Anode to Galvanometer G to ground
    gx, gy = 1790, 635
    draw_quick_hand_line(d, ax, 480, gx, 480, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0, rng=b.child_rng("w1"), level=lvl)
    draw_quick_hand_line(d, gx, 480, gx, gy - 92, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0, rng=b.child_rng("w2"), level=lvl)
    draw_hand_circle(d, gx, gy, 92, width=STROKE_BOLD, rng=b.child_rng("galv"), level=lvl)
    b.place_text(gx, gy, "G", f_base=font_main, f_sub=font_sub, anchor="mm")
    b.place_text(gx + 110, gy, "гальванометр", f_base=font_label, f_sub=font_sub_lbl, anchor="lm")

    # Ground wire below G
    draw_quick_hand_line(d, gx, gy + 92, gx, 805, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0, rng=b.child_rng("w3"), level=lvl)
    draw_quick_hand_line(d, gx - 55, 805, gx + 55, 805, width=STROKE_BOLD, overshoot_start=0, overshoot_end=0, rng=b.child_rng("gnd1"), level=lvl)
    draw_quick_hand_line(d, gx - 32, 835, gx + 32, 835, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0, rng=b.child_rng("gnd2"), level=lvl)

    b.save(out_dir / "05_franck_hertz_setup.png")


def generate_06_franck_hertz_curve(out_dir: Path):
    H = 950
    b = DiagramBuilder(CANVAS_W, H, "06_franck_hertz_curve")
    lvl = b.level
    d = b.draw

    b.place_text(CANVAS_W // 2, 45, "Вольт-амперная характеристика I(φ)", f_base=font_title, f_sub=font_sub, anchor="mt")

    ox, oy = 560, 790
    x_end, y_top = 2280, 235

    # Axes
    draw_quick_hand_arrow(d, ox, oy, ox, y_top, width=STROKE_BOLD, arrow_len=48, rng=b.child_rng("y_ax"), level=lvl)
    draw_quick_hand_arrow(d, ox, oy, x_end, oy, width=STROKE_BOLD, arrow_len=48, rng=b.child_rng("x_ax"), level=lvl)
    b.place_text(ox - 55, y_top + 55, "I", f_base=font_main, f_sub=font_sub, anchor="rm")
    b.place_text(x_end + 35, oy, "φ, В", f_base=font_main, f_sub=font_sub, anchor="lm")

    # Scale: 15 V -> 1440 px => 96 px/V
    px_per_v = 96.0
    for v_tick in (5, 10, 15):
        tx = ox + v_tick * px_per_v
        draw_quick_hand_line(d, tx, oy - 16, tx, oy + 16, width=STROKE_MAIN, overshoot_start=0, overshoot_end=0, rng=b.child_rng("tick", v_tick), level=lvl)
        b.place_text(tx, oy + 32, str(v_tick), f_base=font_label, f_sub=font_sub_lbl, anchor="mt")

    # Franck-Hertz curve peaks at 4.86, 9.72, 14.58 V
    pts_v = [
        (0.0, 0),
        (1.6, 50),
        (3.4, 140),
        (4.86, 220),
        (5.7, 115),
        (6.6, 85),
        (8.1, 185),
        (9.72, 300),
        (10.6, 185),
        (11.6, 155),
        (13.1, 275),
        (14.58, 405),
        (15.3, 335),
    ]
    curve_pts = [(ox + v * px_per_v, oy - h) for v, h in pts_v]
    draw_fluid_curve(d, curve_pts, width=STROKE_BOLD, rng=b.child_rng("fh_curve"), level=lvl)

    # Vertical dashed lines at peaks + 4,86 interval markers
    p1x = ox + 4.86 * px_per_v
    p2x = ox + 9.72 * px_per_v
    p3x = ox + 14.58 * px_per_v
    draw_living_dashed_line(d, p1x, oy - 220, p1x, oy - 310, width=STROKE_MIN, dash=24, gap=18, rng=b.child_rng("p1d"), level=lvl)
    draw_living_dashed_line(d, p2x, oy - 300, p2x, oy - 390, width=STROKE_MIN, dash=24, gap=18, rng=b.child_rng("p2d"), level=lvl)
    draw_living_dashed_line(d, p3x, oy - 405, p3x, oy - 480, width=STROKE_MIN, dash=24, gap=18, rng=b.child_rng("p3d"), level=lvl)

    # Interval arrows labeled 4,86
    draw_quick_hand_arrow(d, p1x, oy - 285, ox, oy - 285, width=STROKE_MIN, arrow_len=32, rng=b.child_rng("int1"), level=lvl)
    b.place_text((ox + p1x) / 2, oy - 305, "4,86", f_base=font_label, f_sub=font_sub_lbl, anchor="mb")

    draw_quick_hand_arrow(d, p2x, oy - 365, p1x, oy - 365, width=STROKE_MIN, arrow_len=32, rng=b.child_rng("int2"), level=lvl)
    b.place_text((p1x + p2x) / 2, oy - 385, "4,86", f_base=font_label, f_sub=font_sub_lbl, anchor="mb")

    draw_quick_hand_arrow(d, p3x, oy - 455, p2x, oy - 455, width=STROKE_MIN, arrow_len=32, rng=b.child_rng("int3"), level=lvl)
    b.place_text((p2x + p3x) / 2, oy - 475, "4,86", f_base=font_label, f_sub=font_sub_lbl, anchor="mb")

    b.save(out_dir / "06_franck_hertz_curve.png")


def generate_quantum_illustrations(attempt_n=5):
    out_dir = Path(__file__).resolve().parent.parent / "Conspect_IMG" / f"Conspect_IMG--attempt_{attempt_n}"
    out_dir.mkdir(parents=True, exist_ok=True)
    generate_01_compton_experiment(out_dir)
    generate_02_compton_momentum(out_dir)
    generate_03a_thomson_atom(out_dir)
    generate_03b_rutherford_atom(out_dir)
    generate_04_line_spectrum(out_dir)
    generate_05_franck_hertz_setup(out_dir)
    generate_06_franck_hertz_curve(out_dir)
    print(f"Generated 7 quantum physics illustrations in {out_dir}")


if __name__ == "__main__":
    generate_quantum_illustrations(5)
