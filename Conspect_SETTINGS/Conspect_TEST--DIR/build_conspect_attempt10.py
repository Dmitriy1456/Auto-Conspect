from pathlib import Path
from docx.enum.text import WD_ALIGN_PARAGRAPH

from conspect_engine import HUMANIZE, HUMANIZE_LEVEL
from generate_noise_illustrations import generate_noise_illustrations
from left_drift import ParaSpec, run_left_drift_pipeline

WORKSPACE = Path(__file__).resolve().parent.parent.parent
IMG_DIR = WORKSPACE / "Conspect_SETTINGS" / "Conspect_IMG" / "Conspect_IMG--attempt_10"
RESULT_DIR = WORKSPACE / "Conspect_RESULT" / "Conspect_RESULT--attempt_10"
SCRATCH_BASE = Path("/Users/dmitriy/.gemini/antigravity/brain/19e33846-d290-49e6-946f-719da8945724/scratch/attempt10_baseline")

attempt_n = 10
IMG_DIR.mkdir(parents=True, exist_ok=True)
RESULT_DIR.mkdir(parents=True, exist_ok=True)

DOCX_OUT = RESULT_DIR / f"Конспект_attempt_{attempt_n}.docx"
PDF_OUT = RESULT_DIR / f"Конспект_attempt_{attempt_n}.pdf"

use_ul = HUMANIZE["traces"]["enable_underlines"] and HUMANIZE_LEVEL > 0


def ul(word):
    return f"{{uline:{word}}}" if use_ul else word


specs = [
    # Photo 1
    ParaSpec("Контрольный вопрос.", is_heading=True, align=WD_ALIGN_PARAGRAPH.CENTER, space_before=0, space_after=2, keep_next=True, keep_lines=True),
    ParaSpec(
        '"Какое вредное влияние оказывает шум на организм человека?"',
        space_before=0,
        space_after=4,
    ),
    ParaSpec(
        "Шум оказывает разнообразное и часто вредное влияние на организм человека, затрагивая как физическое, так и психологическое здоровье. Влияние зависит от частоты, интенсивности, продолжительности шума, а также индивидуальных особенностей человека.",
        space_before=0,
        space_after=4,
    ),
    ParaSpec(f"{ul('Физиологические')} эффекты:", is_heading=True, space_before=4, space_after=0, keep_next=True, keep_lines=True),
    ParaSpec("- Повреждение слуха", space_before=0, space_after=0),
    ParaSpec("- Сердечно-сосудистые заболевания", space_before=0, space_after=0),
    ParaSpec("- Нарушение сна", space_before=0, space_after=0),
    ParaSpec("- Нарушение пищеварения", space_before=0, space_after=0),
    ParaSpec("- Эндокринные нарушения", space_before=0, space_after=0),
    ParaSpec("- Головные боли и мигрени", space_before=0, space_after=0),
    ParaSpec(f"{ul('Психические')} эффекты:", is_heading=True, space_before=4, space_after=0, keep_next=True, keep_lines=True),
    ParaSpec("- Стресс и тревожность", space_before=0, space_after=0),
    ParaSpec("- Раздражительность и агрессия", space_before=0, space_after=0),
    # Photo 2
    ParaSpec("- Снижение работоспособности", space_before=8, space_after=12),
    ParaSpec("- Повышение риска развития психических заболеваний", space_before=12, space_after=20),
    ParaSpec(f"{ul('Другие')} эффекты:", is_heading=True, space_before=30, space_after=15, keep_next=True, keep_lines=True),
    ParaSpec("- Снижение слуховой чувствительности", space_before=12, space_after=12),
    ParaSpec("- Тиннитус (шум в ушах)", space_before=12, space_after=20),
    ParaSpec(
        "Степень воздействия шума на организм человека зависит от множества факторов. Профилактика шумового загрязнения и использование средств защиты слуха необходимы для минимизации негативного влияния шума на здоровье.",
        space_before=20,
        space_after=35,
    ),
    # Photo 3
    ParaSpec("Характер застройки - периметр.", space_before=30, space_after=18),
    ParaSpec("Расчетные уровни звукового давления:", space_before=18, space_after=12, keep_next=True, keep_lines=True),
    ParaSpec("", image_path=str(IMG_DIR / "01_sound_pressure_levels.png")),
    ParaSpec("Высота стенки - 5,6 м (h_ст)", space_before=15, space_after=12),
    ParaSpec("Эффект. высота стенки - 1,6 (h_эфф)", space_before=12, space_after=12),
    ParaSpec("Угол звуковой тени - 7 (θ°)", space_before=12, space_after=12),
    ParaSpec("Расстояние от источника шума до дома - 65 м (r_п)", space_before=12, space_after=15),
    # Photo 4
    ParaSpec("", image_path=str(IMG_DIR / "02_screen_attenuation.png")),
    ParaSpec("", image_path=str(IMG_DIR / "03_noise_spectrum.png")),
]


if __name__ == "__main__":
    print(f"=== Starting Auto_Conspect Build for Attempt {attempt_n} (HUMANIZE_LEVEL={HUMANIZE_LEVEL}) ===")
    generate_noise_illustrations(attempt_n)
    meta = run_left_drift_pipeline(specs, attempt_n, DOCX_OUT, PDF_OUT, IMG_DIR, SCRATCH_BASE)
    print("Baseline D30:", meta["baseline_d30"]["status"], "|", meta["baseline_d30"]["msg"][:120])
    print("Adjusted paragraphs:", len(meta["adjusted_paragraphs"]), "Reverted paragraphs:", len(meta["reverted_paragraphs"]))
    print(f"=== Build complete for Attempt {attempt_n}! ===")
