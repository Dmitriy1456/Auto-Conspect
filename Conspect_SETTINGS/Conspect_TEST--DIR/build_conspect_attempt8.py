import glob
import os
from pathlib import Path
from docx.enum.text import WD_ALIGN_PARAGRAPH

from conspect_engine import DocxConspectBuilder, PdfConverter, HUMANIZE, HUMANIZE_LEVEL

WORKSPACE = Path(__file__).resolve().parent.parent.parent
CORE_DOCX = WORKSPACE / "Conspect_SETTINGS" / "Conspect_CORE" / "CORE.docx"

attempt_n = 8
print(f"=== Starting Auto_Conspect Build for Attempt {attempt_n} (HUMANIZE_LEVEL={HUMANIZE_LEVEL}) ===")

IMG_DIR = WORKSPACE / "Conspect_SETTINGS" / "Conspect_IMG" / f"Conspect_IMG--attempt_{attempt_n}"
RESULT_DIR = WORKSPACE / "Conspect_RESULT" / f"Conspect_RESULT--attempt_{attempt_n}"
IMG_DIR.mkdir(parents=True, exist_ok=True)
RESULT_DIR.mkdir(parents=True, exist_ok=True)

# Clean stale generated formula & trace PNGs before rebuilding
for pat in ("formula_*.png", "trace_*.png"):
    for old_f in glob.glob(str(IMG_DIR / pat)):
        os.remove(old_f)

DOCX_OUT = RESULT_DIR / f"Конспект_attempt_{attempt_n}.docx"
PDF_OUT = RESULT_DIR / f"Конспект_attempt_{attempt_n}.pdf"

builder = DocxConspectBuilder(str(CORE_DOCX), attempt_n=attempt_n)
use_ul = HUMANIZE["traces"]["enable_underlines"] and HUMANIZE_LEVEL > 0
use_st = HUMANIZE["traces"]["enable_strikes"] and HUMANIZE_LEVEL > 0


def ul(word):
    return f"{{uline:{word}}}" if use_ul else word


def st(bad, good):
    return f"{{strike:{bad}|{good}}}" if use_st else good


# Title / Location (Screenshot 1)
builder.add_paragraph("г. Нижний Новгород", is_heading=True, align=WD_ALIGN_PARAGRAPH.CENTER, space_before=15, space_after=20)

# Initial Data
builder.add_paragraph(f"- {ul('Широта')} — 56 °C", space_before=15, space_after=15)
builder.add_paragraph("- M, г/с — 0,08 (мощность источника)", space_before=15, space_after=15)
builder.add_paragraph("- H, м — 13 (высота источника)", space_before=15, space_after=15)
builder.add_paragraph("- w_0, м/с — 4,0 (скорость выброса)", space_before=15, space_after=15)
builder.add_paragraph("- D, м — 2,0 (размеры устья источника)", space_before=15, space_after=15)
builder.add_paragraph("мин. точка — 66 м;   макс. точка — 187 м", space_before=15, space_after=15)
builder.add_paragraph("3 м/км — перепад высот;   40 км — протяж. города", space_before=15, space_after=15)

builder.add_paragraph(f"{ul('Оксид')} меди:", is_heading=True, space_before=30, space_after=15)
builder.add_paragraph("- ПДК, {frac:мг/м³} — 0,002", space_before=120, space_after=120, keep_lines=True)
builder.add_paragraph("- C_ф, {frac:мг/м³} — 0,0004", space_before=120, space_after=120, keep_lines=True)
builder.add_paragraph("- t_в, °C — 67", space_before=10, space_after=10)
builder.add_paragraph("- t_о, °C — 25", space_before=10, space_after=10)
builder.add_paragraph(
    f"Коэффициент, зависящий от {st('темп.', 'температурной')} {ul('стратификации')} атмосферы (A) — 160",
    space_before=15,
    space_after=25,
)

# Calculations (Screenshot 2)
builder.add_paragraph(
    "ΔT\u00A0=\u00A067\u00A0-\u00A025\u00A0=\u00A042\u00A0°C\u00A0>\u00A00",
    space_before=60,
    space_after=60,
    keep_lines=True,
    page_break_before=True,
)

builder.add_paragraph(
    "f\u00A0=\u00A01000\u00A0· {frac:w_0² · D/H² · ΔT} = {frac:1000 · 16 · 2/169 · 42}",
    space_before=140,
    space_after=75,
    keep_next=True,
    keep_lines=True,
)
builder.add_paragraph(
    "= {frac:32000/7098} {sym:approx} 4,5 {sym:approx} 4",
    space_before=75,
    space_after=140,
    keep_lines=True,
)

builder.add_paragraph(
    "m = {frac:1/0,67 + 0,1 · √(f) + 0,34 · ³√(f)}",
    space_before=140,
    space_after=75,
    keep_next=True,
    keep_lines=True,
)
builder.add_paragraph(
    "= {frac:1/0,67 + 0,1 · √(4,5) + 0,34 · ³√(4,5)} {sym:approx} 0,67",
    space_before=75,
    space_after=140,
    keep_lines=True,
)

builder.add_paragraph(
    "v_м\u00A0=\u00A00,65\u00A0· {expr:³{sqrtfrac:V_1 · ΔT/H}}",
    space_before=140,
    space_after=75,
    keep_next=True,
    keep_lines=True,
)
builder.add_paragraph(
    "= 0,65 · {expr:³{sqrtfrac:4π · 42/13}} {sym:approx} 2,2 {frac:м/с}",
    space_before=75,
    space_after=140,
    keep_lines=True,
)

builder.add_paragraph(
    "V_1 = {frac:π · D²/4} · w_0 = {frac:π · 4 · 4/4}",
    space_before=140,
    space_after=75,
    keep_next=True,
    keep_lines=True,
)
builder.add_paragraph(
    "=\u00A04π\u00A0=\u00A012,56 {frac:м³/с}",
    space_before=75,
    space_after=140,
    keep_lines=True,
)

builder.add_paragraph(
    "η\u00A0=\u00A01 {expr:(3 {frac:м/км} < 50 {frac:м/км})}",
    space_before=125,
    space_after=70,
    keep_lines=True,
    page_break_before=True,
)
builder.add_paragraph("n =\u00A01,   v_м\u00A0=\u00A02,2\u00A0>\u00A02", space_before=45, space_after=55, keep_lines=True)
builder.add_paragraph(
    "k = {frac:D/8 · V_1} = {frac:2/8 · 4π} {sym:approx} 0,02",
    space_before=120,
    space_after=90,
    keep_lines=True,
)
builder.add_paragraph("F\u00A0=\u00A01", space_before=45, space_after=55, keep_lines=True)

builder.add_paragraph(
    "C_м = {frac:A·M·F·m·n·η/H² · ³√(V_1·ΔT)}",
    space_before=120,
    space_after=60,
    keep_next=True,
    keep_lines=True,
)
builder.add_paragraph(
    "= {frac:160·0,08·1·0,7·1·1/169 · ³√(4π · 42)} {sym:approx} 0,007 {frac:мг/м³}",
    space_before=60,
    space_after=120,
    keep_lines=True,
)

builder.add_paragraph(
    "ПДК\u00A0=\u00A00,002;   C_ф\u00A0+\u00A0C_м\u00A0=\u00A00,0004\u00A0+\u00A00,007\u00A0=\u00A00,0074",
    space_before=55,
    space_after=55,
    keep_lines=True,
)
builder.add_paragraph(
    "{box:C_м + C_ф > ПДК}",
    space_before=130,
    space_after=130,
    keep_lines=True,
)

# Calculations (Screenshot 3)
builder.add_paragraph(
    "d = 7 · {sqrt:v_м} · (1 + 0,28 · {expr:³√(f)})",
    space_before=120,
    space_after=60,
    keep_next=True,
    keep_lines=True,
)
builder.add_paragraph(
    "= 7 · {sqrt:2,2} · (1 + 0,28 · {expr:³√(4,5)}) {sym:approx} 15,2",
    space_before=60,
    space_after=120,
    keep_lines=True,
)

builder.add_paragraph(
    "X_м = {frac:5 - F/4} · d · H",
    space_before=120,
    space_after=60,
    keep_next=True,
    keep_lines=True,
)
builder.add_paragraph(
    "= {frac:5 - 1/4} · 15,2 · 13 = 197,6 м",
    space_before=60,
    space_after=120,
    keep_lines=True,
)

builder.add_paragraph(
    "ПДВ = {frac:(ПДК - C_ф) · H²/A · F · m · n · η} · {expr:³√(V_1 · ΔT)}",
    space_before=120,
    space_after=60,
    keep_next=True,
    keep_lines=True,
)
builder.add_paragraph(
    "= {frac:(0,002 - 0,0004) · 169/160 · 1 · 0,7 · 1 · 1} · {expr:³√(4π · 42)} {sym:approx} 0,02",
    space_before=60,
    space_after=120,
    keep_lines=True,
)

builder.add_paragraph(
    "H_мин = {expr:[{frac:A · M · F · D · k/ПДК - C_ф}]^{3/4}}",
    space_before=120,
    space_after=60,
    keep_next=True,
    keep_lines=True,
)
builder.add_paragraph(
    "= {expr:[{frac:160 · 0,08 · 1 · 2 · 1/0,002 - 0,0004}]^{3/4}} = 1423 м",
    space_before=60,
    space_after=120,
    keep_lines=True,
)

# Save docx & export PDF
builder.save(DOCX_OUT)
print("Converting to PDF...")
PdfConverter.docx_to_pdf(DOCX_OUT, PDF_OUT)

print(f"=== Build complete for Attempt {attempt_n}! ===")
