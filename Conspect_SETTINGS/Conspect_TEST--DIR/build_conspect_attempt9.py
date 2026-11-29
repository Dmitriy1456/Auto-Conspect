from pathlib import Path
from docx.enum.text import WD_ALIGN_PARAGRAPH

from conspect_engine import HUMANIZE, HUMANIZE_LEVEL
from left_drift import ParaSpec, run_left_drift_pipeline

WORKSPACE = Path(__file__).resolve().parent.parent.parent
IMG_DIR = WORKSPACE / "Conspect_SETTINGS" / "Conspect_IMG" / "Conspect_IMG--attempt_9"
RESULT_DIR = WORKSPACE / "Conspect_RESULT" / "Conspect_RESULT--attempt_9"
SCRATCH_BASE = Path("/Users/dmitriy/.gemini/antigravity/brain/c1e266fe-5b24-472e-b243-9d2a471fe91a/scratch/attempt9_baseline")

attempt_n = 9
IMG_DIR.mkdir(parents=True, exist_ok=True)
RESULT_DIR.mkdir(parents=True, exist_ok=True)

DOCX_OUT = RESULT_DIR / f"Конспект_attempt_{attempt_n}.docx"
PDF_OUT = RESULT_DIR / f"Конспект_attempt_{attempt_n}.pdf"

use_ul = HUMANIZE["traces"]["enable_underlines"] and HUMANIZE_LEVEL > 0
use_st = HUMANIZE["traces"]["enable_strikes"] and HUMANIZE_LEVEL > 0


def ul(word):
    return f"{{uline:{word}}}" if use_ul else word


def st(bad, good):
    return f"{{strike:{bad}|{good}}}" if use_st else good


specs = [
    # Screenshot 1
    ParaSpec("Контрольный вопрос №3.", is_heading=True, align=WD_ALIGN_PARAGRAPH.CENTER, space_before=15, space_after=25),
    ParaSpec(
        '"Достоинства и недостатки ламп накаливания. Правила техники безопасности при обслуживании ламп накаливания. Устройство люминесцентных ламп.".',
        space_before=25,
        space_after=40,
    ),
    ParaSpec(f"{ul('Лампы')} накаливания:", is_heading=True, space_before=45, space_after=20, keep_next=True, keep_lines=True),
    ParaSpec("- Достоинства:", space_before=25, space_after=20, keep_next=True, keep_lines=True, indent_mm=1.2),
    ParaSpec("- Простота устройства и низкая стоимость", space_before=20, space_after=20),
    ParaSpec("- Мгновенное включение", space_before=20, space_after=20),
    ParaSpec("- Тёплый спектр излучения", space_before=20, space_after=20),
    ParaSpec("- Хорошо работают при низких температурах", space_before=20, space_after=25),
    ParaSpec("- Недостатки:", space_before=30, space_after=20, keep_next=True, keep_lines=True, indent_mm=1.2),
    ParaSpec("- Низкая светоотдача", space_before=20, space_after=20),
    ParaSpec("- Короткий срок службы", space_before=20, space_after=20),
    ParaSpec("- Высокая температура", space_before=20, space_after=20),
    ParaSpec("- Хрупкость", space_before=20, space_after=35),
    ParaSpec(f"{ul('Правила')} техники безопасности:", is_heading=True, space_before=45, space_after=20, keep_next=True, keep_lines=True, page_break_before=True),
    ParaSpec("- Отключайте питание", space_before=20, space_after=20),
    ParaSpec("- Дайте остыть", space_before=20, space_after=20),
    # Screenshot 2
    ParaSpec("- Обращайтесь осторожно", space_before=20, space_after=20),
    ParaSpec(f"- Используйте {st('защит.', 'защитные')} средства", space_before=20, space_after=20),
    ParaSpec("- Утилизация", space_before=20, space_after=20),
    ParaSpec("- Не используйте поврежденные лампы", space_before=20, space_after=25),
    ParaSpec("Устройство:", is_heading=True, space_before=45, space_after=20, keep_next=True, keep_lines=True),
    ParaSpec(
        "Люминесцентная лампа — это газоразрядный источник света, в к-ом свечение возникает в результате прохождения эл. тока через пары ртути под низким давлением.",
        space_before=25,
        space_after=35,
    ),
    ParaSpec("- Колба (трубка)", space_before=20, space_after=20),
    ParaSpec("- Электроды (катоды)", space_before=20, space_after=20),
    ParaSpec(f"- {ul('Люминофор')}", space_before=20, space_after=25),
    ParaSpec("- Стартер (в некоторых типах)", space_before=20, space_after=20, page_break_before=True),
    ParaSpec("- Пускорегулирующее устройство (ПРА)", space_before=20, space_after=40),
    # Screenshot 3
    ParaSpec("Расчеты", is_heading=True, align=WD_ALIGN_PARAGRAPH.CENTER, space_before=55, space_after=40, keep_next=True, keep_lines=True),
    ParaSpec(
        "e = {frac:E_в/E_н} · 100% = {frac:400/1300} · 100%",
        space_before=120,
        space_after=60,
        keep_next=True,
        keep_lines=True,
    ),
    ParaSpec(
        "= 0,31 · 100 = 31%",
        space_before=55,
        space_after=95,
        keep_lines=True,
    ),
    ParaSpec("e_н\u00A0=\u00A0e\u00A0·\u00A0m_N\u00A0=\u00A01\u00A0·\u00A01\u00A0=\u00A01", space_before=45, space_after=45, keep_lines=True),
    ParaSpec("S_помещ.\u00A0=\u00A016,5\u00A0м", space_before=45, space_after=45, keep_lines=True),
    ParaSpec("Окно\u00A0=\u00A02,75\u00A0м\u00A0×\u00A01,96\u00A0м", space_before=45, space_after=45, keep_lines=True),
    ParaSpec("Помещение\u00A0=\u00A03,04\u00A0м\u00A0×\u00A06\u00A0м", space_before=45, space_after=55, keep_lines=True),
    ParaSpec(
        "S = {frac:e_н S k_з η k_зд/100 τ_0 r_1}",
        space_before=125,
        space_after=65,
        keep_next=True,
        keep_lines=True,
    ),
    ParaSpec(
        "= {frac:1 · 16,5 · 1 · 1/100 (0,8 · 0,8 · 1 · 1 · 1) · 0,5}",
        space_before=65,
        space_after=65,
        keep_next=True,
        keep_lines=True,
    ),
    ParaSpec(
        "= {frac:511,5/32} {sym:approx} 16 м²",
        space_before=65,
        space_after=120,
        keep_lines=True,
    ),
]


if __name__ == "__main__":
    print(f"=== Starting Auto_Conspect Build for Attempt {attempt_n} (HUMANIZE_LEVEL={HUMANIZE_LEVEL}) ===")
    meta = run_left_drift_pipeline(specs, attempt_n, DOCX_OUT, PDF_OUT, IMG_DIR, SCRATCH_BASE)
    print("Baseline D30:", meta["baseline_d30"]["status"], "|", meta["baseline_d30"]["msg"][:120])
    print("Adjusted paragraphs:", len(meta["adjusted_paragraphs"]), "Reverted paragraphs:", len(meta["reverted_paragraphs"]))
    print(f"=== Build complete for Attempt {attempt_n}! ===")
