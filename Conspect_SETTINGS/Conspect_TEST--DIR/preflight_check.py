import ast
import json
import re
import sys
from pathlib import Path

from conspect_engine import (
    DocxConspectBuilder,
    SYMBOL_BANK,
    TextPostProcessor,
    split_balanced_tokens,
)
from stroke_engine import RULES_LOCK

TEST_DIR = Path(__file__).resolve().parent
ALLOWED_TAG_PREFIXES = ("{frac:", "{sqrt:", "{sqrtfrac:", "{expr:", "{box:", "{sym:", "{vec:", "{uline:", "{strike:")


def _extract_string_literals(py_path: Path):
    """Extracts builder.add_paragraph / add_fraction_formula / place_text string literals via AST."""
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    found = []

    def _eval_str(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.JoinedStr):
            parts = []
            for v in node.values:
                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                    parts.append(v.value)
                else:
                    parts.append("SAMPLE")
            return "".join(parts)
        return None

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn_name = None
            if isinstance(node.func, ast.Attribute):
                fn_name = node.func.attr
            elif isinstance(node.func, ast.Name):
                fn_name = node.func.id
            if fn_name in ("add_paragraph", "add_fraction_formula", "place_text", "ParaSpec"):
                for arg in node.args:
                    s = _eval_str(arg)
                    if s is not None:
                        found.append((node.lineno, fn_name, s))
                for kw in node.keywords:
                    if kw.arg in ("left_text", "num_text", "den_text", "right_text", "raw_text", "text"):
                        s = _eval_str(kw.value)
                        if s is not None:
                            found.append((node.lineno, f"{fn_name}:{kw.arg}", s))
    return found


def lint_source_string(s: str, supported_chars: set, source_label: str = "") -> list:
    """Checks one source markup string against D04, D05, D08, D09, D24, and BOCHKAS glyph support."""
    errors = []
    if not s:
        return errors

    # D04: Brace balance & allowed tag prefixes
    depth = 0
    for ch in s:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                errors.append(f"D04 unmatched '}}' in {source_label}: {s!r}")
                break
    if depth != 0:
        errors.append(f"D04 unclosed '{{' in {source_label}: {s!r}")

    tokens = split_balanced_tokens(s)
    for tok in tokens:
        if tok.startswith("{") and tok.endswith("}"):
            if not any(tok.startswith(p) for p in ALLOWED_TAG_PREFIXES):
                errors.append(f"D04 unknown markup tag {tok!r} in {source_label}")
            # D24: NBSP forbidden inside PNG-rendered tokens
            if "\u00A0" in tok:
                errors.append(f"D24 '\\u00A0' inside PNG token {tok!r} in {source_label}")
        else:
            # Check text outside {...} through TextPostProcessor + _split_runs
            formatted = TextPostProcessor.format_punctuation(tok)
            # Run a lightweight _split_runs check via an uninstantiated helper or regex
            builder_cls = DocxConspectBuilder
            dummy = object.__new__(builder_cls)
            chunks = dummy._split_runs(formatted)
            for chunk_text, _, _ in chunks:
                if "^" in chunk_text:
                    errors.append(f"D05 stray '^' left after _split_runs in {chunk_text!r} ({source_label})")
                if "_" in chunk_text:
                    errors.append(f"D04 stray '_' left after _split_runs in {chunk_text!r} ({source_label})")
                for ch in chunk_text:
                    if ch not in supported_chars and ord(ch) > 31:
                        errors.append(f"GLYPH unsupported char {ch!r} ({hex(ord(ch))}) in {source_label}: {s!r}")

    # D08: Space after comma inside decimal number (e.g. '2, 43', excluding integer lists like '1, 2, 3')
    work_no_lists = re.sub(r"\b\d+(?:,\s+\d+){2,}", "NUM_LIST", s)
    if re.search(r"\d,\s+\d", work_no_lists):
        errors.append(f"D08 space after comma in decimal number in {source_label}: {s!r}")

    # D09: Space before punctuation (protect '| :' and ', ...') or after period before -ся / -м.
    work_no_pipe = re.sub(r"\|[\s\u00A0]*:", "|:|", s)
    work_no_pipe = work_no_pipe.replace(", ...", ",___")
    if re.search(r"[ \t]+(?:[,;:\)\»]|\.(?!\.\.))", work_no_pipe):
        errors.append(f"D09 space before punctuation in {source_label}: {s!r}")
    if re.search(r"\.\s+-(?:ся|м\.)", s):
        errors.append(f"D09 space after period before -ся/-м. in {source_label}: {s!r}")

    # D24: NBSP right before punctuation (excluding protected '| :')
    if re.search(r"\u00A0[,.;:]", work_no_pipe):
        errors.append(f"D24 '\\u00A0' before punctuation in {source_label}: {s!r}")

    return errors


def run_preflight(paths=None):
    audit_json = json.loads((SYMBOL_BANK / "bochkas_glyph_audit.json").read_text(encoding="utf-8"))
    supported_chars = set(audit_json["supported_chars_set"]) | {"\u00A0", " ", "\n", "\r", "\t"}

    if not paths:
        paths = [
            TEST_DIR / "build_conspect_attempt5.py",
            TEST_DIR / "generate_quantum_illustrations.py",
        ]

    all_errors = []
    checked_count = 0
    for p in paths:
        p = Path(p)
        if not p.exists():
            continue
        for lineno, kind, s in _extract_string_literals(p):
            checked_count += 1
            all_errors.extend(lint_source_string(s, supported_chars, f"{p.name}:{lineno} ({kind})"))

    if all_errors:
        print(f"PREFLIGHT FAIL ({len(all_errors)} issues across {checked_count} strings):")
        for e in all_errors:
            print("  -", e)
        return 1

    print(f"PREFLIGHT PASS: 0 issues across {checked_count} source strings (rules_lock v{RULES_LOCK['version']}).")
    return 0


if __name__ == "__main__":
    targets = sys.argv[1:] if len(sys.argv) > 1 else None
    sys.exit(run_preflight(targets))
