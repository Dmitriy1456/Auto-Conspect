import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
import pymupdf

TEST_DIR = Path(__file__).resolve().parent.parent.parent
if str(TEST_DIR) not in sys.path:
    sys.path.insert(0, str(TEST_DIR))

import qa_audit
from conspect_engine import IMG_ROOT, RESULT_DIR, SETTINGS_DIR


class TestStrokesAndLayoutD33ToD36(unittest.TestCase):
    def test_D33_negative_control_fails_on_attempt9(self):
        """Negative control: legacy attempt_9 (heavy strike / +18% pressure peak) MUST fail D33."""
        pdf9 = RESULT_DIR / "Conspect_RESULT--attempt_9" / "Конспект_attempt_9.pdf"
        img9 = IMG_ROOT / "Conspect_IMG--attempt_9"
        doc = pymupdf.open(pdf9)
        try:
            ctx = qa_audit._extract_pdf_context(doc, img9)
            status, msg = qa_audit.check_D33(ctx, img9, pdf_path=pdf9)
        finally:
            doc.close()
        self.assertEqual(status, "FAIL", f"Expected D33 FAIL on attempt_9, got PASS ({msg})")

    def test_D33_negative_control_fails_on_attempt10(self):
        """Negative control: legacy attempt_10 (thick diagram strokes 1.69-1.82x text) MUST fail D33."""
        pdf10 = RESULT_DIR / "Conspect_RESULT--attempt_10" / "Конспект_attempt_10.pdf"
        img10 = IMG_ROOT / "Conspect_IMG--attempt_10"
        doc = pymupdf.open(pdf10)
        try:
            ctx = qa_audit._extract_pdf_context(doc, img10)
            status, msg = qa_audit.check_D33(ctx, img10, pdf_path=pdf10)
        finally:
            doc.close()
        self.assertEqual(status, "FAIL", f"Expected D33 FAIL on attempt_10, got PASS ({msg})")

    def test_D34_digitization_fidelity_rejects_shifted_curve(self):
        with tempfile.TemporaryDirectory() as tmpd:
            td = Path(tmpd)
            png = td / "01_test_plot.png"
            im = Image.new("RGBA", (800, 400), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            d.line([(100, 200), (700, 200)], fill=(0, 0, 0, 255), width=11)
            im.save(png)
            # Curve matches digitized pts -> PASS
            meta = {
                "figure_id": "01_test_plot",
                "width_px": 800,
                "height_px": 400,
                "scale": 8.0,
                "physics_violations": [],
                "strokes": [{"kind": "curve", "ideal_pts_pt": [[12.5, 25.0], [87.5, 25.0]]}],
                "extra": {"digitized_curves": {"c1": [[150, 200], [400, 200], [650, 200]]}},
            }
            (td / "01_test_plot.json").write_text(json.dumps(meta), encoding="utf-8")
            self.assertEqual(qa_audit.check_D34({"pages": []}, td)[0], "PASS")
            # Shifted > 1 pt (24 px = 3.0 pt) -> FAIL
            meta["extra"]["digitized_curves"]["c1"] = [[150, 232], [400, 232], [650, 232]]
            (td / "01_test_plot.json").write_text(json.dumps(meta), encoding="utf-8")
            self.assertEqual(qa_audit.check_D34({"pages": []}, td)[0], "FAIL")

    def test_D35_rejects_small_tick_and_text_overlap(self):
        with tempfile.TemporaryDirectory() as tmpd:
            td = Path(tmpd)
            png = td / "01_tick_test.png"
            Image.new("RGBA", (2800, 1000), (0, 0, 0, 0)).save(png)
            meta = {
                "figure_id": "01_tick_test",
                "width_px": 2800,
                "height_px": 1000,
                "scale": 8.0,
                "text_boxes": [
                    {"label": "10", "box": [100, 100, 180, 160], "role": "tick", "font_px": 140},
                ],
            }
            (td / "01_tick_test.json").write_text(json.dumps(meta), encoding="utf-8")
            fake_ctx = {"pages": [{"page_num": 1, "large_imgs": [{"width": 2800, "height": 1000, "bbox": (30, 50, 380, 175)}]}]}
            self.assertEqual(qa_audit.check_D35(fake_ctx, td)[0], "FAIL")
            # Valid tick (22pt = 176px) -> PASS
            meta["text_boxes"][0]["font_px"] = 176
            (td / "01_tick_test.json").write_text(json.dumps(meta), encoding="utf-8")
            self.assertEqual(qa_audit.check_D35(fake_ctx, td)[0], "PASS")

    def test_D36_table_overflow_and_brace_rule(self):
        with tempfile.TemporaryDirectory() as tmpd:
            td = Path(tmpd)
            png = td / "01_tbl.png"
            Image.new("RGBA", (2800, 1000), (0, 0, 0, 0)).save(png)
            meta = {
                "figure_id": "01_tbl",
                "width_px": 2800,
                "height_px": 1000,
                "scale": 8.0,
                "strokes": [{"kind": "table_outer"}],
                "text_boxes": [{"label": "{", "box": [50, 50, 90, 200]}],
                "extra": {
                    "is_table": True,
                    "has_brace": True,
                    "cell_checks": [{"cell_box": [100, 100, 400, 200], "text_box": [110, 110, 450, 180], "font_px": 200, "label": "bad"}],
                },
            }
            (td / "01_tbl.json").write_text(json.dumps(meta), encoding="utf-8")
            fake_ctx = {"pages": [{"page_num": 1, "large_imgs": [{"width": 2800, "height": 1000, "bbox": (30, 50, 380, 175)}]}]}
            st, msg = qa_audit.check_D36(fake_ctx, td)
            self.assertEqual(st, "FAIL")
            self.assertIn("переполнение", msg)
            self.assertIn("фигурная скобка", msg)

            # Old 24pt (194px) and mechanical identical dx=18 alignment MUST fail D36
            mech_cells = [
                {"cell_box": [100, 100 + i * 80, 700, 175 + i * 80], "text_box": [118, 115 + i * 80, 350, 165 + i * 80], "font_px": 194, "label": f"c{i}"}
                for i in range(8)
            ]
            meta_mech = {
                "figure_id": "01_tbl",
                "width_px": 2800,
                "height_px": 1000,
                "scale": 8.0,
                "strokes": [{"kind": "table_outer"}],
                "text_boxes": [],
                "extra": {"is_table": True, "has_brace": False, "cell_checks": mech_cells},
            }
            (td / "01_tbl.json").write_text(json.dumps(meta_mech), encoding="utf-8")
            st2, msg2 = qa_audit.check_D36(fake_ctx, td)
            self.assertEqual(st2, "FAIL")
            self.assertIn("механическое выравнивание", msg2)
            self.assertIn("< 38.0pt", msg2)

            # +60% font_px=310 with varied natural offsets MUST pass D36
            nat_offsets = [18, 52, 31, 88, 22, 64, 41, 79]
            meta_mech["extra"]["cell_checks"] = [
                {"cell_box": [100, 100 + i * 80, 700, 175 + i * 80], "text_box": [100 + nat_offsets[i], 115 + i * 80, 350 + nat_offsets[i], 165 + i * 80], "font_px": 310, "label": f"c{i}"}
                for i in range(8)
            ]
            (td / "01_tbl.json").write_text(json.dumps(meta_mech), encoding="utf-8")
            self.assertEqual(qa_audit.check_D36(fake_ctx, td)[0], "PASS")

    def test_attempt11_passes_D33_to_D36_when_built(self):
        pdf_p = RESULT_DIR / "Conspect_RESULT--attempt_11" / "Конспект_attempt_11.pdf"
        img_d = IMG_ROOT / "Conspect_IMG--attempt_11"
        self.assertTrue(pdf_p.exists(), f"attempt_11 PDF missing at {pdf_p}")
        doc = pymupdf.open(pdf_p)
        try:
            ctx = qa_audit._extract_pdf_context(doc, img_d)
            self.assertEqual(qa_audit.check_D33(ctx, img_d, pdf_path=pdf_p)[0], "PASS")
            self.assertEqual(qa_audit.check_D34(ctx, img_d)[0], "PASS")
            self.assertEqual(qa_audit.check_D35(ctx, img_d)[0], "PASS")
            self.assertEqual(qa_audit.check_D36(ctx, img_d)[0], "PASS")
        finally:
            doc.close()

    def test_default_settings_reproduce_attempt11_gold(self):
        import hashlib
        import generate_emw_illustrations
        gold_dir = SETTINGS_DIR / "Conspect_GOLD" / "attempt_11"
        default_cfg = SETTINGS_DIR / "USER_SETTINGS.default.txt"
        self.assertTrue(gold_dir.exists(), "GOLD attempt_11 missing")
        self.assertTrue(default_cfg.exists(), "USER_SETTINGS.default.txt missing")
        gold_settings = (gold_dir / "settings_used.txt").read_text(encoding="utf-8").strip()
        self.assertEqual(default_cfg.read_text(encoding="utf-8").strip(), gold_settings)
        # Verify deterministic PNG/JSON regeneration matches GOLD snapshot bit-for-bit
        with tempfile.TemporaryDirectory() as tmpd:
            out = Path(tmpd)
            generate_emw_illustrations.generate_all(attempt_n=11, output_dir=out)
            gold_imgs = sorted((gold_dir / "img").glob("[0-9]*.png"))
            self.assertEqual(len(gold_imgs), 7)
            for gp in gold_imgs:
                rp = out / gp.name
                self.assertTrue(rp.exists(), f"Missing regenerated {gp.name}")
                self.assertEqual(
                    hashlib.sha256(rp.read_bytes()).hexdigest(),
                    hashlib.sha256(gp.read_bytes()).hexdigest(),
                    f"Determinism mismatch on {gp.name}",
                )


if __name__ == "__main__":
    unittest.main()
