# Auto_Conspect V2 — Модульный генератор рукописных конспектов

Процедурная послойная генерация рукописных конспектов на строгой сетке **5×5 мм** под формат тетрадного листа **B5** (`145 × 202.1 мм`) с использованием вариативного шрифта **`BOCHKAS_Pro_VF.ttf` (weight 500)**, OpenType-стыковок букв (`calt`/`liga`/`kern`), монохромных схем (`#000000`, 300 DPI) и кэширования отдельных блоков-«пазлов».

## Архитектура директорий

```text
Auto_Conspect/
├── Conspect_REFERENCES/                        # Входящие фото/сканы лекций
├── Conspect_RESULT/
│   └── Conspect_RESULT--attempt_N/             # Итоговые Конспект_attempt_N.{docx,pdf}
└── Conspect_SETTINGS/
    ├── Conspect_CORE/CORE.docx                 # Эталонная геометрия листа B5 (8220×11460 twips)
    ├── Conspect_FONT/BOCHKAS_Pro_VF.ttf        # Вариативный рукописный шрифт (wght=500)
    ├── Conspect_GOLD/attempt_14/               # Эталонный снимок V2
    ├── Conspect_MD/                            # Компактные инструкции V2 (3 файла)
    │   ├── 00_RULES_CARD.md                    # Карточка жёстких правил и чисел
    │   ├── 01_manifest_and_dsl.md              # Схема manifest.json + DSL схем и таблиц
    │   └── 02_lessons_v2.md                    # Ключевые технические факты V2
    ├── Conspect_OUTDATED_REFERENCES/           # Архив обработанных материалов
    ├── Conspect_RENDER/
    │   └── Conspect_RENDER--attempt_N/         # Модульная сборка попытки N
    │       ├── manifest.json                   # Декларативное описание блоков конспекта
    │       ├── blocks_meta.json                # Хэши и размеры блоков в клетках
    │       ├── layout.json                     # Раскладка блоков по клеткам страниц
    │       ├── Conspect_RENDER--blocks/        # Кэш отдельных PNG-блоков (300 DPI)
    │       └── Conspect_RENDER--pages/         # Готовые собранные страницы B5 (300 DPI)
    ├── Conspect_SYMBOL_BANK/
    │   └── bochkas_pro_vf_audit.json           # Аудит 481 нативного глифа BOCHKAS_Pro_VF
    ├── Conspect_TEST--DIR/                     # Единый V2-движок (6 скриптов + тесты)
    │   ├── run_conspect.py                     # Универсальный CLI-раннер
    │   ├── v2_grid_engine.py                   # Chrome CDP рендерер + сетка 5×5 мм + DOCX/PDF
    │   ├── v2_graphics.py                      # StrokeEngine-перо + JSON DSL схем и таблиц
    │   ├── qa_audit_v2.py                      # 7-ступенчатый QA-аудит (вкл. пустоты ≤ 10%)
    │   ├── stroke_engine.py                    # 2× LANCZOS монохромные рукописные штрихи
    │   ├── stroke_audit.py                     # Измерение толщины штрихов (Zhang-Suen + EDT)
    │   ├── rules_lock.json                     # Единый источник констант V2
    │   └── tests/test_v2_pipeline.py           # Автотесты V2
    └── USER_SETTINGS.default.txt               # Пользовательские параметры по умолчанию
```

## Быстрый запуск (1 команда)

```bash
PY=Conspect_SETTINGS/Conspect_TEST--DIR/.venv/bin/python3
RUN=Conspect_SETTINGS/Conspect_TEST--DIR/run_conspect.py

# 1. Получить номер следующей попытки и создать папки
$PY $RUN --next

# 2. Заполнить Conspect_RENDER--attempt_N/manifest.json и собрать конспект + QA
$PY $RUN --attempt N

# 3. Точечно пересобрать один изменённый блок (~5 сек)
$PY $RUN --attempt N --only b01_title

# 4. После QA PASS 7/7 — заархивировать исходники из Conspect_REFERENCES
$PY $RUN --attempt N --archive
```

## Контроль качества (`qa_audit_v2.py`)
- **G01** — строгая привязка всех блоков к целым клеткам 5×5 мм от `(0, 0)`.
- **G02** — `0` коллизий по сетке и по чернилам между блоками.
- **G03** — безопасные поля листа (`L ≥ 9.5`, `R ≥ 1.5`, `T ≥ 6.0`, `B ≥ 4.0 мм`).
- **G04** — 100% монохром `RGBA(0, 0, 0, alpha)` во всех блоках и страницах.
- **G05** — паритет толщины штрихов схем/формул с `BOCHKAS_Pro_VF (wght=500)`.
- **G06** — пустое пространство на нефинальных страницах **`≤ 10%`** (`area_fill ≥ 90%`, `v_fill ≥ 90%`).
- **G07** — соответствие `.docx` и экспортированного Apple Pages `.pdf` формату B5 без пустых страниц.
