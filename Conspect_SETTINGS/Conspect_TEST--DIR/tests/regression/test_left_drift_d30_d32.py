import os
import sys
import unittest
from pathlib import Path
import pymupdf

TEST_DIR = Path(__file__).resolve().parent.parent.parent
if str(TEST_DIR) not in sys.path:
    sys.path.insert(0, str(TEST_DIR))

import qa_audit
from conspect_engine import IMG_ROOT, RESULT_DIR


def _make_line(x0, x1, y, text="Пример обычной длинной строки текста для теста."):
    return {
        "bbox": (x0, y - 10.0, x1, y + 12.0),
        "text_bbox": (x0, y - 10.0, x1, y + 12.0),
        "ymid": y,
        "text": text,
        "segs": [((x0, y - 10.0, x1, y + 12.0), text)],
        "has_img": False,
        "is_only_img": False,
        "is_centered": False,
    }


class TestLeftDriftD30ToD32(unittest.TestCase):
    def test_D30_negative_control_fails_on_attempt6(self):
        """Negative control: legacy attempt_6 (flat intra-paragraph left edge) MUST fail D30."""
        pdf6 = RESULT_DIR / "Conspect_RESULT--attempt_6" / "Конспект_attempt_6.pdf"
        img6 = IMG_ROOT / "Conspect_IMG--attempt_6"
        doc = pymupdf.open(pdf6)
        try:
            ctx = qa_audit._extract_pdf_context(doc, img6)
        finally:
            doc.close()
        status, msg = qa_audit.check_D30(ctx)
        self.assertEqual(status, "FAIL", f"Expected D30 FAIL on attempt_6, got PASS ({msg})")

    def test_D30_synthetic_flat_vs_drifting_paragraphs(self):
        mm_to_pt = 72.0 / 25.4
        flat_lines = [
            _make_line(45.0, 360.0, 40.0 + i * 26.5) for i in range(4)
        ] + [
            _make_line(45.0, 200.0, 146.0),
        ]
        flat_ctx = {"pages": [{"page_num": 1, "all_lines": flat_lines}]}
        self.assertEqual(qa_audit.check_D30(flat_ctx)[0], "FAIL")

        # Valid smooth drifting 2 paragraphs with distinct x0 sequences, std in [0.4, 1.5] mm, step <= 2.0 mm
        drift_offsets_1 = [0.6, 1.9, 0.9, 2.4, 1.5]
        drift_offsets_2 = [1.8, 0.7, 2.2, 1.0, 2.5]
        drift_lines = []
        y = 40.0
        for idx, off in enumerate(drift_offsets_1):
            x1 = 365.0 if idx < 4 else 210.0
            drift_lines.append(_make_line(42.5 + off * mm_to_pt, x1, y))
            y += 26.5
        y += 8.0
        for idx, off in enumerate(drift_offsets_2):
            x1 = 360.0 if idx < 4 else 195.0
            drift_lines.append(_make_line(42.5 + off * mm_to_pt, x1, y))
            y += 26.5
        drift_ctx = {"pages": [{"page_num": 1, "all_lines": drift_lines}]}
        status, msg = qa_audit.check_D30(drift_ctx)
        self.assertEqual(status, "PASS", f"Expected synthetic drifting paragraphs to PASS D30: {msg}")

    def test_D31_detects_right_margin_overflow_and_vertical_gap(self):
        # Right bound 396.85 - 4.25 = 392.60 pt; x1=395.0 must fail D31
        lines_ovf = [_make_line(45.0, 395.0, 40.0)]
        ctx_ovf = {"pages": [{"page_num": 1, "all_lines": lines_ovf, "all_bboxes": [], "text_lines": [], "large_imgs": []}]}
        self.assertEqual(qa_audit.check_D31(ctx_ovf, IMG_ROOT)[0], "FAIL")

        # Vertical gap > 1.3 * 26.5 must fail D31
        lines_gap = [
            _make_line(45.0, 360.0, 40.0),
            _make_line(45.0, 360.0, 66.5),
            _make_line(45.0, 360.0, 115.0),  # dy = 48.5 > 1.3 * 26.5
        ]
        ctx_gap = {"pages": [{"page_num": 1, "all_lines": lines_gap, "all_bboxes": [], "text_lines": [], "large_imgs": []}]}
        self.assertEqual(qa_audit.check_D31(ctx_gap, IMG_ROOT)[0], "FAIL")

    def test_latest_attempt_passes_D30_to_D32_if_present(self):
        att = int(os.environ.get("ATTEMPT_N", 11))
        pdf_p = RESULT_DIR / f"Conspect_RESULT--attempt_{att}" / f"Конспект_attempt_{att}.pdf"
        docx_p = RESULT_DIR / f"Conspect_RESULT--attempt_{att}" / f"Конспект_attempt_{att}.docx"
        img_d = IMG_ROOT / f"Conspect_IMG--attempt_{att}"
        if not pdf_p.exists():
            self.skipTest(f"attempt_{att} not built yet")
        doc = pymupdf.open(pdf_p)
        try:
            ctx = qa_audit._extract_pdf_context(doc, img_d)
            self.assertEqual(qa_audit.check_D30(ctx)[0], "PASS")
            self.assertEqual(qa_audit.check_D31(ctx, img_d)[0], "PASS")
            self.assertEqual(qa_audit.check_D32(ctx, docx_p, img_d)[0], "PASS")
        finally:
            doc.close()


if __name__ == "__main__":
    unittest.main()
