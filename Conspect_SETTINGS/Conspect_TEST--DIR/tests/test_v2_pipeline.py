"""
Auto_Conspect V2 Pipeline Automated Tests.
Run with:
  Conspect_SETTINGS/Conspect_TEST--DIR/.venv/bin/python3 Conspect_SETTINGS/Conspect_TEST--DIR/tests/test_v2_pipeline.py
"""

import json
import sys
import unittest
from pathlib import Path

import numpy as np

TEST_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TEST_DIR))

from stroke_audit import measure_stroke_on_gray
from v2_grid_engine import (
    CELL_MM,
    FONT_STROKE_PT,
    FONT_VF_PATH,
    GRID_COLS,
    GRID_ROWS,
    ChromeBlockRenderer,
    RunManagerV2,
    hyphenate_russian_word,
    markup_to_html,
    normalize_manifest,
)
from v2_graphics import render_diagram_spec, render_table_block
from run_conspect import preflight_manifest
from qa_audit_v2 import run_audit


class TestV2Core(unittest.TestCase):
    def test_font_and_grid_constants(self):
        self.assertTrue(FONT_VF_PATH.exists(), "BOCHKAS_Pro_VF.ttf must exist")
        self.assertFalse((FONT_VF_PATH.parent / "BOCHKAS.ttf").exists(), "Legacy BOCHKAS.ttf must be removed")
        self.assertEqual(CELL_MM, 5.0)
        self.assertEqual(GRID_COLS, 29)
        self.assertEqual(GRID_ROWS, 40)

    def test_typography_cyrillic_zero_latin_punct_plus4(self):
        html = markup_to_html("Волны A cos(x), да! нет?", seed=42)
        # Cyrillic word 'Волны' must stay intact inside one run without per-letter splitting
        self.assertIn("Волны", html)
        # Latin wrapped in class="lat" (+4%)
        self.assertIn('<span class="lat">cos</span>', html)
        # Punctuation wrapped in punc / punc-tall (+4%)
        self.assertIn('<span class="punc">,</span>', html)
        self.assertIn('<span class="punc-tall">!</span>', html)
        self.assertIn('<span class="punc-tall">?</span>', html)

    def test_russian_hyphenation(self):
        self.assertIn("\u00AD", hyphenate_russian_word("распространение"))
        self.assertEqual(hyphenate_russian_word("волн"), "волн")
        self.assertEqual(hyphenate_russian_word("распрост-ся"), "распрост-ся")

    def test_normalize_minimal_manifest(self):
        minimal = [
            {"kind": "title", "text": "Тест."},
            {"kind": "heading", "text": "• Раздел:"},
            {"kind": "paragraph", "text": "- Определение с {frac:a|b}."},
            {"kind": "formula", "expr": "v = {frac:ω|k}", "boxed": True},
        ]
        norm = normalize_manifest(minimal)
        self.assertEqual(len(norm), 4)
        self.assertTrue(norm[0]["keep_with_next"])
        self.assertTrue(norm[1]["keep_with_next"])
        self.assertEqual(norm[2]["col"], 2)
        self.assertEqual(norm[2]["w_cells"], 26)
        self.assertEqual(norm[2]["hanging_indent_mm"], 3.5)
        self.assertEqual(norm[2]["line_cells"], 2.5)
        self.assertEqual(preflight_manifest(norm), [])

    def test_preflight_catches_errors(self):
        bad = normalize_manifest([
            {"id": "x1", "kind": "paragraph", "text": "v₁ = 0"},
            {"id": "x1", "kind": "paragraph", "text": "{sym:alpha}"},
            {"id": "x2", "kind": "paragraph", "text": "{u:unclosed"},
            {"id": "x3", "kind": "paragraph", "text": "ok", "col": 25, "w_cells": 10},
        ])
        errs = preflight_manifest(bad)
        self.assertGreaterEqual(len(errs), 5)

    def test_dsl_diagram_and_table_monochrome_and_strokes(self):
        diag_spec = {
            "w_cells": 10,
            "h_cells": 6,
            "items": [
                {"type": "arrow", "p0": [1.2, 5.2], "p1": [1.2, 0.5]},
                {"type": "arrow", "p0": [1.0, 3.0], "p1": [9.2, 3.0]},
                {"type": "func_curve", "x0": 1.2, "x1": 8.0, "y0": 3.0, "amp": 1.5, "fn": "sin", "cycles": 1.0},
                {"type": "dashed", "p0": [8.0, 1.5], "p1": [8.0, 4.8]},
                {"type": "label", "text": "y", "at": [0.9, 0.6], "anchor": "tr", "math": True},
                {"type": "label", "text": "x", "at": [9.1, 3.3], "anchor": "tr", "math": True},
            ],
        }
        tbl_spec = {
            "headers": ["Тип", "Формула"],
            "col_widths": [12, 14],
            "rows": [["Продольная", "v = {sqrtfrac:E|ρ}"], ["Поперечная", "v = {sqrtfrac:G|ρ}"]],
        }
        with ChromeBlockRenderer() as r:
            d_res = render_diagram_spec(r, diag_spec, seed=9001)
            t_res = render_table_block(r, tbl_spec, seed=9002)

        for name, res in (("dsl_diag", d_res), ("dsl_table", t_res)):
            arr = np.array(res["image"].convert("RGBA"))
            vis = arr[:, :, 3] > 0
            self.assertGreater(int(vis.sum()), 500, f"{name} rendered empty")
            non_black = vis & ((arr[:, :, 0] != 0) | (arr[:, :, 1] != 0) | (arr[:, :, 2] != 0))
            self.assertEqual(int(non_black.sum()), 0, f"{name} has non-black pixels")
            m = measure_stroke_on_gray((255 - arr[:, :, 3]).astype(np.uint8), dpi=300.0)
            ratio = m["p50"] / FONT_STROKE_PT
            self.assertTrue(0.78 <= ratio <= 1.20, f"{name} stroke {m['p50']:.2f}pt ({ratio:.2f}x) out of parity")

    def test_attempt_14_gold_qa_passes(self):
        ok = run_audit(14, compact=True, skip_pdf=False)
        self.assertTrue(ok, "Attempt 14 V2 QA audit must pass 7/7")


if __name__ == "__main__":
    unittest.main(verbosity=2)
