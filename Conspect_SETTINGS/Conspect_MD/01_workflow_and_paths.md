Версия: 2.0 | Дата: 2026-11-27 | Заменяет: v1.0 (исправлены относительные пути, путь к `Conspect_REFERENCES/` и размеры шрифтов из `rules_lock.json`)

# Жизненный цикл задачи, пути и структура файлов

## 1. Структура каталогов проекта (`Auto_Conspect/`)

- **Корень проекта (`../../`)**:
  - `Conspect_REFERENCES/` — входящие фото/PDF от пользователя (в корне проекта; должна быть пустой после успешной сборки).
  - `Conspect_RESULT/Conspect_RESULT--attempt_<N>/` — итоговые `Конспект_attempt_<N>.docx` и `Конспект_attempt_<N>.pdf`.
  - Служебные и временные скрипты в корне проекта оставлять **запрещено**. Для промежуточных рендеров страниц (`page_1.png`...) используйте директорию `scratch/` внутри папки артефактов беседы.
- **`Conspect_SETTINGS/` (`../`)**:
  - `Conspect_CORE/CORE.docx` — эталонный шаблон страницы (`8220×11460 twips`, `411.0×573.0 pt`, шрифт `BOCHKAS`).
  - `Conspect_FONT/BOCHKAS.ttf` — рукописный шрифт проекта (`../Conspect_SYMBOL_BANK/bochkas_glyph_audit.json` хранит список поддерживаемых глифов).
  - `Conspect_IMG/Conspect_IMG--attempt_<N>/` — пронумерованные PNG-рисунки и отрендеренные `formula_*.png` / `trace_*.png`.
  - `Conspect_MD/` — документация и инструкции проекта ([00_RULES_CARD.md](00_RULES_CARD.md), `00`..`07`).
  - `Conspect_OUTDATED_REFERENCES/Conspect_OUTDATED_REFERENCES--attempt_<N>/` — архив использованных референсов и копия зафиксированных правил.
  - `Conspect_TEST--DIR/` — рабочие скрипты и единственный источник констант `rules_lock.json`:
    - `rules_lock.json` — все константы размеров, полей, порогов QA и `HUMANIZE`.
    - `stroke_engine.py` — единый монохромный 2× рендер штрихов (`StrokeEngine`).
    - `conspect_engine.py` — `FormulaRenderer`, `TextPostProcessor`, `DocxConspectBuilder`, `PdfConverter`.
    - `generate_illustrations.py` — базовый генератор полноширинных схем (`W = 2800 px`, `SCALE = 8.0`) и `DiagramBuilder`.
    - `preflight_check.py` — линтер исходных строк до сборки.
    - `qa_audit.py` — программный аудит `D01–D24` (`ALL PASS: 24/24`).
    - `tests/regression/` — регрессионные тесты по `D01–D24`, золотым строкам парсера и `rules_lock.json`.

## 2. Правило доработки существующей попытки (In-Place)

Если пользователь просит исправить или доработать конкретную попытку (например, `attempt_5`):
- **Не создавайте новую `attempt_6`**.
- Удаляйте устаревшие PNG внутри `../Conspect_IMG/Conspect_IMG--attempt_<N>/` и перегенерируйте их актуальным набором, перезаписывайте `../../Conspect_RESULT/Conspect_RESULT--attempt_<N>/Конспект_attempt_<N>.docx` и `.pdf` на месте.
- Исходные фото для проверки берите из `../Conspect_OUTDATED_REFERENCES/Conspect_OUTDATED_REFERENCES--attempt_<N>/`.

## 3. Пропорции и стандарты сборочного конвейера

- **Единый стандарт иллюстраций**: только полноширинные одиночные схемы (`CANVAS_W = 2800 px`, вставка `4.861"` = `350.0 pt`, `SCALE = 8.0 px/pt`, широкие схемы `>= 2.5:1` строго на `100%` ширины), без 2-колоночных коллажей.
- **Качество текста в формулах и на схемах**: `scale = 8.0` (`576 DPI`), минимальная толщина штриха `13 px` (`1.625 pt >= 1.60 pt`), заголовки `240 px` (`30 pt`), подписи `232 px` (`29 pt`, на странице строго `>= 24 pt`), индексы `180–184 px` (`22.5–23 pt`, на странице строго `>= 18 pt`).
- **Обязательный финал**: `preflight_check.py` → сборка и экспорт через Apple Pages → `qa_audit.py` (`ALL PASS: 24/24`) → визуальная инспекция ([05_quality_control.md](05_quality_control.md)).
