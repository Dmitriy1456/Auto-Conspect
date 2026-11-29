import json
import os
import sys
import unittest
from pathlib import Path
import pymupdf

TEST_DIR = Path(__file__).resolve().parent.parent.parent
if str(TEST_DIR) not in sys.path:
    sys.path.insert(0, str(TEST_DIR))

import qa_audit
from preflight_check import lint_source_string
from conspect_engine import IMG_ROOT, RESULT_DIR, SYMBOL_BANK


class TestDefectsD01ToD24(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.attempt_n = int(os.environ.get("ATTEMPT_N", 11))
        cls.img_dir = IMG_ROOT / f"Conspect_IMG--attempt_{cls.attempt_n}"
        cls.res_dir = RESULT_DIR / f"Conspect_RESULT--attempt_{cls.attempt_n}"
        cls.docx_path = cls.res_dir / f"Конспект_attempt_{cls.attempt_n}.docx"
        cls.pdf_path = cls.res_dir / f"Конспект_attempt_{cls.attempt_n}.pdf"
        cls.doc = pymupdf.open(cls.pdf_path)
        cls.ctx = qa_audit._extract_pdf_context(cls.doc, cls.img_dir)
        audit_json = json.loads((SYMBOL_BANK / "bochkas_glyph_audit.json").read_text(encoding="utf-8"))
        cls.supported = set(audit_json["supported_chars_set"]) | {"\u00A0", " ", "\n", "\r", "\t"}

    @classmethod
    def tearDownClass(cls):
        cls.doc.close()

    def test_D01_no_broken_equality(self):
        self.assertEqual(qa_audit.check_D01(self.ctx)[0], "PASS")
        fake_ctx = {"pages": [{"page_num": 1, "visual_lines": [{"text": "E_e ="}]}]}
        self.assertEqual(qa_audit.check_D01(fake_ctx)[0], "FAIL")

    def test_D02_no_orphaned_heading(self):
        self.assertEqual(qa_audit.check_D02(self.ctx)[0], "PASS")
        fake_ctx = {"pages": [{"page_num": 1, "large_imgs": [], "visual_lines": [{"text": "1. Заголовок.", "text_bbox": (45, 500, 200, 530)}]}]}
        self.assertEqual(qa_audit.check_D02(fake_ctx)[0], "FAIL")

    def test_D03_no_short_page_tail(self):
        self.assertEqual(qa_audit.check_D03(self.ctx)[0], "PASS")
        fake_ctx = {"pages": [{"page_num": 1, "visual_lines": [{"text": "одна"}]}]}
        self.assertEqual(qa_audit.check_D03(fake_ctx)[0], "FAIL")

    def test_D04_no_raw_tokens(self):
        self.assertEqual(qa_audit.check_D04(self.ctx)[0], "PASS")
        errs = lint_source_string("{frac:1/2", self.supported, "t")
        self.assertTrue(any("D04" in e for e in errs))

    def test_D05_no_literal_caret(self):
        self.assertEqual(qa_audit.check_D05(self.ctx, self.docx_path, self.img_dir)[0], "PASS")
        fake_ctx = {"pages": [{"page_num": 1, "text_lines": [((45, 50, 120, 80), "e^-", [])]}]}
        self.assertEqual(qa_audit.check_D05(fake_ctx, self.docx_path, self.img_dir)[0], "FAIL")

    def test_D06_no_shrunk_formula(self):
        self.assertEqual(qa_audit.check_D06(self.ctx, self.img_dir)[0], "PASS")

    def test_D07_no_line_ending_with_operator(self):
        self.assertEqual(qa_audit.check_D07(self.ctx)[0], "PASS")
        fake_ctx = {"pages": [{"page_num": 1, "visual_lines": [{"text": "h · ν = Em -"}]}]}
        self.assertEqual(qa_audit.check_D07(fake_ctx)[0], "FAIL")

    def test_D08_no_broken_decimal_comma(self):
        self.assertEqual(qa_audit.check_D08(self.ctx)[0], "PASS")
        errs = lint_source_string("λ_c = 2, 43 пм", self.supported, "t")
        self.assertTrue(any("D08" in e for e in errs))

    def test_D09_no_punct_gap_or_hyphen_space(self):
        self.assertEqual(qa_audit.check_D09(self.ctx)[0], "PASS")
        errs = lint_source_string("покоящ. -ся", self.supported, "t")
        self.assertTrue(any("D09" in e for e in errs))

    def test_D10_page_fill_ratio(self):
        self.assertEqual(qa_audit.check_D10(self.ctx)[0], "PASS")

    def test_D11_diagram_label_scale(self):
        self.assertEqual(qa_audit.check_D11(self.ctx, self.img_dir)[0], "PASS")

    def test_D12_strike_legibility(self):
        self.assertEqual(qa_audit.check_D12(self.img_dir)[0], "PASS")

    def test_D13_caps_abbreviations_not_squished(self):
        self.assertEqual(qa_audit.check_D13(self.docx_path)[0], "PASS")

    def test_D14_no_ambiguous_or_missing_glyphs(self):
        self.assertEqual(qa_audit.check_D14(self.ctx)[0], "PASS")

    def test_D15_no_double_apostrophe(self):
        self.assertEqual(qa_audit.check_D15(self.ctx, self.docx_path)[0], "PASS")

    def test_D16_no_negative_left_margin(self):
        self.assertEqual(qa_audit.check_D16(self.ctx, self.docx_path)[0], "PASS")

    def test_D17_bottom_margin_at_least_4mm(self):
        self.assertEqual(qa_audit.check_D17(self.ctx)[0], "PASS")

    def test_D18_strict_monochrome_png(self):
        self.assertEqual(qa_audit.check_D18(self.img_dir)[0], "PASS")

    def test_D19_unique_formula_and_overlay_hashes(self):
        self.assertEqual(qa_audit.check_D19(self.img_dir)[0], "PASS")

    def test_D20_no_straight_or_identical_underlines_boxes(self):
        self.assertEqual(qa_audit.check_D20(self.docx_path, self.img_dir)[0], "PASS")

    def test_D21_no_long_keepnext_chains(self):
        self.assertEqual(qa_audit.check_D21(self.docx_path)[0], "PASS")

    def test_D22_stroke_style_parity(self):
        self.assertEqual(qa_audit.check_D22(self.ctx, self.img_dir)[0], "PASS")

    def test_D23_only_bochkas_font_and_fixed_page(self):
        self.assertEqual(qa_audit.check_D23(self.ctx, self.docx_path)[0], "PASS")

    def test_D24_no_nbsp_in_png_or_before_punct(self):
        self.assertEqual(qa_audit.check_D24(self.docx_path, self.img_dir)[0], "PASS")
        errs = lint_source_string("{frac:h\u00A0·\u00A0c/λ}", self.supported, "t")
        self.assertTrue(any("D24" in e for e in errs))


if __name__ == "__main__":
    unittest.main()
