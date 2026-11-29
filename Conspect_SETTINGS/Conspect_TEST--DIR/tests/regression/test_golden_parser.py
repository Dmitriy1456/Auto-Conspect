import sys
import tempfile
import unittest
from pathlib import Path
import numpy as np
from PIL import Image

TEST_DIR = Path(__file__).resolve().parent.parent.parent
if str(TEST_DIR) not in sys.path:
    sys.path.insert(0, str(TEST_DIR))

from conspect_engine import CORE_DOCX, DocxConspectBuilder, FONT_PATH, FormulaRenderer, TextPostProcessor
from generate_illustrations import _render_math_text_img


GOLDEN_STRINGS = [
    "e^-",
    "10^-12 м",
    "10^-15 — 10^-14 м",
    "t°_выс",
    "c · {sqrt:p² + (m · c)²}.",
    "({sqrt:p² + (m · c)²})²",
    "2,43 · 10^-12 м",
    "h · ν = E_m − E_n",
]

RAW_MARKUP_CHARS = ("{", "}", "^", "_", "sqrt", "frac", "expr", "uline", "strike", "box", "sym:")


class TestGoldenParserStrings(unittest.TestCase):
    def test_docx_builder_renders_golden_without_raw_tokens(self):
        builder = DocxConspectBuilder(str(CORE_DOCX), attempt_n=5)
        for gs in GOLDEN_STRINGS:
            p = builder.add_paragraph(gs)
            rendered_txt = "".join(r.text for r in p.runs if r.text)
            for bad in RAW_MARKUP_CHARS:
                self.assertNotIn(bad, rendered_txt, f"Raw token {bad!r} leaked for {gs!r}: {rendered_txt!r}")
            self.assertNotIn("\u2212", rendered_txt, f"Unicode minus leaked for {gs!r}")

    def test_superscript_and_subscript_runs_created(self):
        dummy = object.__new__(DocxConspectBuilder)
        chunks_e = dummy._split_runs("e^-")
        self.assertEqual(chunks_e, [("e", "en", None), ("-", "en", "sup")])

        chunks_pow = dummy._split_runs("10^-12")
        self.assertEqual(chunks_pow, [("10", "en", None), ("-12", "en", "sup")])

        chunks_t = dummy._split_runs("t°_выс")
        self.assertEqual(chunks_t, [("t°", "en", None), ("выс", "ru", "sub")])

        chunks_dec = dummy._split_runs("2,43")
        self.assertEqual(chunks_dec, [("2,43", "en", None)])

    def test_formula_renderer_handles_sqrt_and_exponents(self):
        renderer = FormulaRenderer(FONT_PATH, scale=8.0, level=0.6)
        with tempfile.TemporaryDirectory() as tmpd:
            for idx, expr in enumerate(("c · {sqrt:p² + (m · c)²}", "({sqrt:p² + (m · c)²})²", "h · ν = E_m − E_n", "2,43 · 10^-12 м")):
                out = Path(tmpd) / f"expr_{idx}.png"
                _, w_pt, h_pt, _ = renderer.render_expr(expr, out)
                self.assertTrue(out.exists())
                self.assertGreater(w_pt, 10.0)
                self.assertGreater(h_pt, 10.0)
                arr = np.array(Image.open(out).convert("RGBA"))
                mask = arr[:, :, 3] > 0
                self.assertTrue(mask.any())
                self.assertFalse(np.any(arr[mask][:, :3] != 0), f"Non-black pixel in {expr!r}")

    def test_diagram_label_renderer_handles_superscripts(self):
        for lbl in ("e^-", "10^-14 м", "t°_выс"):
            im, _ = _render_math_text_img(lbl)
            arr = np.array(im.convert("RGBA"))
            mask = arr[:, :, 3] > 0
            self.assertTrue(mask.any())
            self.assertFalse(np.any(arr[mask][:, :3] != 0))

    def test_decimal_comma_and_hyphen_punctuation(self):
        self.assertEqual(TextPostProcessor.format_punctuation("2,43 · 10^-12 м"), "2,43 · 10^-12 м")
        self.assertEqual(TextPostProcessor.format_punctuation("покоящ.-ся e^-"), "покоящ.-ся e^-")
        self.assertEqual(TextPostProcessor.format_punctuation("взаимодей., интерф.»"), "взаимодей., интерф.»")


if __name__ == "__main__":
    unittest.main()
