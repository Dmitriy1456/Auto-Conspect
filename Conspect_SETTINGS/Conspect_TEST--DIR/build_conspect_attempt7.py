import glob
import os
from pathlib import Path
from docx.enum.text import WD_ALIGN_PARAGRAPH

from conspect_engine import DocxConspectBuilder, PdfConverter, HUMANIZE, HUMANIZE_LEVEL

WORKSPACE = Path(__file__).resolve().parent.parent.parent
CORE_DOCX = WORKSPACE / "Conspect_SETTINGS" / "Conspect_CORE" / "CORE.docx"

attempt_n = 7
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


# Title
builder.add_paragraph("Контрольный вопрос", is_heading=True, align=WD_ALIGN_PARAGRAPH.CENTER)
builder.add_paragraph('"Утопление человека".', is_heading=True, align=WD_ALIGN_PARAGRAPH.CENTER)

# Body text
builder.add_paragraph(
    f"Утопление человека напрямую связано с безопасностью дыхания, поскольку его основной {st('причин', 'причиной')} является прекращение доступа воздуха к легким. "
    f"В результате заполнения дыхательных путей водой, человек теряет способность дышать, что приводит к {ul('гипоксии')} (недостатку кислорода) и, в конечном итоге, к смерти. "
    "Безопасность дыхания в этом контексте означает предотвращение попадания воды в дыхательные пути и обеспечение беспрепятственного доступа воздуха к легким."
)

builder.add_paragraph("Основные моменты:", space_before=60, space_after=40, keep_next=True, keep_lines=True)

# Section 1
builder.add_paragraph(f"1) {ul('Опасность для легких')}", is_heading=True)
builder.add_paragraph(
    "Вода, попадая в легкие, нарушает нормальный процесс газообмена, что ведет к остановке дыхания и нарушению работы сердца."
)

# Section 2
builder.add_paragraph(f"2) {ul('Признаки утопления')}", is_heading=True)
builder.add_paragraph(
    "Человек может терять сознание, задыхаться, кашлять, пытаться удерживаться на поверхности воды, но через некоторое время перестаёт двигаться и тонет."
)

# Section 3
builder.add_paragraph(f"3) {ul('Первая помощь')}", is_heading=True)
builder.add_paragraph("- Немедленно вытащить пострадавшего из воды")
builder.add_paragraph("- Проверить дыхание и пульс")
builder.add_paragraph("- Если нет признаков жизни, начать сердечно-легочную реанимацию, включающую искусственное дыхание и непрямой массаж сердца")
builder.add_paragraph("- Вызвать скорую помощь")

# Save docx & export PDF
builder.save(DOCX_OUT)
print("Converting to PDF...")
PdfConverter.docx_to_pdf(DOCX_OUT, PDF_OUT)

print(f"=== Build complete for Attempt {attempt_n}! ===")
