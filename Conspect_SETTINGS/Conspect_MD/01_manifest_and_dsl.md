# Схема `manifest.json` и декларативный DSL схем/таблиц (V2)

`manifest.json` — JSON-массив блоков в папке `Conspect_SETTINGS/Conspect_RENDER/Conspect_RENDER--attempt_N/`.
Раннер `run_conspect.py` сам заполняет дефолты (`id`, `col: 2`, `w_cells: 26`, отступ подпунктов `"- "` = `3.5 мм`, высоту строк с дробями `2.5` клетки, `keep_with_next` на заголовках).

## 1. Типы блоков

| `kind` | Обязательные поля | Полезные опции |
| :--- | :--- | :--- |
| `title` | `text` | `font_size_pt` (`36`), `center_underline` (`true`), `gap_after` (`1`) |
| `heading` | `text` | `keep_with_next` (`true`), `font_size_pt` (`33`), `single_line` |
| `paragraph` | `text` | `single_line` (`true` — автоподгон в 1 строку без висячего слова), `gap_after` (`0`), `col`, `w_cells` |
| `formula` | `expr` | `boxed` (`true/false`), `align` (`center/left`), `min_h_cells` (`5`), `underbrace_target`, `underbrace_label` |
| `row_pair` | `left` (массив), `right` (массив) | Ставит два столбца блоков на одну строку сетки; экономит пустое место справа |
| `diagram` | `spec` (JSON DSL) или `builder` | `w_cells`, `col`, `gap_after` |
| `table` | `headers`, `rows` | `col_widths` (сумма = `26`), `font_size_pt` (`27.5`), `row_h_cells` (`3`) |

## 2. Инлайн-разметка текста и формул
- `_{индекс}`, `^{степень}` — подстрочный и надстрочный индекс (Unicode `₀–₉` и `²` запрещены).
- `{u:текст}` — живое рукописное подчёркивание (`StrokeEngine`).
- `{s:слово}` — одиночный тонкий диагональный штрих зачёркивания (`0–2` на конспект).
- `{frac:числ|знам}` — дробь с рукописной чертой.
- `{sqrt:выраж}` и `{sqrtfrac:числ|знам}` — обычный и высокий корень над дробью.
- `{math:выраж}` — неразрывный фрагмент формулы (не рвётся при переносе строки).

## 3. Декларативный DSL диаграмм (`kind: "diagram"`)
Все координаты в клетках `5 × 5 мм` от `(0, 0)` внутри блока. Движок автоматически делает **2-Pass Z-Index** (сначала геометрия, потом все подписи поверх).

```json
{
  "kind": "diagram",
  "w_cells": 10,
  "spec": {
    "w_cells": 10,
    "h_cells": 8,
    "items": [
      {"type": "arrow", "p0": [1.4, 7.2], "p1": [1.4, 0.5]},
      {"type": "arrow", "p0": [1.2, 3.2], "p1": [9.2, 3.2]},
      {"type": "func_curve", "x0": 1.4, "x1": 7.8, "y0": 3.2, "amp": 1.7, "fn": "cos", "cycles": 1.0},
      {"type": "dashed", "p0": [7.8, 1.5], "p1": [7.8, 6.9]},
      {"type": "arrow", "p0": [1.5, 6.9], "p1": [7.7, 6.9], "double": true, "style": "aux"},
      {"type": "label", "text": "ξ", "at": [1.1, 0.6], "anchor": "tr", "math": true},
      {"type": "label", "text": "λ", "at": [4.6, 6.6], "anchor": "bc", "math": true}
    ]
  }
}
```

Примитивы `items`:
- `line`: `p0`, `p1`, `style` (`main|aux`)
- `arrow`: `p0`, `p1`, `double` (`bool`), `style`, `head_px` (`15`)
- `dashed`: `p0`, `p1`, `dash_px` (`14`), `gap_px` (`11`)
- `curve`: `pts` (`[[x,y], ...]`) — гладкий сплайн Catmull-Rom
- `func_curve`: `x0`, `x1`, `y0`, `amp`, `fn` (`sin|cos|exp`), `cycles`, `phase`, `decay`, `style`
- `circle`: `c` (`[cx,cy]`), `r` (в клетках), `style`
- `rect`: `box` (`[x0,y0,x1,y1]`), `style`
- `hatch_wall`: `x`, `y0`, `y1`, `side` (`1|-1`)
- `dot`: `c` (`[cx,cy]`), `r_px` (`4.8`)
- `label`: `text`, `at` (`[x,y]`), `anchor` (`tl|tc|tr|cl|cc|cr|bl|bc|br`), `size` (`27`), `underline`, `math`

## 4. Рукописная таблица (`kind: "table"`)
```json
{
  "kind": "table",
  "headers": ["Тип волны", "Скорость"],
  "col_widths": [13, 13],
  "rows": [
    ["Продольная", "v = {sqrtfrac:E|ρ}"],
    ["Поперечная", "v = {sqrtfrac:G|ρ}"]
  ]
}
```

## 5. Полезные флаги CLI `run_conspect.py`
- `--next` — узнать следующий номер `attempt_N` и создать подпапки сборки.
- `--attempt N` — полная сборка + кэшированный рендер + `.docx`/`.pdf` + компактный QA.
- `--only b01_title b14_diag` — принудительно перерендерить только указанные блоки (~5 с).
- `--fast` — черновой прогон без экспорта PDF через Apple Pages.
- `--force` — очистить кэш блоков и перерендерить всё с нуля.
- `--archive` — перенести обработанные файлы из `Conspect_REFERENCES/` в архив (только при `QA PASS`).
- `--debug-grid <dir>` — сохранить визуальные листы с наложенной синей сеткой 5×5 мм и рамками блоков.
