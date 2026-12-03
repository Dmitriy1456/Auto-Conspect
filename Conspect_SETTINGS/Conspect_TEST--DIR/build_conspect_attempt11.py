from pathlib import Path
from docx.enum.text import WD_ALIGN_PARAGRAPH

from conspect_engine import HUMANIZE, HUMANIZE_LEVEL, IMG_ROOT, RESULT_DIR
from generate_emw_illustrations import generate_all
from left_drift import ParaSpec, run_left_drift_pipeline

attempt_n = 11
IMG_DIR = IMG_ROOT / f"Conspect_IMG--attempt_{attempt_n}"
RES_DIR = RESULT_DIR / f"Conspect_RESULT--attempt_{attempt_n}"
SCRATCH_BASE = Path(
    f"/Users/dmitriy/.gemini/antigravity/brain/b686a1cc-19db-459a-8fea-73b30cd15cc6/scratch/attempt{attempt_n}_baseline"
)

IMG_DIR.mkdir(parents=True, exist_ok=True)
RES_DIR.mkdir(parents=True, exist_ok=True)

DOCX_OUT = RES_DIR / f"Конспект_attempt_{attempt_n}.docx"
PDF_OUT = RES_DIR / f"Конспект_attempt_{attempt_n}.pdf"

use_ul = HUMANIZE["traces"]["enable_underlines"] and HUMANIZE_LEVEL > 0


def ul(word):
    return f"{{uline:{word}}}" if use_ul else word


specs = [
    # Photo 1
    ParaSpec("Эл-маг. волны.", is_heading=True, align=WD_ALIGN_PARAGRAPH.CENTER, space_before=0, space_after=8, keep_next=True, keep_lines=True),
    ParaSpec(f"{ul('Вихревое')} эл. поле.", is_heading=True, space_before=20, space_after=20, keep_next=True, keep_lines=True),
    ParaSpec("", image_path=str(IMG_DIR / "01_magnet_vortex.png")),
    ParaSpec(f"Изменяющееся МП порождает ЭП, причём ЭП будет {ul('вихревым')}.", space_before=30, space_after=90),
    ParaSpec("Если поле вихревое — линии ЭП замкнуты.", space_before=100, space_after=30, keep_next=True, keep_lines=True),
    ParaSpec("", image_path=str(IMG_DIR / "02_vortex_field_lines.png")),
    ParaSpec("", image_path=str(IMG_DIR / "03_wire_magnetic_field.png")),
    # Photo 1 bottom -> Displacement current
    ParaSpec("Изменяющееся ЭП порождает МП.", is_heading=True, space_before=140, space_after=24, keep_next=True, keep_lines=True),
    ParaSpec("", image_path=str(IMG_DIR / "04_capacitor_displacement.png")),
    ParaSpec("{frac:{sym:epsilon}{sym:epsilon}_0 S/d} = {frac:q/U}", space_before=16, space_after=16, keep_lines=True),
    ParaSpec("{frac:{sym:epsilon}{sym:epsilon}_0 S · U/d} = q", space_before=16, space_after=16, keep_lines=True),
    ParaSpec("{frac:{sym:epsilon}{sym:epsilon}_0 S · E d/d} = q   →   {sym:epsilon}{sym:epsilon}_0 S E = q", space_before=16, space_after=16, keep_lines=True),
    ParaSpec("I = {frac:dq/dt} = {frac:d({sym:epsilon}{sym:epsilon}_0 S E)/dt} = {sym:epsilon}{sym:epsilon}_0 S {frac:dE/dt}", space_before=16, space_after=24, keep_lines=True),
    # Photo 2
    ParaSpec("{expr:I = {sym:epsilon}{sym:epsilon}_0 S {frac:dE/dt}} — ток смещения", space_before=20, space_after=16),
    ParaSpec("{expr:j = {frac:I/S} = {sym:epsilon}{sym:epsilon}_0 {frac:dE/dt}} — плотность тока смещ.", space_before=16, space_after=18),
    ParaSpec("{box:{vec:j} = {sym:epsilon}{sym:epsilon}_0 {frac:d{vec:E}/dt}} *", space_before=20, space_after=20),
    ParaSpec("* Перемен. ЭП порождает такое МП, какое создавал бы ток по ф-ле * (плотность кот-го).", space_before=20, space_after=24),
    ParaSpec("", image_path=str(IMG_DIR / "05_displacement_vortex.png")),
    ParaSpec("Предположение Максвелла: ЭП и МП — разные проявления одного и того же\u00A0— ЭМП.", space_before=24, space_after=36),
    ParaSpec("Уравнения Максвелла.", is_heading=True, space_before=120, space_after=14, keep_next=True, keep_lines=True),
    ParaSpec("", image_path=str(IMG_DIR / "06_maxwell_table_p1.png")),
    ParaSpec("", image_path=str(IMG_DIR / "06_maxwell_table_p2.png")),
    # Photo 3
    ParaSpec(f"{ul('Свойства')} ЭМВ", is_heading=True, space_before=340, space_after=40, keep_next=True, keep_lines=True),
    ParaSpec("1) могут распр. в вакууме, т.е там где нет среды;", space_before=0, space_after=100, keep_lines=True),
    ParaSpec("2) поперечны;", space_before=0, space_after=100, keep_lines=True),
    ParaSpec("3) волны способны отражаться от поверхностей, менять направл. при переходе из одной ср. в другую;", space_before=0, space_after=100, keep_lines=True),
    ParaSpec("4) проходя сквозь диэл., но от Ме отражаются;", space_before=0, space_after=100, keep_lines=True),
    ParaSpec("5) поглощение: при в/д с в-вом, часть энергии волны может поглощаться объектом;", space_before=0, space_after=40, keep_lines=True),
    ParaSpec("6) хар-ны: интерференция, дифракция, дисперсия, поляризация.", space_before=0, space_after=40, keep_lines=True),
    ParaSpec("7) переносят E из одной т. в другую.", space_before=0, space_after=40, keep_lines=True),
    ParaSpec("8) оказывают давление на объект или тело.", space_before=0, space_after=40, keep_lines=True),
    ParaSpec("9) имеют частотно-энергетич. зависимость. т.е. интенсивность излуч. зависит от частоты.", space_before=0, space_after=80, keep_lines=True),
    ParaSpec("Выводы по УМ-ла:", is_heading=True, space_before=120, space_after=30, keep_next=True, keep_lines=True),
    ParaSpec("а) Если в какой-л. огранич. обл. пространства возникает ЭМП, то оно не ост. локализованным в этой области, а распр. с конечной v, зависящей от свойств среды.", space_before=20, space_after=80, keep_lines=True),
    ParaSpec(f"б) Если ЭП и МП меняются по пр. {ul('ГЗ')}, то ЭМП распр. в виде плоской ЭМВ в простр.", space_before=0, space_after=10, page_break_before=True, keep_lines=True),
    # Photo 4
    ParaSpec(f"Поток {ul('энергии.')} ЭМВ", is_heading=True, space_before=36, space_after=8, keep_next=True, keep_lines=True),
    ParaSpec("ЭП и МП обл. энергией. => ЭМВ имеет запас энергии, кот. кол-но можно описать с пом. объёмной плотности энергии", space_before=2, space_after=6),
    ParaSpec("{expr:w_э = {frac:{sym:epsilon}{sym:epsilon}_0 E^2/2};  w_м = {frac:µµ_0 H^2/2}}", space_before=0, space_after=0),
    ParaSpec("{box:w = w_э + w_м = {frac:{sym:epsilon}{sym:epsilon}_0 E^2 + µµ_0 H^2/2}}", space_before=0, space_after=0),
    ParaSpec("т.к. объ. пл. эн. в кажд. t одинаковы", space_before=4, space_after=4),
    ParaSpec("w_э = w_м,  {sym:epsilon}{sym:epsilon}_0 E^2 = µµ_0 H^2", space_before=2, space_after=2),
    ParaSpec("E {sqrt:{sym:epsilon}{sym:epsilon}_0} = H {sqrt:µµ_0}", space_before=10, space_after=10),
    ParaSpec("{expr:w = 2w_э = {sym:epsilon}{sym:epsilon}_0 E^2 = {sym:epsilon}{sym:epsilon}_0 {sqrtfrac:µµ_0/{sym:epsilon}{sym:epsilon}_0} H E}", space_before=0, space_after=0),
    ParaSpec("{box:w = {sqrt:{sym:epsilon}{sym:epsilon}_0 µµ_0} E H.}", space_before=0, space_after=0),
]


if __name__ == "__main__":
    print(f"=== Starting Auto_Conspect Build for Attempt {attempt_n} (HUMANIZE_LEVEL={HUMANIZE_LEVEL}) ===")
    generate_all(attempt_n=attempt_n)
    meta = run_left_drift_pipeline(specs, attempt_n, DOCX_OUT, PDF_OUT, IMG_DIR, SCRATCH_BASE)
    print("Baseline D30:", meta["baseline_d30"]["status"], "|", meta["baseline_d30"]["msg"][:120])
    print("Adjusted paragraphs:", len(meta["adjusted_paragraphs"]), "Reverted paragraphs:", len(meta["reverted_paragraphs"]))
    print(f"=== Build complete for Attempt {attempt_n}! ===")
