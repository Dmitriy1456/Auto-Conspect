import os
import glob
from pathlib import Path
from docx.enum.text import WD_ALIGN_PARAGRAPH

from conspect_engine import DocxConspectBuilder, PdfConverter, HUMANIZE, HUMANIZE_LEVEL
from generate_oscillations_illustrations import generate_oscillations_illustrations, INSERT_WIDTH_INCHES

WORKSPACE = Path(__file__).resolve().parent.parent.parent
CORE_DOCX = WORKSPACE / "Conspect_SETTINGS" / "Conspect_CORE" / "CORE.docx"

attempt_n = int(os.environ.get("ATTEMPT_N", 4))
print(f"=== Starting Auto_Conspect Build for Attempt {attempt_n} (HUMANIZE_LEVEL={HUMANIZE_LEVEL}) ===")

IMG_DIR = WORKSPACE / "Conspect_SETTINGS" / "Conspect_IMG" / f"Conspect_IMG--attempt_{attempt_n}"
RESULT_DIR = WORKSPACE / "Conspect_RESULT" / f"Conspect_RESULT--attempt_{attempt_n}"
IMG_DIR.mkdir(parents=True, exist_ok=True)
RESULT_DIR.mkdir(parents=True, exist_ok=True)

# Clean stale generated formula & trace PNGs before rebuilding
for pat in ("formula_*.png", "trace_*.png"):
    for old_f in glob.glob(str(IMG_DIR / pat)):
        os.remove(old_f)

# 1. Generate proportional, collision-free living monochrome illustrations
generate_oscillations_illustrations(attempt_n)

DOCX_OUT = RESULT_DIR / f"Конспект_attempt_{attempt_n}.docx"
PDF_OUT = RESULT_DIR / f"Конспект_attempt_{attempt_n}.pdf"

builder = DocxConspectBuilder(str(CORE_DOCX), attempt_n=attempt_n)
use_ul = HUMANIZE["traces"]["enable_underlines"] and HUMANIZE_LEVEL > 0
use_st = HUMANIZE["traces"]["enable_strikes"] and HUMANIZE_LEVEL > 0


def ul(word):
    return f"{{uline:{word}}}" if use_ul else word


def st(bad, good):
    return f"{{strike:{bad}|{good}}}" if use_st else good


# Title & Subtitle
builder.add_paragraph("Колебания и волны.", is_heading=True, align=WD_ALIGN_PARAGRAPH.CENTER)
builder.add_paragraph("Механические колебания.", is_heading=True, align=WD_ALIGN_PARAGRAPH.CENTER)

# Section А: Характеристики колебаний
builder.add_paragraph("А. Характеристики колебаний.", is_heading=True)
builder.add_paragraph(f"{ul('Колебания')} — движения или процессы, обладающие той или иной степенью повторяемости во времени.")
builder.add_paragraph("В зависимости от характера воздействия:", keep_next=True, keep_lines=True)

# Illustration 1: Classification of oscillations
builder.add_image(IMG_DIR / "01_oscillation_types.png", width_inches=INSERT_WIDTH_INCHES)

builder.add_paragraph(f"Свободные колебания — происходят в системе, предоставленной самой себе, после того как она была выведена из {st('пол', 'положения')} равновесия (математический и пружинный маятники).")
builder.add_paragraph("Вынужденные — в процессе этих колебаний система подвергается периодическому воздействию внешнего источника энергии (звуковая волна в среде, где есть источник звука).")
builder.add_paragraph(f"Автоколебания — сопровождаются вводом дополнительной энергии в систему подобно вынужденным, но в отличие от них характер ввода определяется закономерностями {st('внеш', 'самой')} системы (механические и электрические часы).")

builder.add_paragraph("- Основные характеристики колебаний:", keep_next=True, keep_lines=True)
builder.add_paragraph(f"{ul('Амплитуда')} — наибольшее отклонение величины от положения равновесия.")
builder.add_paragraph("Фаза колебаний — изменяющийся аргумент функции, описывающей колебательный процесс. Значение фазы в t\u00A0=\u00A00 — начальная фаза.")
builder.add_paragraph("Циклическая частота — количество колебаний, совершаемое за 2π секунд: {expr:ω [{frac:рад/с}]}.")
builder.add_paragraph("Линейная частота — количество колебаний в единицу времени: ν\u00A0[Гц].")
builder.add_paragraph(f"{ul('Период')} — промежуток времени t, за который совершается одно полное колебание: T\u00A0[с].")

builder.add_fraction_formula("T\u00A0=\u00A0", "t", "N", right_text=";  ν\u00A0=\u00A0{frac:N/t};  ω\u00A0=\u00A0{frac:2π/T}\u00A0=\u00A02π\u00A0·\u00A0ν", space_before=125, space_after=125)
builder.add_fraction_formula("T\u00A0=\u00A0", "1", "ν", right_text=";  ν\u00A0=\u00A0{frac:1/T};  φ\u00A0=\u00A0ω\u00A0·\u00A0t\u00A0+\u00A0φ_0", space_before=125, space_after=125)

# Section Б: Свободные незатухающие колебания
builder.add_paragraph("Б. Свободные незатухающие колебания.", is_heading=True)

# Illustration 2: Spring pendulum
builder.add_image(IMG_DIR / "02_spring_pendulum.png", width_inches=INSERT_WIDTH_INCHES)

builder.add_paragraph("1) Пружинный маятник:", keep_next=True, keep_lines=True)
builder.add_paragraph("m\u00A0·\u00A0a\u00A0=\u00A0F_упр", space_before=55, space_after=55, keep_next=True, keep_lines=True)
builder.add_fraction_formula("a\u00A0=\u00A0", "d²x", "dt²", right_text=";   F_упр\u00A0=\u00A0-k\u00A0·\u00A0x", space_before=125, space_after=125)
builder.add_fraction_formula("m\u00A0·\u00A0", "d²x", "dt²", right_text="=\u00A0-k\u00A0·\u00A0x", space_before=125, space_after=125)
builder.add_fraction_formula("m\u00A0·\u00A0", "d²x", "dt²", right_text="+\u00A0k\u00A0·\u00A0x\u00A0=\u00A00   |\u00A0:\u00A0m", space_before=125, space_after=125)
builder.add_fraction_formula("", "d²x", "dt²", right_text="+\u00A0{frac:k/m}\u00A0·\u00A0x\u00A0=\u00A00", space_before=125, space_after=125)
builder.add_fraction_formula("", "k", "m", right_text="=\u00A0ω_0²,  где ω_0 — собств. цикл. частота колебат. системы.", space_before=125, space_after=125)
# Section Б key formula highlight (1 per section max)
builder.add_paragraph("{box:{frac:d²x/dt²} + ω_0² · x = 0}  — ОДУ 2-го порядка для пруж. маятника.", space_before=125, space_after=125, keep_lines=True)

builder.add_paragraph("x\"\u00A0+\u00A0ω_0²\u00A0·\u00A0x\u00A0=\u00A00", space_before=55, space_after=55, keep_lines=True)
builder.add_fraction_formula("ω_0\u00A0=\u00A0", "2π", "T", right_text=";   T\u00A0=\u00A0{frac:2π/ω_0}\u00A0=\u00A02π\u00A0·\u00A0{sqrtfrac:m/k}  — период пруж. маятника.", space_before=125, space_after=125)

builder.add_paragraph("2) Математический маятник:", keep_next=True, keep_lines=True)
builder.add_paragraph(f"Математический маятник — идеальная система, состоящая из невесомой и нерастяжимой нити, на которой {st('сос', 'подвешена')} масса, сосредоточенная в одной точке.", keep_next=True, keep_lines=True)

# Illustration 3: Mathematical pendulum
builder.add_image(IMG_DIR / "03_math_pendulum.png", width_inches=INSERT_WIDTH_INCHES)

builder.add_paragraph("F_р\u00A0=\u00A0F_н\u00A0+\u00A0F_т  (в векторной форме);   m\u00A0·\u00A0a_τ\u00A0=\u00A0F_р", space_before=55, space_after=55, keep_lines=True)
builder.add_fraction_formula("a_τ\u00A0=\u00A0", "dv", "dt", right_text=";   F_р\u00A0=\u00A0-m\u00A0·\u00A0g\u00A0·\u00A0sin\u00A0α", space_before=125, space_after=125)
builder.add_paragraph("Знак «-» отражает тот факт, что сила стремится уменьшить ∠α.")
builder.add_fraction_formula("v\u00A0=\u00A0ω\u00A0·\u00A0l;   ω\u00A0=\u00A0", "dα", "dt", space_before=125, space_after=125)
builder.add_fraction_formula("m\u00A0·\u00A0", "d(ω · l)", "dt", right_text="=\u00A0-m\u00A0·\u00A0g\u00A0·\u00A0sin\u00A0α", space_before=125, space_after=125)
builder.add_paragraph("Для малых углов sin\u00A0α\u00A0~\u00A0α, сокращая на m и деля на l:")
builder.add_fraction_formula("m\u00A0·\u00A0l\u00A0·\u00A0", "d²α", "dt²", right_text="+\u00A0m\u00A0·\u00A0g\u00A0·\u00A0α\u00A0=\u00A00   |\u00A0:\u00A0(m\u00A0·\u00A0l)", space_before=125, space_after=125)
builder.add_fraction_formula("", "d²α", "dt²", right_text="+\u00A0{frac:g/l}\u00A0·\u00A0α\u00A0=\u00A00;   ω_0²\u00A0=\u00A0{frac:g/l}", space_before=125, space_after=125)
builder.add_fraction_formula("", "d²α", "dt²", right_text="+\u00A0ω_0²\u00A0·\u00A0α\u00A0=\u00A00  — ОДУ для матем. маятника.", space_before=125, space_after=125)
builder.add_fraction_formula("T\u00A0=\u00A0", "2π", "ω_0", right_text="=\u00A02π\u00A0·\u00A0{sqrtfrac:l/g}  — период матем. маятника.", space_before=125, space_after=125)

# Section В: Физический маятник (heading + definition kept together with illustration!)
builder.add_paragraph("В. Физический маятник.", is_heading=True)
builder.add_paragraph("Физический маятник — подвешенное на оси колеблющееся тело, которое невозможно представить как материальную точку.", keep_next=True, keep_lines=True)

# Illustration 4: Physical pendulum
builder.add_image(IMG_DIR / "04_physical_pendulum.png", width_inches=INSERT_WIDTH_INCHES)

builder.add_paragraph("При отклонении физического маятника от положения равновесия возникает вращающий момент, стремящийся вернуть тело в положение равновесия:")
builder.add_paragraph("M\u00A0=\u00A0-m\u00A0·\u00A0g\u00A0·\u00A0l\u00A0·\u00A0sin\u00A0φ", space_before=55, space_after=55, keep_lines=True)
builder.add_paragraph("Основной закон динамики вращательного движения (аналог m\u00A0·\u00A0a\u00A0=\u00A0F):", keep_next=True, keep_lines=True)
builder.add_paragraph("J\u00A0·\u00A0{sym:epsilon}\u00A0=\u00A0M", space_before=55, space_after=55, keep_lines=True)
builder.add_fraction_formula("{sym:epsilon}\u00A0=\u00A0", "d²φ", "dt²", right_text="=\u00A0φ\"", space_before=125, space_after=125)
builder.add_paragraph("J\u00A0·\u00A0φ\"\u00A0=\u00A0-m\u00A0·\u00A0g\u00A0·\u00A0l\u00A0·\u00A0sin\u00A0φ;   при малых углах sin\u00A0φ\u00A0~\u00A0φ", space_before=55, space_after=55)
builder.add_paragraph("J\u00A0·\u00A0φ\"\u00A0+\u00A0m\u00A0·\u00A0g\u00A0·\u00A0l\u00A0·\u00A0φ\u00A0=\u00A00   |\u00A0:\u00A0J", space_before=55, space_after=55, keep_lines=True)
builder.add_fraction_formula("φ\"\u00A0+\u00A0", "m · g · l", "J", right_text="·\u00A0φ\u00A0=\u00A00;   ω_0²\u00A0=\u00A0{frac:m · g · l/J}", space_before=125, space_after=125)
builder.add_paragraph("φ\"\u00A0+\u00A0ω_0²\u00A0·\u00A0φ\u00A0=\u00A00  — ОДУ для физ. маятника.", space_before=55, space_after=55, keep_lines=True)
# Section В key formula highlight (1 per section max)
builder.add_paragraph("{box:T = 2π · {sqrtfrac:J/m · g · l}}  — период физ. маятника.", space_before=125, space_after=125, keep_lines=True)

# Section Г: Гармонические колебания (group x(t), v(t), a(t) kept together cleanly!)
builder.add_paragraph("Г. Гармонические колебания.", is_heading=True)
builder.add_paragraph("Решение ОДУ свободных незатухающих колебаний:", keep_next=True, keep_lines=True)
builder.add_paragraph("x(t)\u00A0=\u00A0A\u00A0·\u00A0cos(ω_0\u00A0·\u00A0t\u00A0+\u00A0φ_0)  — уравнение смещения, где A — амплитуда.", space_before=55, space_after=55, keep_next=True, keep_lines=True)
builder.add_paragraph(f"{ul('Гармонические')} колебания (Г.К.) — колебания, при которых смещение тела от положения равновесия совершается по закону sin / cos.", keep_next=True, keep_lines=True)
builder.add_paragraph("v(t)\u00A0=\u00A0x'(t)\u00A0=\u00A0-A\u00A0·\u00A0ω_0\u00A0·\u00A0sin(ω_0\u00A0·\u00A0t\u00A0+\u00A0φ_0)  — уравнение скорости.", space_before=55, space_after=55, keep_next=True, keep_lines=True)
builder.add_paragraph("a(t)\u00A0=\u00A0x\"(t)\u00A0=\u00A0-A\u00A0·\u00A0ω_0²\u00A0·\u00A0cos(ω_0\u00A0·\u00A0t\u00A0+\u00A0φ_0)  — уравнение ускорения.", space_before=55, space_after=55, keep_lines=True)

# Save docx & export PDF
builder.save(DOCX_OUT)
print("Converting to PDF...")
PdfConverter.docx_to_pdf(DOCX_OUT, PDF_OUT)

print(f"=== Build complete for Attempt {attempt_n}! ===")
