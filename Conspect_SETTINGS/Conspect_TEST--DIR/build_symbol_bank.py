import json
import math
import sys
from pathlib import Path
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stroke_engine import StrokeEngine, enforce_monochrome_black, make_seed

SETTINGS_DIR = Path("../..").resolve() / "Conspect_SETTINGS" if Path(".").resolve().name == "Conspect_TEST--DIR" else Path("Conspect_SETTINGS").resolve()
FONT_PATH = SETTINGS_DIR / "Conspect_FONT" / "BOCHKAS.ttf"
BANK_DIR = SETTINGS_DIR / "Conspect_SYMBOL_BANK"
BANK_DIR.mkdir(parents=True, exist_ok=True)

# 1. Audit font
font = TTFont(str(FONT_PATH))
cmap = font.getBestCmap()

audit_data = {
    "total_glyphs": len(cmap),
    "characters": {f"U+{cp:04X}": {"char": chr(cp), "ord": cp, "name": name} for cp, name in sorted(cmap.items())},
    "supported_chars_set": [chr(cp) for cp in cmap.keys()]
}

audit_file = BANK_DIR / "bochkas_glyph_audit.json"
with open(audit_file, "w", encoding="utf-8") as f:
    json.dump(audit_data, f, ensure_ascii=False, indent=2)

print(f"Font audit saved: {len(cmap)} glyphs mapped.")

# High-resolution pen constants (600 DPI aesthetic)
INK_COLOR = (12, 12, 12, 255)

def create_fraction_bar(length_px, filename):
    # Render at high resolution on large canvas, then tightly crop
    height = 60
    img = Image.new("RGBA", (length_px + 40, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    
    y = height // 2
    points = []
    num_pts = max(12, length_px // 20)
    for i in range(num_pts):
        x = 20 + i * (length_px) / (num_pts - 1)
        # Subtle hand tremor
        wobble = 0.8 * math.sin(i * 0.9) + 0.4 * math.cos(i * 1.7)
        points.append((x, y + wobble))
        
    for i in range(len(points) - 1):
        draw.line([points[i], points[i+1]], fill=INK_COLOR, width=6)
        r = 3
        draw.ellipse([points[i][0]-r, points[i][1]-r, points[i][0]+r, points[i][1]+r], fill=INK_COLOR)
        
    # Auto-crop strictly to bounding box (removes 100% of left/right/top/bottom padding)
    bbox = img.getbbox()
    cropped = img.crop(bbox)
    
    out_path = BANK_DIR / filename
    cropped.save(str(out_path))
    print(f"Created cropped high-res fraction bar: {out_path} ({cropped.size})")

# Fraction bars
create_fraction_bar(160, "fraction_bar_short.png")      # for dn/dλ, 1/λ⁴
create_fraction_bar(280, "fraction_bar_medium.png")     # for B/λ²
create_fraction_bar(480, "fraction_bar_long.png")       # for k / (d · cos φ)
create_fraction_bar(720, "fraction_bar_xlong.png")      # for long multi-term expressions

# Brackets (left & right tall parentheses)
def create_brackets():
    h = 240
    w = 60
    
    # Left bracket
    img_l = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw_l = ImageDraw.Draw(img_l)
    pts_l = []
    for step in range(30):
        t = step / 29.0
        # arc bulging to the left
        y = 20 + t * (h - 40)
        x = 42 - 24 * math.sin(t * math.pi)
        pts_l.append((x, y))
    for i in range(len(pts_l) - 1):
        draw_l.line([pts_l[i], pts_l[i+1]], fill=INK_COLOR, width=6)
    cropped_l = img_l.crop(img_l.getbbox())
    cropped_l.save(str(BANK_DIR / "bracket_left.png"))
    print(f"Created bracket_left.png {cropped_l.size}")
    
    # Right bracket
    img_r = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw_r = ImageDraw.Draw(img_r)
    pts_r = []
    for step in range(30):
        t = step / 29.0
        y = 20 + t * (h - 40)
        x = 18 + 24 * math.sin(t * math.pi)
        pts_r.append((x, y))
    for i in range(len(pts_r) - 1):
        draw_r.line([pts_r[i], pts_r[i+1]], fill=INK_COLOR, width=6)
    cropped_r = img_r.crop(img_r.getbbox())
    cropped_r.save(str(BANK_DIR / "bracket_right.png"))
    print(f"Created bracket_right.png {cropped_r.size}")

# Missing math symbols tightly cropped
def create_symbol_much_less():
    w, h = 120, 100
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pts1 = [(48, 25), (16, 50), (48, 75)]
    pts2 = [(88, 25), (56, 50), (88, 75)]
    for pts in [pts1, pts2]:
        draw.line([pts[0], pts[1]], fill=INK_COLOR, width=6)
        draw.line([pts[1], pts[2]], fill=INK_COLOR, width=6)
    cropped = img.crop(img.getbbox())
    cropped.save(str(BANK_DIR / "sym_much_less.png"))
    print(f"Created sym_much_less.png {cropped.size}")

def create_symbol_much_greater():
    w, h = 120, 100
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pts1 = [(16, 25), (48, 50), (16, 75)]
    pts2 = [(56, 25), (88, 50), (56, 75)]
    for pts in [pts1, pts2]:
        draw.line([pts[0], pts[1]], fill=INK_COLOR, width=6)
        draw.line([pts[1], pts[2]], fill=INK_COLOR, width=6)
    cropped = img.crop(img.getbbox())
    cropped.save(str(BANK_DIR / "sym_much_greater.png"))
    print(f"Created sym_much_greater.png {cropped.size}")

def create_symbol_approx():
    """Generates 3 imperfect handwritten '≈' variants matching BOCHKAS '=' size (~63x38 px) via StrokeEngine."""
    for idx in (1, 2, 3):
        img = Image.new("RGBA", (180, 140), (0, 0, 0, 0))
        eng = StrokeEngine(canvas=img, scale=8.0, level=0.65, margin_px=0, figure_id="sym_approx")
        ox, oy = 6.0, 6.0
        # Compact (~6.6-7.3 pt span -> ~64-70 px bbox) asymmetric human waves
        strokes_ctrl = [
            [
                [(0.0, 0.5), (1.8, -0.5), (3.6, 0.2), (5.3, 0.7), (6.7, 0.0)],
                [(0.3, 3.0), (2.0, 2.0), (3.8, 2.8), (5.5, 3.3), (6.6, 2.6)],
            ],
            [
                [(0.1, 0.3), (1.7, -0.6), (3.5, 0.1), (5.2, 0.7), (6.6, -0.1)],
                [(-0.2, 2.9), (1.8, 1.9), (3.7, 2.8), (5.6, 3.3), (6.9, 2.7)],
            ],
            [
                [(0.0, 0.6), (2.0, -0.4), (3.9, 0.3), (5.6, 0.8), (6.9, 0.1)],
                [(0.4, 3.1), (1.9, 2.2), (3.6, 2.9), (5.2, 3.4), (6.4, 2.8)],
            ],
        ][idx - 1]
        for s_i, ctrl in enumerate(strokes_ctrl):
            pts = _catmull_rom([(ox + x, oy + y) for x, y in ctrl], per_seg=16)
            eng.stroke(
                pts,
                base_px=9.8,
                min_px=8.8,
                kind="glyph",
                seed=make_seed("sym_approx", idx, s_i),
                allow_overshoot_start=False,
                allow_overshoot_end=False,
                enforce_margin=False,
            )
        bb = img.getbbox()
        cropped = enforce_monochrome_black(img.crop(bb))
        out_v = BANK_DIR / f"sym_approx_{idx}.png"
        cropped.save(str(out_v))
        if idx == 1:
            cropped.save(str(BANK_DIR / "sym_approx.png"))
        print(f"Created {out_v.name} {cropped.size}")

def _catmull_rom(pts, per_seg=18):
    ext = [pts[0]] + list(pts) + [pts[-1]]
    out = []
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        for k in range(per_seg):
            t = k / float(per_seg)
            t2, t3 = t * t, t * t * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t +
                       (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
                       (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t +
                       (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
                       (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            out.append((x, y))
    out.append(pts[-1])
    return out


def create_symbol_alpha_variants():
    """Generates 3 handwritten lowercase alpha variants at scale=8.0, pure #000000 via StrokeEngine."""
    variants = [
        # Variant 1: balanced open fish-loop alpha
        [(10.4, 1.0), (8.2, 4.8), (5.0, 9.2), (1.3, 7.6), (0.7, 4.4),
         (2.3, 1.0), (5.4, 0.7), (8.2, 4.8), (10.3, 8.8), (11.4, 8.0)],
        # Variant 2: slightly rounder belly & higher upper-right tail
        [(10.8, 0.7), (8.3, 4.7), (4.8, 9.4), (1.2, 7.4), (0.6, 4.1),
         (2.4, 0.9), (5.5, 0.8), (8.3, 4.7), (10.5, 8.7), (11.7, 8.2)],
        # Variant 3: slightly narrower italic-leaning alpha
        [(9.9, 1.1), (7.8, 4.9), (4.6, 9.1), (1.2, 7.7), (0.8, 4.6),
         (2.5, 1.2), (5.2, 0.8), (7.8, 4.9), (9.9, 8.9), (11.1, 8.3)],
    ]
    ox, oy = 4.0, 4.0
    for idx, ctrl in enumerate(variants, start=1):
        img = Image.new("RGBA", (180, 160), (0, 0, 0, 0))
        eng = StrokeEngine(canvas=img, scale=8.0, level=0.55, margin_px=0, figure_id="sym_alpha")
        pts = _catmull_rom([(ox + x, oy + y) for x, y in ctrl], per_seg=18)
        eng.stroke(
            pts,
            base_px=13.2,
            kind="glyph",
            seed=make_seed("sym_alpha", idx),
            allow_overshoot_start=False,
            allow_overshoot_end=False,
            enforce_margin=False,
        )
        bb = img.getbbox()
        cropped = enforce_monochrome_black(img.crop(bb))
        out_v = BANK_DIR / f"sym_alpha_{idx}.png"
        cropped.save(str(out_v))
        if idx == 1:
            cropped.save(str(BANK_DIR / "sym_alpha.png"))
        print(f"Created {out_v.name} ({cropped.size})")


def create_symbol_n_variants():
    """Generates 3 handwritten lowercase n variants (shorter and wider than h, no ascender) at scale=8.0, pure #000000."""
    variants = [
        # Variant 1: wide rounded arch, small left entry, subtle right exit hook
        [(0.6, 2.2), (1.3, 1.2), (1.1, 4.8), (0.8, 8.4), (1.8, 5.0),
         (4.5, 1.2), (7.6, 1.4), (8.2, 4.8), (8.0, 8.2), (9.4, 8.6), (10.7, 7.3)],
        # Variant 2: slightly tighter left leg, broader flat-ish top arch
        [(0.8, 2.4), (1.5, 1.4), (1.2, 5.1), (0.9, 8.6), (2.1, 4.9),
         (4.8, 1.1), (8.0, 1.6), (8.4, 5.0), (8.2, 8.3), (9.7, 8.5), (10.9, 7.5)],
        # Variant 3: slightly slanted italic handwritten n
        [(1.0, 2.0), (1.7, 1.1), (1.3, 4.9), (0.8, 8.3), (2.2, 4.7),
         (5.0, 1.3), (7.9, 1.5), (8.1, 4.9), (7.8, 8.4), (9.2, 8.7), (10.5, 7.4)],
    ]
    ox, oy = 4.0, 4.0
    for idx, ctrl in enumerate(variants, start=1):
        img = Image.new("RGBA", (180, 160), (0, 0, 0, 0))
        eng = StrokeEngine(canvas=img, scale=8.0, level=0.55, margin_px=0, figure_id="sym_n")
        pts = _catmull_rom([(ox + x, oy + y) for x, y in ctrl], per_seg=18)
        eng.stroke(
            pts,
            base_px=13.2,
            kind="glyph",
            seed=make_seed("sym_n", idx),
            allow_overshoot_start=False,
            allow_overshoot_end=False,
            enforce_margin=False,
        )
        bb = img.getbbox()
        cropped = enforce_monochrome_black(img.crop(bb))
        out_v = BANK_DIR / f"sym_n_{idx}.png"
        cropped.save(str(out_v))
        if idx == 1:
            cropped.save(str(BANK_DIR / "sym_n.png"))
        print(f"Created {out_v.name} ({cropped.size})")


def create_symbol_rho_variants():
    """Generates 3 handwritten Greek rho variants (curved loop & sweeping descender tail, no straight stem like p) at scale=8.0, pure #000000."""
    variants = [
        # Variant 1: graceful sweeping curved tail -> rounded upper loop closing smoothly
        [(0.6, 13.5), (1.7, 10.6), (2.7, 7.2), (3.5, 3.2), (5.8, 0.9),
         (8.6, 1.4), (9.5, 4.1), (8.4, 6.8), (5.6, 7.7), (3.3, 6.4), (3.2, 4.6)],
        # Variant 2: slightly rounder loop, longer lower curve
        [(0.6, 13.8), (1.4, 10.8), (2.5, 7.3), (3.6, 3.0), (6.0, 0.8),
         (8.9, 1.6), (9.6, 4.3), (8.2, 7.0), (5.4, 7.8), (3.0, 6.3), (2.7, 4.0)],
        # Variant 3: slightly narrower slanted rho
        [(0.9, 13.2), (1.8, 10.4), (2.8, 7.0), (3.8, 3.1), (6.1, 1.0),
         (8.5, 1.7), (9.2, 4.2), (8.0, 6.7), (5.5, 7.6), (3.2, 6.1), (2.9, 4.1)],
    ]
    ox, oy = 4.0, 4.0
    for idx, ctrl in enumerate(variants, start=1):
        img = Image.new("RGBA", (180, 200), (0, 0, 0, 0))
        eng = StrokeEngine(canvas=img, scale=8.0, level=0.55, margin_px=0, figure_id="sym_rho")
        pts = _catmull_rom([(ox + x, oy + y) for x, y in ctrl], per_seg=18)
        eng.stroke(
            pts,
            base_px=13.2,
            kind="glyph",
            seed=make_seed("sym_rho", idx),
            allow_overshoot_start=False,
            allow_overshoot_end=False,
            enforce_margin=False,
        )
        bb = img.getbbox()
        cropped = enforce_monochrome_black(img.crop(bb))
        out_v = BANK_DIR / f"sym_rho_{idx}.png"
        cropped.save(str(out_v))
        if idx == 1:
            cropped.save(str(BANK_DIR / "sym_rho.png"))
        print(f"Created {out_v.name} ({cropped.size})")


def create_symbol_radical_variants():
    """Generates handwritten radical-start symbols (normal ~23 pt and tall ~44 pt) matching BOCHKAS √ stroke weight."""
    # Normal inline radical starts (height ~22-24 pt, terminating at top-right peak anchor)
    normal_variants = [
        [(0.4, 15.8), (1.7, 14.3), (2.7, 15.5), (3.8, 19.8), (4.6, 22.8),
         (5.7, 18.2), (7.5, 10.6), (9.4, 3.6), (10.5, 0.7)],
        [(0.3, 16.4), (1.6, 14.8), (2.6, 16.0), (3.9, 20.3), (4.8, 23.0),
         (5.9, 17.8), (7.6, 10.1), (9.2, 3.3), (10.2, 0.6)],
        [(0.5, 15.2), (1.8, 13.8), (2.9, 15.2), (4.0, 19.6), (4.9, 22.5),
         (6.1, 17.5), (7.9, 9.8), (9.6, 3.2), (10.8, 0.8)],
    ]
    # Tall fraction radical starts (height ~42-45 pt, terminating at top-right peak anchor)
    tall_variants = [
        [(0.4, 26.8), (2.1, 24.4), (3.4, 26.2), (5.0, 35.6), (6.1, 42.4),
         (7.3, 35.0), (9.6, 21.8), (11.9, 8.6), (13.3, 1.0)],
        [(0.3, 27.6), (2.0, 25.0), (3.3, 27.0), (5.1, 36.2), (6.3, 42.8),
         (7.6, 34.4), (9.8, 21.0), (11.7, 8.0), (13.0, 0.9)],
        [(0.6, 26.0), (2.3, 23.8), (3.6, 25.8), (5.2, 35.0), (6.4, 41.8),
         (7.8, 33.8), (10.1, 20.4), (12.2, 7.8), (13.7, 1.1)],
    ]
    ox, oy = 4.0, 4.0
    for prefix, variants, cw_px, ch_px, base_px in (
        ("sym_radical", normal_variants, 200, 280, 10.8),
        ("sym_radical_tall", tall_variants, 230, 460, 11.0),
    ):
        for idx, ctrl in enumerate(variants, start=1):
            img = Image.new("RGBA", (cw_px, ch_px), (0, 0, 0, 0))
            eng = StrokeEngine(canvas=img, scale=8.0, level=0.55, margin_px=0, figure_id=prefix)
            pts = _catmull_rom([(ox + x, oy + y) for x, y in ctrl], per_seg=18)
            eng.stroke(
                pts,
                base_px=base_px,
                min_px=9.8,
                kind="glyph",
                seed=make_seed(prefix, idx),
                allow_overshoot_start=False,
                allow_overshoot_end=False,
                enforce_margin=False,
            )
            bb = img.getbbox()
            cropped = enforce_monochrome_black(img.crop(bb))
            out_v = BANK_DIR / f"{prefix}_{idx}.png"
            cropped.save(str(out_v))
            if idx == 1:
                cropped.save(str(BANK_DIR / f"{prefix}.png"))
            print(f"Created {out_v.name} ({cropped.size})")


create_brackets()
create_symbol_much_less()
create_symbol_much_greater()
create_symbol_approx()
create_symbol_alpha_variants()
create_symbol_n_variants()
create_symbol_rho_variants()
create_symbol_radical_variants()
print("High-res tightly-cropped Symbol Bank successfully generated!")
