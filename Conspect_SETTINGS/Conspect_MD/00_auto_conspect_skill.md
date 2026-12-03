---
name: auto-conspect
description: Автоматизированная генерация реалистичных рукописных конспектов лекций (.docx и .pdf) по фотографиям, сканам, скриншотам и презентациям в проекте Auto_Conspect.
---
Версия: 2.1 | Дата: 2026-12-03 | Заменяет: v2.0 (обновлён индекс под v1.3.0: +60% кегль таблиц, случайное живое выравнивание ячеек и аудит `D01–D24, D30–D36`)

**ПЕРВОЕ ДЕЙСТВИЕ: прочитать [00_RULES_CARD.md](00_RULES_CARD.md) и [07_lessons_learned.md](07_lessons_learned.md) целиком.**

# Навык Auto_Conspect: Генерация рукописных конспектов

Этот навык регламентирует полный цикл работы с проектом `Auto_Conspect`: от распознавания входных изображений в `../../Conspect_REFERENCES/` до контроля качества готового `.pdf` (`qa_audit.py` + визуальная проверка).

## Архитектура проекта и рабочие файлы
Все актуальные правила разнесены по модулям в текущей директории (`Conspect_SETTINGS/Conspect_MD/`):
0. [00_RULES_CARD.md](00_RULES_CARD.md) — короткая памятка запретов, чисел из `rules_lock.json` и приоритетов (`<= 60` строк).
1. [01_workflow_and_paths.md](01_workflow_and_paths.md) — структура каталогов, именование `attempt_N`, пересборка в месте (in-place) и архивация референсов.
2. [02_docx_and_typography.md](02_docx_and_typography.md) — `CORE.docx` (`8220×11460 twips`), цвет `#000000`, предотвращение `TimesNewRomanPSMT`, неотрицательный джиттер полей, правила пунктуации, степеней `^` и `S"`.
3. [03_handdrawn_images.md](03_handdrawn_images.md) — единый масштаб `SCALE = 8.0` (`W = 2800 px`), паритет толщины штриха (`>= 1.60 pt` / `13 px`), крупный шрифт (`>= 24 pt` / `232 px` на странице), запрет коллажей (1 схема = 1 PNG), `DiagramBuilder` и монохром `#000000`.
4. [04_tables_and_schemes.md](04_tables_and_schemes.md) — `FormulaRenderer` (`scale = 8.0`, `y_mid = 10.10 pt`, `getlength()` кернинг индексов, `{sqrt:...}`, `{expr:...}`, `{box:...}`, правила `\u00A0`), полноширинные таблицы (`>= 38.0 pt`, `+60%` шрифт, естественное случайное выравнивание в ячейках) и `w:line="270"`.
5. [05_quality_control.md](05_quality_control.md) — обязательный протокол QA-проверки (`preflight_check.py`, `qa_audit.py` D01–D24, D30–D36 `ALL PASS: 31/31` и визуальная инспекция).
6. [06_human_imitation.md](06_human_imitation.md) — словарь `HUMANIZE` (загружается из `../Conspect_TEST--DIR/rules_lock.json`), `HUMANIZE_LEVEL`, правила `seed`, амплитуды живого письма и жёсткие инварианты.
7. [07_lessons_learned.md](07_lessons_learned.md) — реестр дефектов `D01–D24`, факты о поведении Apple Pages и история попыток.

## Быстрый старт (Чек-лист)
1. Прочитать [00_RULES_CARD.md](00_RULES_CARD.md) и [07_lessons_learned.md](07_lessons_learned.md) целиком и пересказать ключевые ограничения.
2. Проверить входные материалы в `../../Conspect_REFERENCES/` (или в `../Conspect_OUTDATED_REFERENCES/Conspect_OUTDATED_REFERENCES--attempt_N/` при доработке in-place).
3. Прочитать каждый референс целиком, сверить формулы, обозначения (`S'`, `S"`, индексы, степени `^`), геометрию схем и все детали.
4. При доработке существующей попытки — модифицировать её **in-place**, не плодя `attempt_N+1` без прямого запроса пользователя.
5. Запустить `preflight_check.py` до сборки и регрессионные тесты `tests/regression/` после правок движка.
6. Сгенерировать иллюстрации, собрать `.docx` и экспортировать `.pdf` через Apple Pages.
7. Провести полный аудит `qa_audit.py` (`ALL PASS: 31/31`) и визуальную инспекцию страниц (`150 DPI` в `scratch/`).
8. Перенести исходники из `../../Conspect_REFERENCES/` в `../Conspect_OUTDATED_REFERENCES/Conspect_OUTDATED_REFERENCES--attempt_N/` только после зелёной сдачи.
