import glob
import os
from pathlib import Path
from docx.enum.text import WD_ALIGN_PARAGRAPH

from conspect_engine import DocxConspectBuilder, PdfConverter, HUMANIZE, HUMANIZE_LEVEL
from generate_quantum_illustrations import generate_quantum_illustrations, INSERT_WIDTH_INCHES

WORKSPACE = Path(__file__).resolve().parent.parent.parent
CORE_DOCX = WORKSPACE / "Conspect_SETTINGS" / "Conspect_CORE" / "CORE.docx"

attempt_n = 6
print(f"=== Starting Auto_Conspect Build for Attempt {attempt_n} (HUMANIZE_LEVEL={HUMANIZE_LEVEL}) ===")

IMG_DIR = WORKSPACE / "Conspect_SETTINGS" / "Conspect_IMG" / f"Conspect_IMG--attempt_{attempt_n}"
RESULT_DIR = WORKSPACE / "Conspect_RESULT" / f"Conspect_RESULT--attempt_{attempt_n}"
IMG_DIR.mkdir(parents=True, exist_ok=True)
RESULT_DIR.mkdir(parents=True, exist_ok=True)

# Clean stale generated formula & trace PNGs before rebuilding
for pat in ("formula_*.png", "trace_*.png"):
    for old_f in glob.glob(str(IMG_DIR / pat)):
        os.remove(old_f)

# 1. Generate proportional, single-topic living monochrome illustrations
generate_quantum_illustrations(attempt_n)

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
builder.add_paragraph("Давление света. Эффект Комптона.", is_heading=True, align=WD_ALIGN_PARAGRAPH.CENTER)
builder.add_paragraph("Строение атома.", is_heading=True, align=WD_ALIGN_PARAGRAPH.CENTER)

# Section 1: Давление света и свойства фотона
builder.add_paragraph("1. Давление света и свойства фотона.", is_heading=True)
builder.add_paragraph("{box:p = {frac:I/c} · (1 + ρ)}  — где ρ — коэф. отраж. света от поверх. тела.", space_before=125, space_after=125, keep_lines=True)
builder.add_paragraph("* I\u00A0=\u00A0h\u00A0·\u00A0ν\u00A0·\u00A0n;  n — «число фотонов на ед. поверхности за ед. времени».")
builder.add_paragraph("* ρ\u00A0=\u00A00 (АЧТ);   ρ\u00A0=\u00A01 (для зеркала).")
builder.add_paragraph(f"- {ul('Электр. заряд')}: фотон электр-ки нейтрален; безмассовость (m_покоя\u00A0=\u00A00, фотон никогда не покоится).")
builder.add_paragraph(f"* Таким образом свет обнаруж. корпускул.-волн. дуализм (проявл. как волна «электромаг. в.: дифракция, интерф.»). В {st('осталь', 'остальных')} случаях — как поток фотонов.")

# Section 2: Эффект Комптона
builder.add_paragraph(f"2. {ul('Эффект Комптона')}.", is_heading=True)
builder.add_paragraph("Фотон участвует в эл.-м. взаимодей., за счёт этого происходят такие процессы, как компт. рассеивание (фотон сталк. с e^- и меняет своё направ.). Обнаружено в 1923 г.")

builder.add_image(IMG_DIR / "01_compton_experiment.png", width_inches=INSERT_WIDTH_INCHES)

builder.add_paragraph("Эф. К. — это изменение «λ (ν)» падающего на вещ-во излучения при рассеив. его вещ-ом. В опыте было установ., что в рассеян. лучах наряду с излуч. первонач. длины «λ» содержат. также лучи с большей (λ'). Опыт показал:")
builder.add_paragraph("{box:Δλ = λ' - λ}  — зависит только от ∠θ.", space_before=125, space_after=125, keep_lines=True)

builder.add_paragraph("- Пусть на покоящ.-ся e^- падает фотон со своей энер. и импульсом:", keep_next=True, keep_lines=True)
builder.add_paragraph("Для e^-:", space_before=55, space_after=40, keep_next=True, keep_lines=True)
builder.add_paragraph("* Энергия e^- до столкновения:  E_e\u00A0=\u00A0m\u00A0·\u00A0c²;   после столкнов.:  {expr:E_e = c · {sqrt:p² + (m · c)²}}.")
builder.add_paragraph("* «p» «e^-» до столкнов.:  p_e\u00A0=\u00A00;   после столкнов.:  {expr:p = {frac:m · v/√(1 - v²/c²)}}.")

builder.add_paragraph("Для фотона:", space_before=55, space_after=40, keep_next=True, keep_lines=True)
builder.add_fraction_formula("* Энергия фотона до столкнов.:  E_ф\u00A0=\u00A0h\u00A0·\u00A0ν\u00A0=\u00A0", "h · c", "λ", right_text=";", space_before=125, space_after=60)
builder.add_fraction_formula("после столкн.:  E_ф'\u00A0=\u00A0h\u00A0·\u00A0ν'\u00A0=\u00A0", "h · c", "λ'", right_text=".", space_before=60, space_after=125)
builder.add_fraction_formula("* «p» фотона до столкн.:  p_ф\u00A0=\u00A0", "h · ν", "c", right_text="=\u00A0{frac:h/λ};", space_before=125, space_after=60)
builder.add_fraction_formula("после столкн.:  p_ф'\u00A0=\u00A0", "h · ν'", "c", right_text="=\u00A0{frac:h/λ'}.", space_before=60, space_after=125)

builder.add_image(IMG_DIR / "02_compton_momentum.png", width_inches=INSERT_WIDTH_INCHES)

builder.add_paragraph("* ЗСЭ:  {expr:m · c² + {frac:h · c/λ} = c · {sqrt:p² + (m · c)²} + {frac:h · c/λ'}}", space_before=125, space_after=125, keep_lines=True)
builder.add_paragraph("* ЗСИ (по теореме «cos»):", keep_next=True, keep_lines=True)
builder.add_paragraph("{expr:p² = ({frac:h/λ'})² + ({frac:h/λ})² - 2 · {frac:h · h/λ · λ'} · cos θ}   (1)", space_before=125, space_after=125, keep_lines=True)

builder.add_paragraph(f"{ul('Вывод формулы Комптона')}:", keep_next=True, keep_lines=True)
builder.add_paragraph("{expr:m · c² + {frac:h · c/λ} - {frac:h · c/λ'}}", space_before=125, space_after=60, keep_next=True, keep_lines=True)
builder.add_paragraph("{expr:= c · {sqrt:p² + (m · c)²}}   |\u00A0:\u00A0c", space_before=60, space_after=125, keep_lines=True)
builder.add_paragraph("{expr:(m · c + {frac:h/λ} - {frac:h/λ'})² = ({sqrt:p² + (m · c)²})²}", space_before=125, space_after=125, keep_lines=True)
builder.add_paragraph("{expr:(m · c)² + 2 · m · c · h · ({frac:1/λ} - {frac:1/λ'})}", space_before=125, space_after=60, keep_lines=True)
builder.add_paragraph("{expr:+ h² · ({frac:1/λ} - {frac:1/λ'})² = p² + (m · c)²}   (2)", space_before=60, space_after=125, keep_lines=True)
builder.add_paragraph("(2)\u00A0→\u00A0(1):   {expr:2 · m · c · h · ({frac:1/λ} - {frac:1/λ'})}", space_before=125, space_after=60, keep_next=True, keep_lines=True)
builder.add_paragraph("{expr:= {frac:2 · h²/λ · λ'} - {frac:2 · h²/λ · λ'} · cos θ}", space_before=60, space_after=125, keep_lines=True)
builder.add_paragraph("{expr:2 · m · c · h · {frac:λ' - λ/λ · λ'} = {frac:2 · h²/λ · λ'} · (1 - cos θ)}", space_before=125, space_after=125, keep_lines=True)
builder.add_paragraph("m\u00A0·\u00A0c\u00A0·\u00A0(λ'\u00A0-\u00A0λ)\u00A0=\u00A0h\u00A0·\u00A0(1\u00A0-\u00A0cos\u00A0θ)", space_before=55, space_after=55, keep_lines=True)

builder.add_paragraph("{box:λ' - λ = {frac:h/m · c} · (1 - cos θ)}", space_before=200, space_after=200, keep_lines=True)
builder.add_fraction_formula("λ_c\u00A0=\u00A0", "h", "m · c", right_text="— комптоновская «λ».", space_before=140, space_after=60, keep_next=True)
builder.add_paragraph("λ_c\u00A0=\u00A02,43\u00A0·\u00A010^-12\u00A0м\u00A0=\u00A02,43\u00A0пм.", space_before=55, space_after=100, keep_lines=True)

# Section 3: Строение атома
builder.add_paragraph("3. Строение атома.", is_heading=True)
builder.add_paragraph("- Модель Томсона и модель Резерфорда:", keep_next=True, keep_lines=True)

builder.add_image(IMG_DIR / "03a_thomson_atom.png", width_inches=INSERT_WIDTH_INCHES)

builder.add_paragraph("* По м. Резерфорда атом состоит из полож. заряжен. ядра, d которого 10^-15\u00A0— 10^-14\u00A0м, в области которого с лин. размер. 10^-10\u00A0м двигаются e^-, образуя e^- оболочку атома. Основная m сосред. в ядре, размер которого мал по срав. с размерами самого атома.")

builder.add_image(IMG_DIR / "03b_rutherford_atom.png", width_inches=INSERT_WIDTH_INCHES)

builder.add_paragraph(f"- Важный фактор о слож. струк-ре: было открытие линейчатых спектров (при нагреве до t°_выс пары любого хим. эл-та испускают свет, узкий пучок которого разлагается призмой на несколько разл. цветных пучков. {st('Сов-ть', 'Сов-сть')} разноцв. л. — линейч. спектр испускания. У каждого хим. эл-та он свой).")

builder.add_image(IMG_DIR / "04_line_spectrum.png", width_inches=INSERT_WIDTH_INCHES)

# Section 4: Постулаты Бора
builder.add_paragraph(f"4. {ul('Постулаты Бора')}.", is_heading=True)
builder.add_paragraph("Бор предположил, что излуч. обладает «λ (ν)», опред. из условия:  {expr:h · ν = E_m - E_n}.")
builder.add_paragraph("* Спектры позволяют судить об «ΔE» при различных процессах в атоме. Дискр. характер свидетельствует о дискр. уровнях энергии.")
builder.add_paragraph("* 1-ый постулат: сущ-ют стацион. сост. атома, находясь в кот. он не излуч. энергию. Этим стацион. сост. соответ. опред. орбиты, по кот. движ. «e^-». В стацион. сост. атома «e^-», двигаясь по круговой орб., должен иметь дискр. знач. момента «L», удовлет. условию:")
builder.add_paragraph("{box:L = m_e · v_n · r_n = n · {frac:h/2π}},   n\u00A0=\u00A01, 2, 3...", space_before=125, space_after=125, keep_lines=True)

builder.add_paragraph("* 2-ой постулат: при перех. атома из одного состоян. в другое испускается или поглощ. 1 фотон:")
builder.add_paragraph("{box:h · ν = E_m - E_n}", space_before=125, space_after=125, keep_lines=True)
builder.add_paragraph("Если E_m\u00A0>\u00A0E_n, то происх. испускание (излучен.), «e^-» перех. на более близкую к ядру орбиту; а если E_m\u00A0<\u00A0E_n — поглощение, «e^-» перех. на более удалён. от ядра орбиту.")

# Section 5: Опыт Франка — Герца
builder.add_paragraph(f"5. {ul('Опыт Франка — Герца')}.", is_heading=True)
builder.add_paragraph("* Постулаты Бора о сущ-и стацион. сост. в атомах нашли подтвер. в опытах Франка — Герца. Изучались столкнов. «e^-» с атомами (перв. опыты на парах ртути).")

builder.add_image(IMG_DIR / "05_franck_hertz_setup.png", width_inches=INSERT_WIDTH_INCHES)

builder.add_paragraph("* «e^-» разгон. в обл. 1, в обл. 2 соудар. с парами ртути и достигают анода.")
builder.add_paragraph("* «e^-», встреч. на своём пути атомы ртути, испыт. 2 типа соудар.: упругие (1) E_e\u00A0=\u00A0const, меняется направ.) и неупругие (2) E_e передаётся атомам ртути).")

builder.add_image(IMG_DIR / "06_franck_hertz_curve.png", width_inches=INSERT_WIDTH_INCHES)

builder.add_paragraph("* При Δφ\u00A0<\u00A04,86\u00A0В: «e^-» упруго сталк. с атомами ртути.")
builder.add_paragraph("* При Δφ\u00A0=\u00A04,86\u00A0В: соударения — неупруг. ⇒ ток резко падает.")
builder.add_paragraph("* При передаче «E» атом ртути перех. в возбуж. состояние.")

# Save docx & export PDF
builder.save(DOCX_OUT)
print("Converting to PDF...")
PdfConverter.docx_to_pdf(DOCX_OUT, PDF_OUT)

print(f"=== Build complete for Attempt {attempt_n}! ===")
