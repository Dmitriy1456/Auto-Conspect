# Auto_Conspect

Автоматизированный генератор реалистичных рукописных конспектов лекций (`.docx` и `.pdf`) по фотографиям, сканам, скриншотам и презентациям.

Проект объединяет типографику на базе рукописного шрифта **`BOCHKAS`**, процедурный рендеринг формул и схем в монохромном чёрном (`#000000`), имитацию живого почерка (`HUMANIZE_LEVEL`, плавающий левый край `left_drift`, нажим штриха в `StrokeEngine`, помарки и подчёркивания) и многоступенчатый автоматический аудит качества (`preflight_check.py` + `qa_audit.py`).

---

## Содержание

- [Возможности](#возможности)
- [Требования](#требования)
- [Быстрый старт](#быстрый-старт)
- [Как сделать автоконспект](#как-сделать-автоконспект)
- [Разметка текста и формул](#разметка-текста-и-формул)
- [Настройка имитации почерка](#настройка-имитации-почерка)
- [Структура репозитория](#структура-репозитория)
- [Тесты и документация](#тесты-и-документация)

---

## Возможности

- **Рукописный набор текста** в шаблоне `CORE.docx` (`8220×11460 twips`, кегль `34 pt`, шрифт `BOCHKAS`) с микровариациями интерлиньяжа, ширины пробелов и плавающим левым краем абзацев (`left_drift`).
- **Рендеринг математических формул** (`FormulaRenderer`, масштаб `SCALE = 8.0` / `576 DPI`): многоэтажные дроби, корни, векторы, греческие символы из `Conspect_SYMBOL_BANK/`, рамки выделения и подгонка базовой линии.
- **Процедурные схемы, графики и таблицы** (`DiagramBuilder` + `StrokeEngine`): единый стандарт ширины `2800 px`, паритет толщины штриха с растром текста `BOCHKAS` (`1.42 pt` при `300 DPI`) и чистый монохром `(0, 0, 0, alpha)`.
- **Контроль качества (31 проверка)**: статический линтер `preflight_check.py` до сборки и полный аудит готовых `.docx`/`.pdf` в `qa_audit.py` (`D01–D24`, `D30–D36`).

---

## Требования

- **macOS** и установленное приложение **Apple Pages** — экспорт `.docx` → `.pdf` выполняется через AppleScript (`PdfConverter.docx_to_pdf`).
- **Python 3.9+** (разработка и тесты на `Python 3.9.6`).
- Системно установленный шрифт **`BOCHKAS.ttf`** из `Conspect_SETTINGS/Conspect_FONT/BOCHKAS.ttf` (нужно открыть и установить в «Книге шрифтов» / Font Book, чтобы Apple Pages не подменял его на `TimesNewRomanPSMT`).
- Python-зависимости:
  - `python-docx`
  - `Pillow`
  - `numpy`
  - `pymupdf`

---

## Быстрый старт

### 1. Скачивание репозитория

```bash
git clone https://github.com/Dmitriy1456/Auto-Conspect.git
cd Auto-Conspect
```

*(Либо скачайте ZIP-архив со страницы репозитория на GitHub и распакуйте его.)*

### 2. Установка шрифта

Откройте файл `Conspect_SETTINGS/Conspect_FONT/BOCHKAS.ttf` двойным кликом в Finder и нажмите **«Установить шрифт»** в приложении «Книга шрифтов» (Font Book).

### 3. Создание виртуального окружения и установка пакетов

```bash
cd Conspect_SETTINGS/Conspect_TEST--DIR
python3 -m venv .venv
source .venv/bin/activate
pip install python-docx Pillow numpy pymupdf
```

### 4. Проверка окружения (тест сборки на эталонном примере)

Вы можете сразу запустить сборку и аудит эталонного конспекта `attempt_11` (по электромагнитным волнам):

```bash
python preflight_check.py build_conspect_attempt11.py generate_emw_illustrations.py
python build_conspect_attempt11.py
ATTEMPT_N=11 python qa_audit.py
```

Готовые файлы появятся в `Conspect_RESULT/Conspect_RESULT--attempt_11/`:
- `Конспект_attempt_11.docx`
- `Конспект_attempt_11.pdf`

---

## Как сделать автоконспект

Ниже — пошаговый цикл создания нового конспекта по вашим материалам.

### Шаг 1. Подготовьте входные материалы
Поместите фотографии, сканы, скриншоты или PDF лекции в папку в корне проекта:

```text
Auto_Conspect/Conspect_REFERENCES/
```

Определите следующий номер попытки `N` (например, `12`, если в `Conspect_RESULT/` уже есть `attempt_11`).

### Шаг 2. Сгенерируйте иллюстрации и схемы (если они есть в лекции)
Создайте генератор схем в `Conspect_SETTINGS/Conspect_TEST--DIR/` по аналогии с `generate_emw_illustrations.py` или `generate_oscillations_illustrations.py`, используя `DiagramBuilder` и `StrokeEngine`:
- 1 схема = 1 отдельный PNG (коллажи не используются);
- ширина холста `CANVAS_W = 2800 px` (`SCALE = 8.0`);
- цвет строго `#000000`;
- подписи `>= 24 pt`, числа на осях `>= 20 pt`, индексы `>= 18 pt`.

Сгенерированные PNG и JSON-метаданные сохраняются в `Conspect_SETTINGS/Conspect_IMG/Conspect_IMG--attempt_<N>/`.

### Шаг 3. Опишите структуру конспекта в скрипте сборки
Создайте скрипт `Conspect_SETTINGS/Conspect_TEST--DIR/build_conspect_attempt<N>.py` по образцу `build_conspect_attempt11.py`:

```python
from pathlib import Path
from docx.enum.text import WD_ALIGN_PARAGRAPH
from conspect_engine import HUMANIZE, HUMANIZE_LEVEL, IMG_ROOT, RESULT_DIR
from left_drift import ParaSpec, run_left_drift_pipeline

attempt_n = 12
IMG_DIR = IMG_ROOT / f"Conspect_IMG--attempt_{attempt_n}"
RES_DIR = RESULT_DIR / f"Conspect_RESULT--attempt_{attempt_n}"
SCRATCH_BASE = Path("/tmp") / f"attempt{attempt_n}_baseline"

IMG_DIR.mkdir(parents=True, exist_ok=True)
RES_DIR.mkdir(parents=True, exist_ok=True)

DOCX_OUT = RES_DIR / f"Конспект_attempt_{attempt_n}.docx"
PDF_OUT = RES_DIR / f"Конспект_attempt_{attempt_n}.pdf"

specs = [
    ParaSpec("Тема лекции.", is_heading=True, align=WD_ALIGN_PARAGRAPH.CENTER, space_before=0, space_after=8, keep_next=True, keep_lines=True),
    ParaSpec("Основной текст с формулой {expr:E = {frac:h c/λ}}.", space_before=20, space_after=20),
    ParaSpec("", image_path=str(IMG_DIR / "01_scheme.png")),
]

if __name__ == "__main__":
    run_left_drift_pipeline(specs, attempt_n, DOCX_OUT, PDF_OUT, IMG_DIR, SCRATCH_BASE)
```

### Шаг 4. Проверьте разметку до сборки (`preflight_check.py`)
Запустите статический линтер, чтобы заранее отловить неподдерживаемые глифы, незакрытые скобки, лишние пробелы перед знаками препинания и сырые токены:

```bash
python preflight_check.py build_conspect_attempt<N>.py
```

Ожидаемый результат: `PREFLIGHT PASS: 0 issues ...`

### Шаг 5. Соберите `.docx` и экспортируйте `.pdf`

```bash
python build_conspect_attempt<N>.py
```

Скрипт соберёт `Конспект_attempt_<N>.docx`, автоматически применит алгоритм плавающего левого края (`left_drift.py`) и экспортирует `Конспект_attempt_<N>.pdf` через Apple Pages.

### Шаг 6. Запустите аудит качества (`qa_audit.py`)

```bash
ATTEMPT_N=<N> python qa_audit.py /tmp/attempt_<N>_pages
```

Второй необязательный аргумент указывает папку, куда будут сохранены PNG-рендеры страниц (`150 DPI`) для визуальной проверки.
Цель — **`ALL PASS: 31/31`** (проверки `D01–D24` и `D30–D36`).

### Шаг 7. Архивация исходников
После успешной проверки перенесите обработанные материалы из `Conspect_REFERENCES/` в `Conspect_SETTINGS/Conspect_OUTDATED_REFERENCES/Conspect_OUTDATED_REFERENCES--attempt_<N>/` (для этого в `conspect_engine.py` также предусмотрен `RunManager.archive_references(attempt_n)`).

---

## Разметка текста и формул

В строках `ParaSpec` поддерживаются встроенные теги:

| Тег | Назначение | Пример |
|---|---|---|
| `{frac:num/den}` | Двухэтажная дробь | `{frac:dq/dt}` |
| `{sqrt:expr}` | Квадратный корень | `{sqrt:{sym:epsilon}{sym:epsilon}_0}` |
| `{sqrtfrac:num/den}` | Корень над дробью | `{sqrtfrac:µµ_0/{sym:epsilon}{sym:epsilon}_0}` |
| `{expr:...}` | Атомарное строчное выражение (единый PNG) | `{expr:j = {frac:I/S}}` |
| `{box:...}` | Выражение в рукописной рамке | `{box:w = w_э + w_м}` |
| `{vec:X}` | Вектор со стрелкой сверху | `{vec:E}`, `{vec:j}` |
| `{sym:name}` | Символ из банка (`epsilon`, `alpha`, `n`, `rho`, `approx`, `up`, `down`, `oint`) | `{sym:epsilon}_0` |
| `{uline:слово}` | Рукописное подчёркивание слова | `{uline:Свойства}` |
| `{strike:ошибка\|испр}` | Аккуратное зачёркивание описки с исправлением | `{strike:поток\|плотность}` |
| `_` и `^` | Нижние и верхние индексы (для сложных используйте `{...}`) | `E^2`, `w_э`, `10^{-12}` |

---

## Настройка имитации почерка

Базовые параметры задаются в `Conspect_SETTINGS/USER_SETTINGS.default.txt` и `Conspect_SETTINGS/Conspect_TEST--DIR/rules_lock.json`.
Чтобы переопределить настройки без изменения системных файлов, создайте файл:

```text
Conspect_SETTINGS/Conspect_USER_SETTINGS.txt
```

Также интенсивность гуманизации можно задавать через переменную окружения `HUMANIZE_LEVEL` (от `0.0` — максимально ровно, до `1.0` — максимум живых вариаций; по умолчанию `0.6`):

```bash
HUMANIZE_LEVEL=0.6 python build_conspect_attempt<N>.py
```

---

## Структура репозитория

```text
Auto_Conspect/
├── README.md
├── Conspect_REFERENCES/                 # Входящие фото, сканы и PDF для обработки
├── Conspect_RESULT/                     # Готовые конспекты по попыткам
│   └── Conspect_RESULT--attempt_<N>/
│       ├── Конспект_attempt_<N>.docx
│       └── Конспект_attempt_<N>.pdf
└── Conspect_SETTINGS/
    ├── USER_SETTINGS.default.txt        # Настройки пользователя по умолчанию
    ├── Conspect_CORE/CORE.docx          # Эталонный шаблон страницы
    ├── Conspect_FONT/BOCHKAS.ttf        # Рукописный шрифт проекта
    ├── Conspect_IMG/                    # Сгенерированные схемы, формулы и метаданные
    ├── Conspect_GOLD/attempt_11/        # Эталонный прогон (300 DPI + отчёты аудита)
    ├── Conspect_OUTDATED_REFERENCES/    # Архив обработанных исходников по попыткам
    ├── Conspect_SYMBOL_BANK/            # Банк глифов/операторов и bochkas_glyph_audit.json
    ├── Conspect_MD/                     # Подробная документация и реестр дефектов (00..07)
    └── Conspect_TEST--DIR/              # Движок, генераторы, линтер, аудит и тесты
        ├── rules_lock.json              # Единый источник констант и порогов QA
        ├── conspect_engine.py           # Сборка DOCX, FormulaRenderer, экспорт PDF
        ├── stroke_engine.py             # Процедурный рендер штрихов с нажимом
        ├── left_drift.py                # Пайплайн плавающего левого края
        ├── generate_illustrations.py    # Базовый DiagramBuilder и генераторы схем
        ├── build_conspect_attempt11.py  # Актуальный пример сборки конспекта
        ├── preflight_check.py           # Линтер исходных строк до сборки
        ├── qa_audit.py                  # Полный аудит (31 проверка D01–D24, D30–D36)
        ├── stroke_audit.py              # Замер толщины штрихов на 300 DPI растре
        └── tests/regression/            # Регрессионные unittest-тесты
```

---

## Тесты и документация

Запуск регрессионных тестов движка (из `Conspect_SETTINGS/Conspect_TEST--DIR/`):

```bash
python -m unittest discover -s tests/regression
```

Подробная внутренняя спецификация (типографика, `StrokeEngine`, алгоритмы `left_drift`, калибровка штрихов и история исправления дефектов `D01–D36`) находится в директории [`Conspect_SETTINGS/Conspect_MD/`](Conspect_SETTINGS/Conspect_MD/00_RULES_CARD.md).
