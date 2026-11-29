import json
import sys
import unittest
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parent.parent.parent
if str(TEST_DIR) not in sys.path:
    sys.path.insert(0, str(TEST_DIR))

import conspect_engine
import generate_illustrations
import stroke_engine


class TestRulesLockConsistency(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lock = json.loads((TEST_DIR / "rules_lock.json").read_text(encoding="utf-8"))

    def test_stroke_engine_matches_lock(self):
        img = self.lock["images"]
        self.assertEqual(stroke_engine.SCALE, float(img["scale"]))
        self.assertEqual(stroke_engine.STROKE_MIN, int(img["stroke_min_px"]))
        self.assertEqual(stroke_engine.STROKE_AUX_MIN, int(img["stroke_aux_min_px"]))
        self.assertEqual(stroke_engine.STROKE_MAIN, int(img["stroke_main_px"]))
        self.assertEqual(stroke_engine.STROKE_AUX, int(img["stroke_aux_px"]))
        self.assertEqual(stroke_engine.STROKE_BOLD, int(img["stroke_bold_px"]))
        self.assertEqual(stroke_engine.CANVAS_MARGIN_PX, int(img["canvas_margin_px"]))
        self.assertEqual(stroke_engine.DEFAULT_BASE_SEED, int(self.lock["base_seed"]))
        self.assertEqual(stroke_engine.DEFAULT_IMAGES_HUMANIZE, self.lock["humanize"]["images"])
        self.assertLessEqual(float(self.lock["humanize"]["images"]["pressure"]["start_boost"]), 0.06)
        self.assertLessEqual(float(self.lock["humanize"]["images"]["pressure"]["end_taper"]), 0.10)

    def test_conspect_engine_matches_lock(self):
        typ = self.lock["typography"]
        self.assertEqual(conspect_engine.INK_COLOR, tuple(typ["ink_rgba"]))
        self.assertEqual(conspect_engine.BOCHKAS_STROKE_PT, float(typ["bochkas_stroke_pt"]))
        self.assertEqual(conspect_engine.BOCHKAS_Y_MID_PT, float(typ["bochkas_y_mid_pt"]))
        self.assertEqual(conspect_engine.HUMANIZE["base_seed"], int(self.lock["base_seed"]))
        for section in ("text", "formula", "images", "diagram", "traces"):
            self.assertEqual(conspect_engine.HUMANIZE[section], self.lock["humanize"][section])
        self.assertEqual(conspect_engine.LEFT_DRIFT, self.lock["left_drift"])
        ld = self.lock["left_drift"]
        for key in ("enabled", "mu_range_mm", "max_offset_mm", "neighbor_delta_max_mm",
                    "page_range_max_mm", "right_safety_mm", "reversion_k", "sigma_mm", "white_mm", "max_iterations"):
            self.assertIn(key, ld)
        self.assertEqual(float(ld["max_offset_mm"]), 4.5)
        self.assertEqual(float(ld["neighbor_delta_max_mm"]), 2.0)
        self.assertEqual(float(ld["page_range_max_mm"]), 6.0)
        self.assertEqual(float(ld["right_safety_mm"]), 1.5)
        self.assertEqual(float(ld["reversion_k"]), 0.35)
        self.assertEqual(float(ld["sigma_mm"]), 0.7)
        self.assertEqual(float(ld["white_mm"]), 0.2)
        self.assertEqual(int(ld["max_iterations"]), 3)

    def test_generate_illustrations_matches_lock(self):
        img = self.lock["images"]
        self.assertEqual(generate_illustrations.CANVAS_W, int(img["canvas_w"]))
        self.assertEqual(generate_illustrations.INSERT_WIDTH_INCHES, float(img["insert_width_inches"]))
        self.assertEqual(generate_illustrations.font_title.size, int(img["font_title_px"]))
        self.assertEqual(generate_illustrations.font_main.size, int(img["font_main_px"]))
        self.assertEqual(generate_illustrations.font_label.size, int(img["font_label_px"]))
        self.assertEqual(generate_illustrations.font_sub.size, int(img["font_sub_px"]))
        self.assertEqual(generate_illustrations.font_sub_lbl.size, int(img["font_sub_lbl_px"]))

    def test_core_docx_matches_lock(self):
        import zipfile
        import xml.etree.ElementTree as ET
        with zipfile.ZipFile(conspect_engine.CORE_DOCX) as zc:
            c_xml = ET.fromstring(zc.read("word/document.xml"))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        pg_sz = c_xml.find(".//w:pgSz", ns).attrib
        pg_mar = c_xml.find(".//w:pgMar", ns).attrib
        self.assertEqual(int(pg_sz[f"{{{ns['w']}}}w"]), int(self.lock["page"]["width_twips"]))
        self.assertEqual(int(pg_sz[f"{{{ns['w']}}}h"]), int(self.lock["page"]["height_twips"]))
        for side, expected in self.lock["page"]["pgMar"].items():
            self.assertEqual(int(pg_mar[f"{{{ns['w']}}}{side}"]), int(expected))


if __name__ == "__main__":
    unittest.main()
