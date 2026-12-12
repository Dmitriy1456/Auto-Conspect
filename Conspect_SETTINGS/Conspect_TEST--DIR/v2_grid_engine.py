"""
Auto_Conspect V2 Modular Grid Rendering Engine.

Renders independent semantic blocks (titles, headings, paragraphs, formulas, diagrams)
using BOCHKAS_Pro_VF.ttf (variable weight 500, native OpenType calt/liga/kern) via
persistent headless Chrome CDP at 300 DPI with strict monochrome RGBA (0,0,0,alpha),
snaps every block and text baseline strictly to a top-left anchored 5x5 mm grid on the
CORE.docx B5 sheet (8220x11460 twips = 144.99x202.14 mm), composes full-page PNGs,
and packages them into full-bleed B5 DOCX + PDF deliverables.
"""

import base64
import hashlib
import json
import math
import os
import random
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import docx
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Emu
import numpy as np
from PIL import Image, ImageDraw

from stroke_engine import StrokeEngine, enforce_monochrome_black, make_seed

# ---------------------------------------------------------------------------
# Workspace paths & Page/Grid Geometry Constants (300 DPI)
# ---------------------------------------------------------------------------

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent.parent
SETTINGS_DIR = WORKSPACE_ROOT / "Conspect_SETTINGS"
REFERENCES_DIR = WORKSPACE_ROOT / "Conspect_REFERENCES"
RESULT_DIR = WORKSPACE_ROOT / "Conspect_RESULT"
RENDER_ROOT = SETTINGS_DIR / "Conspect_RENDER"
CORE_DOCX = SETTINGS_DIR / "Conspect_CORE" / "CORE.docx"
FONT_VF_PATH = SETTINGS_DIR / "Conspect_FONT" / "BOCHKAS_Pro_VF.ttf"
OUTDATED_ROOT = SETTINGS_DIR / "Conspect_OUTDATED_REFERENCES"
SYMBOL_BANK = SETTINGS_DIR / "Conspect_SYMBOL_BANK"
CHROME_BIN = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

ENGINE_VERSION = "2.0.0"

# CORE.docx exact B5 sheet geometry
PAGE_W_TWIPS = 8220
PAGE_H_TWIPS = 11460
PAGE_W_PT = PAGE_W_TWIPS / 20.0       # 411.0 pt
PAGE_H_PT = PAGE_H_TWIPS / 20.0       # 573.0 pt
PAGE_W_MM = PAGE_W_PT * 25.4 / 72.0   # 144.991667 mm
PAGE_H_MM = PAGE_H_PT * 25.4 / 72.0   # 202.141667 mm

DPI = 300.0
CSS_DPI = 96.0
DSF = DPI / CSS_DPI                   # 3.125 exact deviceScaleFactor
PX_PER_MM = DPI / 25.4                # 11.811023622 px/mm
PX_PER_PT = DPI / 72.0                # 4.166666667 px/pt
CSS_PX_PER_MM = CSS_DPI / 25.4        # 3.779527559 css_px/mm

PAGE_W_PX = int(round(PAGE_W_MM * PX_PER_MM))  # 1713 px
PAGE_H_PX = int(round(PAGE_H_MM * PX_PER_MM))  # 2388 px

# Strict 5x5 mm grid anchored at Top-Left (0, 0) — top and left cells never clipped
CELL_MM = 5.0
CELL_PX = CELL_MM * PX_PER_MM         # 59.05511811 px
CELL_CSS_PX = CELL_MM * CSS_PX_PER_MM # 18.8976378 css px
GRID_COLS = int(math.floor(PAGE_W_MM / CELL_MM + 0.01))  # 29 full columns (144.99 mm ≈ 145.0 mm)
GRID_ROWS = int(math.floor(PAGE_H_MM / CELL_MM))         # 40 full rows (200.0 mm; 2.14 mm bottom remainder)

# Standard notebook writing margins aligned to grid cells (left 10mm = 2 cells, right 5mm = 1 cell)
MARGIN_LEFT_CELLS = 2                 # 10.0 mm (spiral clearance, matching real notebook photos)
MARGIN_RIGHT_CELLS = 1                # 5.0 mm (right edge at col 28 = 140.0 mm)
MARGIN_TOP_CELLS = 2                  # 10.0 mm (row 2 -> T >= 10 mm safe top clearance on every page)
MAX_CONTENT_ROW = 39                  # 195.0 mm (leaves 7.14 mm >= 4 mm bottom safety)
USABLE_COLS = GRID_COLS - MARGIN_LEFT_CELLS - MARGIN_RIGHT_CELLS  # 26 cells = 130.0 mm

# Typography calibrated to BOCHKAS_Pro_VF.ttf @ wght=500, 33.0 pt (p50 ~ 1.38 pt)
FONT_WEIGHT = 500
FONT_SIZE_PT = 33.0
FONT_STROKE_PT = 1.38
STROKE_MAIN_PT = 1.38
STROKE_AUX_PT = 1.06
STROKE_BOLD_PT = 1.60
LINE_CELLS = 2                        # 10.0 mm (2 cells) per text baseline
LINE_HEIGHT_MM = LINE_CELLS * CELL_MM
# Empirical offset measured from Chrome CDP: shifts lowercase ink bottom right onto grid line y = 10mm
BASELINE_OFFSET_MM = 2.46

# Safe capture padding around every rendered block PNG (in cells) to prevent ascender/descender/drift clipping
PAD_LEFT_CELLS = 1.0
PAD_RIGHT_CELLS = 1.0
PAD_TOP_CELLS = 1.0
PAD_BOTTOM_CELLS = 1.0
PAD_LEFT_PX = int(round(PAD_LEFT_CELLS * CELL_PX))
PAD_RIGHT_PX = int(round(PAD_RIGHT_CELLS * CELL_PX))
PAD_TOP_PX = int(round(PAD_TOP_CELLS * CELL_PX))
PAD_BOTTOM_PX = int(round(PAD_BOTTOM_CELLS * CELL_PX))


# ---------------------------------------------------------------------------
# Russian Syllable Hyphenator (safe for abbreviations & math tokens)
# ---------------------------------------------------------------------------

_RU_VOWELS = set("аеёиоуыэюяАЕЁИОУЫЭЮЯ")
_RU_CONSONANTS = set("бвгджзклмнпрстфхцчшщБВГДЖЗКЛМНПРСТФХЦЧШЩ")
_RU_SIGNS = set("йьъЙЬЪ")


def hyphenate_russian_word(word: str) -> str:
    """Inserts soft hyphens (\\u00AD) at valid Russian orthographic syllable breaks."""
    # Only hyphenate pure Cyrillic words of length >= 6 (never abbreviations with '.' or '-')
    if len(word) < 6 or not all(ch in _RU_VOWELS or ch in _RU_CONSONANTS or ch in _RU_SIGNS for ch in word):
        return word
    vowels_idx = [i for i, ch in enumerate(word) if ch in _RU_VOWELS]
    if len(vowels_idx) < 2:
        return word

    breaks = set()
    for vi in range(len(vowels_idx) - 1):
        v1 = vowels_idx[vi]
        v2 = vowels_idx[vi + 1]
        gap = v2 - v1 - 1
        if gap == 0:
            # Two adjacent vowels: split between them if >=2 chars remain on both sides
            b = v1 + 1
        elif gap == 1:
            # V C V -> V-CV (unless C is ь/ъ/й -> VC-V)
            if word[v1 + 1] in _RU_SIGNS:
                b = v1 + 2
            else:
                b = v1 + 1
        else:
            # Multiple consonants between vowels: keep ь/ъ/й with left, split after first consonant
            c1 = word[v1 + 1]
            c2 = word[v1 + 2]
            if c1 in _RU_SIGNS:
                b = v1 + 2
            elif c2 in _RU_SIGNS:
                b = v1 + 3
            elif c1.lower() == c2.lower():
                # Double consonant: split between them (рас-стояние, мас-са)
                b = v1 + 2
            else:
                b = v1 + 2
        if 2 <= b <= len(word) - 2:
            # Never start right part with ь, ъ, й
            if word[b] not in _RU_SIGNS:
                breaks.add(b)

    if not breaks:
        return word
    out = []
    for i, ch in enumerate(word):
        if i in breaks:
            out.append("\u00AD")
        out.append(ch)
    return "".join(out)


# ---------------------------------------------------------------------------
# HTML / Typography Formatter for BOCHKAS_Pro_VF (weight 500)
# ---------------------------------------------------------------------------

def _html_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _style_plain_segment(text: str, rng: random.Random, enable_hyphenation: bool = True,
                         word_jitter: bool = True, base_font_size_pt: float = FONT_SIZE_PT) -> str:
    """
    Formats plain text for BOCHKAS_Pro_VF (weight 500):
      - Cyrillic words: ZERO letter-spacing (preserves native OpenType calt joins!)
      - Latin runs ([A-Za-z]+): +4% letter-spacing (class="lat")
      - Punctuation (. , ! ?): +4% spacing rule (class="punc" / "punc-tall" for ! ?)
        while keeping decimal commas tight and zero stray spaces before punctuation.
      - Inter-word spaces: seeded organic student variation (class="sp")
      - Word-level subtle human baseline wave & micro font-size variation (±0.5 pt)
        without splitting Cyrillic words into per-letter spans!
    """
    # Split preserving whitespace so we can vary word spacing organically
    tokens = re.split(r"(\s+)", text)
    out = []
    phase = rng.uniform(0, 2 * math.pi)
    walk = 0.0
    word_idx = 0

    for tok in tokens:
        if not tok:
            continue
        if tok.isspace():
            # Organic variable inter-word space (-0.04em .. +0.12em around normal space)
            if word_jitter:
                sp_delta = rng.uniform(-0.04, 0.11)
                out.append(f'<span class="sp" style="letter-spacing:{sp_delta:.3f}em"> </span>')
            else:
                out.append(" ")
            continue

        # Build styled HTML inside a word without splitting Cyrillic runs!
        word_idx += 1
        # Split token into typed chunks: Latin runs, Cyrillic runs, decimal numbers, punctuation, symbols
        # Regex order matters: decimal numbers first, then Cyrillic, then Latin, then !/?, then ./,, then other
        pattern = re.compile(
            r"(\d+,\d+)"
            r"|([А-Яа-яЁё]+)"
            r"|([A-Za-z]+)"
            r"|([!?]+)"
            r"|([.,]+)"
            r"|([^А-Яа-яЁёA-Za-z!?.,\s]+)"
        )
        parts = []
        for m in pattern.finditer(tok):
            dec, cyr, lat, tall_punc, low_punc, other = m.groups()
            if dec:
                parts.append(f'<span class="num">{_html_escape(dec)}</span>')
            elif cyr:
                hy = hyphenate_russian_word(cyr) if enable_hyphenation else cyr
                # ZERO letter-spacing on Cyrillic! Pure native calt joins!
                parts.append(_html_escape(hy))
            elif lat:
                parts.append(f'<span class="lat">{_html_escape(lat)}</span>')
            elif tall_punc:
                parts.append(f'<span class="punc-tall">{_html_escape(tall_punc)}</span>')
            elif low_punc:
                parts.append(f'<span class="punc">{_html_escape(low_punc)}</span>')
            elif other:
                esc = _html_escape(other).replace("|", '<span class="abs-bar">|</span>')
                parts.append(esc)

        inner = "".join(parts)
        if word_jitter:
            # Smooth baseline wave + tiny random walk (kept within ±0.35 mm so baseline stays on grid line!)
            walk = max(-0.18, min(0.18, walk * 0.65 + rng.uniform(-0.12, 0.12)))
            dy_mm = 0.20 * math.sin(phase + word_idx * 0.48) + walk
            sz_pt = base_font_size_pt + rng.choice([-0.4, 0.0, 0.0, 0.0, 0.4])
            # Keep inline flow (position: relative; top: ...) so CSS soft-hyphen wrapping works!
            out.append(
                f'<span class="wd" style="top:{dy_mm:.2f}mm;font-size:{sz_pt:.1f}pt">{inner}</span>'
            )
        else:
            out.append(inner)

    return "".join(out)


def _split_top_tags(text: str):
    """Splits text into plain segments and top-level balanced markup tags."""
    out = []
    i = 0
    n = len(text)
    buf = []
    prefixes = ("{u:", "{s:", "{frac:", "{sqrt:", "{sqrtfrac:", "{math:")
    while i < n:
        if text[i] == "{" and any(text.startswith(p, i) for p in prefixes):
            if buf:
                out.append(("text", "".join(buf)))
                buf = []
            depth = 0
            start = i
            while i < n:
                if text[i] == "{":
                    depth += 1
                elif text[i] == "}":
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
                i += 1
            out.append(("tag", text[start:i]))
        else:
            buf.append(text[i])
            i += 1
    if buf:
        out.append(("text", "".join(buf)))
    return out


def _render_sub_sup_html(expr: str, rng: random.Random, is_math: bool = True,
                         base_font_size_pt: float = FONT_SIZE_PT) -> str:
    """Converts inline _{...} / _x and ^{...} / ^x into crisp styled HTML sub/sup spans."""
    out = []
    i = 0
    n = len(expr)
    buf = []

    def flush():
        if buf:
            seg = "".join(buf)
            out.append(_style_plain_segment(seg, rng, enable_hyphenation=not is_math, word_jitter=not is_math,
                                            base_font_size_pt=base_font_size_pt))
            buf.clear()

    while i < n:
        ch = expr[i]
        if ch in ("_", "^") and i + 1 < n:
            flush()
            cls = "msub" if ch == "_" else "msup"
            if expr[i + 1] == "{":
                depth = 0
                j = i + 1
                while j < n:
                    if expr[j] == "{":
                        depth += 1
                    elif expr[j] == "}":
                        depth -= 1
                        if depth == 0:
                            break
                    j += 1
                inner = expr[i + 2:j]
                i = j + 1
            else:
                inner = expr[i + 1]
                i += 2
            inner_html = _style_plain_segment(inner, rng, enable_hyphenation=False, word_jitter=False,
                                              base_font_size_pt=base_font_size_pt)
            out.append(f'<span class="{cls}">{inner_html}</span>')
        else:
            buf.append(ch)
            i += 1
    flush()
    return "".join(out)


def markup_to_html(text: str, seed: int, is_math_block: bool = False,
                   base_font_size_pt: float = FONT_SIZE_PT) -> str:
    """
    Converts block markup into styled HTML for BOCHKAS_Pro_VF (weight 500):
      {u:text}            -> hand-drawn underline target (drawn via StrokeEngine over DOM rect)
      {s:text}            -> hand-drawn strikeout target (single diagonal stroke via StrokeEngine)
      {frac:num|den}      -> inline/display fraction with StrokeEngine bar placeholder (data-fbar)
      {sqrt:expr}         -> square root with StrokeEngine radical placeholder (data-sqrt)
      {sqrtfrac:num|den}  -> tall square root over fraction (data-sqrt="tall")
      {math:expr}         -> non-breaking inline math run with _{sub} / ^{sup}
      plain _{sub} ^{sup} -> supported everywhere
    """
    rng = random.Random(seed)
    parts = _split_top_tags(text)
    out = []
    tag_idx = 0

    for kind, val in parts:
        if kind == "text":
            out.append(_render_sub_sup_html(val, rng, is_math=is_math_block, base_font_size_pt=base_font_size_pt))
        else:
            tag_idx += 1
            if val.startswith("{u:"):
                inner = val[3:-1]
                inner_html = markup_to_html(inner, seed + tag_idx * 17, is_math_block=is_math_block,
                                            base_font_size_pt=base_font_size_pt)
                out.append(f'<span class="uline-target" data-uline="{tag_idx}">{inner_html}</span>')
            elif val.startswith("{s:"):
                inner = val[3:-1]
                inner_html = markup_to_html(inner, seed + tag_idx * 31, is_math_block=is_math_block,
                                            base_font_size_pt=base_font_size_pt)
                out.append(f'<span class="strike-target" data-strike="{tag_idx}">{inner_html}</span>')
            elif val.startswith("{math:"):
                inner = val[6:-1]
                inner_html = _render_sub_sup_html(inner, rng, is_math=True, base_font_size_pt=base_font_size_pt)
                out.append(f'<span class="math-inline">{inner_html}</span>')
            elif val.startswith("{frac:"):
                body = val[6:-1]
                num_s, den_s = body.split("|", 1)
                num_h = _render_sub_sup_html(num_s.strip(), rng, is_math=True, base_font_size_pt=base_font_size_pt)
                den_h = _render_sub_sup_html(den_s.strip(), rng, is_math=True, base_font_size_pt=base_font_size_pt)
                cls = "frac-display" if is_math_block else "frac-inline"
                out.append(
                    f'<span class="{cls}" data-fbar="{tag_idx}">'
                    f'<span class="fnum">{num_h}</span>'
                    f'<span class="fbar-slot"></span>'
                    f'<span class="fden">{den_h}</span>'
                    f'</span>'
                )
            elif val.startswith("{sqrtfrac:"):
                body = val[10:-1]
                num_s, den_s = body.split("|", 1)
                num_h = _render_sub_sup_html(num_s.strip(), rng, is_math=True, base_font_size_pt=base_font_size_pt)
                den_h = _render_sub_sup_html(den_s.strip(), rng, is_math=True, base_font_size_pt=base_font_size_pt)
                out.append(
                    f'<span class="sqrt-wrap sqrt-tall" data-sqrt="tall" data-sid="{tag_idx}">'
                    f'<span class="sqrt-pad"></span>'
                    f'<span class="sqrt-body">'
                    f'<span class="frac-display" data-fbar="{tag_idx * 100 + 1}">'
                    f'<span class="fnum">{num_h}</span>'
                    f'<span class="fbar-slot"></span>'
                    f'<span class="fden">{den_h}</span>'
                    f'</span></span></span>'
                )
            elif val.startswith("{sqrt:"):
                inner = val[6:-1]
                inner_h = _render_sub_sup_html(inner.strip(), rng, is_math=True, base_font_size_pt=base_font_size_pt)
                out.append(
                    f'<span class="sqrt-wrap" data-sqrt="normal" data-sid="{tag_idx}">'
                    f'<span class="sqrt-pad"></span>'
                    f'<span class="sqrt-body">{inner_h}</span>'
                    f'</span>'
                )
    return "".join(out)


# ---------------------------------------------------------------------------
# Persistent Headless Chrome CDP Client (Zero External Dependencies)
# ---------------------------------------------------------------------------

class _CDPWebSocket:
    def __init__(self, ws_url: str):
        rest = ws_url[5:]
        host_port, path = rest.split("/", 1)
        path = "/" + path
        host, port = host_port.split(":")
        self.sock = socket.create_connection((host, int(port)), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host_port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.sock.recv(4096)
        if b" 101 " not in buf:
            raise RuntimeError(f"WebSocket handshake failed: {buf!r}")
        self._id = 0

    def _send_frame(self, payload: bytes):
        mask = os.urandom(4)
        header = bytearray([0x81])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", n))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", n))
        header.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def _recv_exact(self, n: int) -> bytes:
        out = bytearray()
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise EOFError("WebSocket closed")
            out.extend(chunk)
        return bytes(out)

    def _recv_frame(self) -> bytes:
        while True:
            b1, b2 = self._recv_exact(2)
            opcode = b1 & 0x0F
            masked = (b2 & 0x80) != 0
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._recv_exact(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else None
            data = self._recv_exact(n)
            if mask:
                data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
            if opcode == 0x8:
                raise EOFError("WS close")
            if opcode == 0x9:
                continue
            if opcode in (0x1, 0x2):
                return data

    def call(self, method: str, params=None):
        self._id += 1
        cid = self._id
        msg = json.dumps({"id": cid, "method": method, "params": params or {}}).encode()
        self._send_frame(msg)
        while True:
            raw = self._recv_frame()
            resp = json.loads(raw.decode())
            if resp.get("id") == cid:
                if "error" in resp:
                    raise RuntimeError(f"CDP error {method}: {resp['error']}")
                return resp.get("result", {})

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ChromeBlockRenderer:
    """
    Persistent headless Chrome session rendering HTML/CSS blocks at exact 300 DPI
    onto transparent RGBA PNGs using BOCHKAS_Pro_VF.ttf (weight 500), plus DOM geometry
    extraction for StrokeEngine hand-drawn overlays (fraction bars, radicals, underlines,
    strikeouts, boxes, underbraces) and per-line left drift!
    """

    BASE_CSS = f"""
@font-face {{
  font-family: 'BOCHKAS_Pro';
  src: url('file://{FONT_VF_PATH}') format('truetype');
  font-weight: 100 700;
  font-style: normal;
}}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{
  background: transparent;
  color: #000000;
  font-family: 'BOCHKAS_Pro', sans-serif;
  font-weight: {FONT_WEIGHT};
  font-variation-settings: 'wght' {FONT_WEIGHT};
  font-feature-settings: "calt" 1, "liga" 1, "kern" 1;
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}}
.stage {{
  position: relative;
  padding: {PAD_TOP_CELLS * CELL_MM:.3f}mm {PAD_RIGHT_CELLS * CELL_MM:.3f}mm {PAD_BOTTOM_CELLS * CELL_MM:.3f}mm {PAD_LEFT_CELLS * CELL_MM:.3f}mm;
}}
.content-box {{
  position: relative;
  font-size: {FONT_SIZE_PT:.1f}pt;
  line-height: {LINE_HEIGHT_MM:.3f}mm;
  letter-spacing: 0;
  hyphens: manual;
  -webkit-hyphens: manual;
  overflow-wrap: break-word;
}}
.content-box.snapped {{
  padding-top: {BASELINE_OFFSET_MM:.3f}mm;
}}
.wd {{
  position: relative;
  display: inline;
}}
.lat {{
  letter-spacing: 0.04em;
}}
.num {{
  letter-spacing: 0.01em;
}}
.punc {{
  letter-spacing: 0.04em;
}}
.punc-tall {{
  margin-left: 0.03em;
  letter-spacing: 0.04em;
}}
.sp {{
  display: inline;
}}
.math-inline {{
  white-space: nowrap;
  display: inline-block;
  vertical-align: baseline;
}}
.msub {{
  font-size: 0.68em;
  position: relative;
  top: 0.24em;
  line-height: 0;
  margin-left: -0.02em;
}}
.msup {{
  font-size: 0.66em;
  position: relative;
  top: -0.34em;
  line-height: 0;
  margin-left: 0.01em;
}}
.frac-inline, .frac-display {{
  display: inline-flex;
  flex-direction: column;
  align-items: center;
  vertical-align: middle;
  line-height: 1.0;
  margin: 0 0.08em;
  white-space: nowrap;
  position: relative;
}}
.frac-inline {{
  font-size: 0.80em;
  top: -0.10em;
}}
.frac-display {{
  font-size: 0.90em;
  top: -0.06em;
}}
.fnum {{
  padding: 0 0.12em 0.02em 0.12em;
  line-height: 0.72;
}}
.fbar-slot {{
  display: block;
  width: 100%;
  height: 1.2mm;
}}
.fden {{
  padding: 0.02em 0.12em 0 0.12em;
  line-height: 0.72;
}}
.abs-bar {{
  display: inline-block;
  margin: 0 0.07em;
  transform: scaleY(1.12);
}}
.sqrt-wrap {{
  display: inline-flex;
  align-items: stretch;
  vertical-align: middle;
  position: relative;
  margin: 0 0.06em;
  padding-top: 1.8mm;
  padding-right: 1.2mm;
}}
.sqrt-pad {{
  display: inline-block;
  width: 4.2mm;
  flex-shrink: 0;
}}
.sqrt-tall .sqrt-pad {{
  width: 5.0mm;
}}
.sqrt-body {{
  display: inline-flex;
  align-items: center;
}}
.uline-target, .strike-target {{
  position: relative;
  display: inline;
}}
.pline {{
  position: relative;
  white-space: nowrap;
  height: {LINE_HEIGHT_MM:.3f}mm;
  line-height: {LINE_HEIGHT_MM:.3f}mm;
}}
.formula-block {{
  display: inline-flex;
  align-items: center;
  justify-content: center;
  white-space: nowrap;
  font-size: {FONT_SIZE_PT:.1f}pt;
  line-height: 1.05;
  padding: 1.4mm 3.0mm;
}}
.formula-block.boxed {{
  padding: 2.2mm 4.2mm;
}}
.formula-block.with-underbrace {{
  padding-top: 1.6mm;
  padding-bottom: 12.2mm;
}}
"""

    def __init__(self):
        self.port = _find_free_port()
        self.user_dir = tempfile.mkdtemp(prefix="conspect_v2_cdp_")
        self.tmp_html = Path(self.user_dir) / "block.html"
        self.proc = subprocess.Popen(
            [
                CHROME_BIN,
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                f"--remote-debugging-port={self.port}",
                f"--user-data-dir={self.user_dir}",
                "--allow-file-access-from-files",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        page_tab = None
        for _ in range(80):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=1) as r:
                    tabs = json.loads(r.read().decode())
                    page_tab = next((t for t in tabs if t.get("type") == "page"), None)
                    if page_tab:
                        break
            except Exception:
                time.sleep(0.08)
        if not page_tab:
            self.close()
            raise RuntimeError("Failed to start headless Chrome CDP")
        self.cdp = _CDPWebSocket(page_tab["webSocketDebuggerUrl"])
        self.cdp.call("Page.enable")
        self.cdp.call("Emulation.setDefaultBackgroundColorOverride", {"color": {"r": 0, "g": 0, "b": 0, "a": 0}})
        self._set_viewport(700, 1200)

    def _set_viewport(self, css_w: int, css_h: int):
        self.cdp.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": int(css_w), "height": int(css_h), "deviceScaleFactor": DSF, "mobile": False},
        )

    def close(self):
        if hasattr(self, "cdp"):
            self.cdp.close()
        if hasattr(self, "proc"):
            try:
                self.proc.terminate()
                self.proc.wait(timeout=5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        shutil.rmtree(self.user_dir, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def _load_html(self, body_html: str, extra_css: str = ""):
        doc = (
            "<!DOCTYPE html><html><head><meta charset='utf-8'>"
            f"<style>{self.BASE_CSS}\n{extra_css}</style>"
            f"</head><body>{body_html}</body></html>"
        )
        self.tmp_html.write_text(doc, encoding="utf-8")
        self.cdp.call("Page.navigate", {"url": f"file://{self.tmp_html}"})
        self.cdp.call("Runtime.evaluate", {"expression": "document.fonts.ready", "awaitPromise": True})

    def _eval_js(self, expr: str):
        res = self.cdp.call("Runtime.evaluate", {"expression": expr, "returnByValue": True})
        if "exceptionDetails" in res:
            raise RuntimeError(f"JS error: {res['exceptionDetails']}")
        return res.get("result", {}).get("value")

    def _capture_png(self, css_w: float, css_h: float) -> Image.Image:
        vp_w = max(400, int(math.ceil(css_w)) + 20)
        vp_h = max(300, int(math.ceil(css_h)) + 20)
        self._set_viewport(vp_w, vp_h)
        res = self.cdp.call(
            "Page.captureScreenshot",
            {
                "format": "png",
                "fromSurface": True,
                "omitBackground": True,
                "clip": {"x": 0, "y": 0, "width": css_w, "height": css_h, "scale": 1},
            },
        )
        raw = base64.b64decode(res["data"])
        from io import BytesIO
        im = Image.open(BytesIO(raw)).convert("RGBA")
        return enforce_monochrome_black(im)

    def _draw_overlays_from_dom(self, img: Image.Image, overlays: dict, seed: int) -> Image.Image:
        """
        Draws StrokeEngine hand-drawn overlays (fraction bars, tall/normal square roots,
        underlines, strikeouts, boxes, underbraces) directly onto the 300 DPI block RGBA
        image at exact DOM-measured coordinates, calibrated strictly to FONT_STROKE_PT (1.425 pt)!
        """
        if not any(overlays.get(k) for k in ("fbars", "sqrts", "ulines", "strikes", "boxes", "underbraces")):
            return img

        from v2_graphics import HandPen
        pen = HandPen(img, figure_id=f"blk_{seed}", seed_base=seed, margin_px=6)

        # 1. Fraction bars
        for idx, r in enumerate(overlays.get("fbars", [])):
            x0 = r["left"] * DSF
            x1 = r["right"] * DSF
            ym = (r["top"] + r["bottom"]) * 0.5 * DSF
            rng = random.Random(seed + 101 + idx)
            over = rng.uniform(1.5, 3.5)
            tilt = rng.uniform(-0.8, 0.8) * math.pi / 180.0
            dy = math.tan(tilt) * (x1 - x0) * 0.5
            pen.line(
                (x0 - over, ym - dy),
                (x1 + over, ym + dy),
                kind="bar",
                stroke_class="main",
                seed=seed + 101 + idx,
            )

        # 2. Square root radicals (hand-drawn tick + rising stroke + top vinculum calibrated to 1.425 pt!)
        for idx, r in enumerate(overlays.get("sqrts", [])):
            pad_l = r["left"] * DSF
            body_l = r["bodyLeft"] * DSF
            right_x = r["right"] * DSF
            top_y = r["top"] * DSF + 4.0
            bot_y = r["bottom"] * DSF - 2.0
            h = max(24.0, bot_y - top_y)
            p0 = (pad_l + 2.0, top_y + h * 0.54)
            p1 = (pad_l + (body_l - pad_l) * 0.34, top_y + h * 0.45)
            p2 = (pad_l + (body_l - pad_l) * 0.56, bot_y - 2.0)
            p3 = (body_l - 3.0, top_y + 2.0)
            p4 = (right_x + 4.0, top_y + 1.0)
            p5 = (right_x + 3.0, top_y + min(14.0, h * 0.16))
            pen.polyline([p0, p1, p2], kind="radical", stroke_class="main", seed=seed + 201 + idx)
            pen.line(p2, p3, kind="radical", stroke_class="main", seed=seed + 221 + idx, overshoot_start=False, overshoot_end=False)
            pen.line(p3, p4, kind="radical", stroke_class="main", seed=seed + 241 + idx, overshoot_start=False, overshoot_end=False)
            pen.line(p4, p5, kind="radical", stroke_class="main", mult=0.92, seed=seed + 261 + idx, overshoot_start=False, overshoot_end=False)

        # 3. Hand-drawn underlines (placed cleanly below baseline without overhanging into next row)
        for idx, r in enumerate(overlays.get("ulines", [])):
            x0 = r["left"] * DSF
            x1 = r["right"] * DSF
            y_base = r["bottom"] * DSF - 16.0
            rng = random.Random(seed + 301 + idx)
            tilt = rng.uniform(-1.0, 1.0) * math.pi / 180.0
            dy = math.tan(tilt) * (x1 - x0) * 0.5
            pen.line(
                (x0 - 3.0, y_base - dy),
                (x1 + 4.0, y_base + dy),
                kind="uline",
                stroke_class="main",
                seed=seed + 301 + idx,
            )

        # 4. Hand-drawn single diagonal strikeout (authentic student correction, readable, <= 1.15x text stroke)
        for idx, r in enumerate(overlays.get("strikes", [])):
            x0 = r["left"] * DSF
            x1 = r["right"] * DSF
            ym = (r["top"] + r["bottom"]) * 0.5 * DSF + 4.0
            pen.line(
                (x0 - 4.0, ym + 9.0),
                (x1 + 4.0, ym - 8.0),
                kind="strike",
                stroke_class="main",
                mult=0.96,
                seed=seed + 401 + idx,
            )

        # 5. Hand-drawn formula boxes (4 organic pen strokes with natural corner overshoot)
        for idx, r in enumerate(overlays.get("boxes", [])):
            x0 = r["left"] * DSF
            y0 = r["top"] * DSF
            x1 = r["right"] * DSF
            y1 = r["bottom"] * DSF
            pen.rect(x0, y0, x1, y1, stroke_class="main", seed=seed + 501 + idx)

        # 6. Hand-drawn horizontal bracket / underbrace (e.g. for Laplacian Δξ)
        for idx, r in enumerate(overlays.get("underbraces", [])):
            x0 = r["left"] * DSF
            x1 = r["right"] * DSF
            y0 = r["bottom"] * DSF + 6.0
            yb = y0 + 14.0
            xm = 0.5 * (x0 + x1)
            pen.line((x0, y0), (x0, yb), kind="bracket", stroke_class="main", mult=0.92, seed=seed + 601 + idx, overshoot_start=False, overshoot_end=False)
            pen.line((x0, yb), (x1, yb), kind="bracket", stroke_class="main", mult=0.92, seed=seed + 611 + idx, overshoot_start=False, overshoot_end=False)
            pen.line((x1, yb), (x1, y0), kind="bracket", stroke_class="main", mult=0.92, seed=seed + 621 + idx, overshoot_start=False, overshoot_end=False)
            pen.line((xm, yb), (xm, yb + 7.0), kind="bracket", stroke_class="main", mult=0.90, seed=seed + 631 + idx, overshoot_start=False, overshoot_end=False)

        return enforce_monochrome_black(img)

    def _collect_dom_overlays(self) -> dict:
        js = """
        (() => {
          const rect = el => {
            const b = el.getBoundingClientRect();
            return {left: b.left, top: b.top, right: b.right, bottom: b.bottom};
          };
          const fbars = [...document.querySelectorAll('.fbar-slot')].map(rect);
          const sqrts = [...document.querySelectorAll('.sqrt-wrap')].map(el => {
            const b = el.getBoundingClientRect();
            const body = el.querySelector('.sqrt-body').getBoundingClientRect();
            return {left: b.left, top: b.top, right: b.right, bottom: b.bottom, bodyLeft: body.left};
          });
          const ulines = [];
          for (const el of document.querySelectorAll('.uline-target')) {
            const rects = [...el.getClientRects()];
            for (const r of rects) {
              if (r.width > 4) ulines.push({left: r.left, top: r.top, right: r.right, bottom: r.bottom});
            }
          }
          const strikes = [];
          for (const el of document.querySelectorAll('.strike-target')) {
            const rects = [...el.getClientRects()];
            for (const r of rects) {
              if (r.width > 4) strikes.push({left: r.left, top: r.top, right: r.right, bottom: r.bottom});
            }
          }
          const boxes = [...document.querySelectorAll('[data-box="1"]')].map(rect);
          const underbraces = [...document.querySelectorAll('[data-underbrace="1"]')].map(rect);
          return {fbars, sqrts, ulines, strikes, boxes, underbraces};
        })()
        """
        return self._eval_js(js)

    def render_text_block(
        self,
        text: str,
        w_cells: float,
        seed: int,
        align: str = "left",
        font_size_pt: float = FONT_SIZE_PT,
        left_drift_mm_max: float = 2.6,
        first_line_indent_mm: float = 0.0,
        hanging_indent_mm: float = 0.0,
        center_underline: bool = False,
        line_cells: float = LINE_CELLS,
    ) -> dict:
        """
        Renders a text block (title, heading, or paragraph) strictly snapped to the 5x5 mm grid:
          Pass 1: Layout wrapped text in Chrome at exact cell width (minus drift safety),
                  detect exact visual line count & word-line assignments via DOM rects.
          Pass 2: Re-render each line (for multi-line left-aligned blocks) with smooth organic
                  per-line left drift (0..left_drift_mm_max) while locking every line's baseline
                  strictly onto the 5x5 mm grid!
        Returns dict with PIL Image (RGBA pure #000000), w_cells, h_cells, n_lines, line_texts, etc.
        """
        rng = random.Random(seed)
        # Reserve slight horizontal safety for per-line left drift so text never clips past right boundary
        drift_reserve_mm = left_drift_mm_max if (align == "left" and left_drift_mm_max > 0) else 0.0
        inner_w_mm = w_cells * CELL_MM - drift_reserve_mm
        line_h_mm = line_cells * CELL_MM

        # Wrap whole text if center_underline requested
        src_text = f"{{u:{text}}}" if center_underline else text
        inner_html = markup_to_html(src_text, seed=seed, is_math_block=False, base_font_size_pt=font_size_pt)

        extra_css = f"""
        .content-box {{
          width: {inner_w_mm:.3f}mm;
          text-align: {align};
          font-size: {font_size_pt:.1f}pt;
          line-height: {line_h_mm:.3f}mm;
          text-indent: {first_line_indent_mm:.2f}mm;
          padding-left: {hanging_indent_mm:.2f}mm;
        }}
        """
        body = f'<div class="stage"><div id="box" class="content-box snapped">{inner_html}</div></div>'
        self._load_html(body, extra_css=extra_css)

        # Measure exact number of visual lines (ignoring sub/sup/fnum/fden internal vertical stacks!)
        _LINE_COUNT_JS = """
            (() => {
              const box = document.getElementById('box');
              const lines = [];
              const walker = document.createTreeWalker(box, NodeFilter.SHOW_TEXT, null);
              let node;
              while ((node = walker.nextNode())) {
                if (!node.nodeValue.trim()) continue;
                const pel = node.parentElement;
                if (pel && pel.closest('.fnum, .fden, .msub, .msup')) continue;
                const range = document.createRange();
                range.selectNodeContents(node);
                for (const r of range.getClientRects()) {
                  if (r.width < 1 || r.height < 2) continue;
                  const yc = (r.top + r.bottom) * 0.5;
                  let found = false;
                  for (const L of lines) {
                    if (Math.abs(L.yc - yc) < 18) {
                      L.left = Math.min(L.left, r.left);
                      L.right = Math.max(L.right, r.right);
                      found = true;
                      break;
                    }
                  }
                  if (!found) lines.push({yc, left: r.left, right: r.right});
                }
              }
              // Fallback if block consists exclusively of a fraction
              if (lines.length === 0) {
                for (const el of box.querySelectorAll('.frac-inline, .frac-display')) {
                  const r = el.getBoundingClientRect();
                  lines.push({yc: (r.top + r.bottom) * 0.5, left: r.left, right: r.right});
                }
              }
              lines.sort((a, b) => a.yc - b.yc);
              const stage = document.querySelector('.stage').getBoundingClientRect();
              return {
                n_lines: Math.max(1, lines.length),
                stage_w_css: stage.width,
                stage_h_css: stage.height,
                lines: lines
              };
            })()
        """
        metrics = self._eval_js(_LINE_COUNT_JS)
        n_lines = int(metrics["n_lines"])

        if align == "left" and left_drift_mm_max > 0 and n_lines >= 1:
            # Generate smooth Ornstein-Uhlenbeck left drift (0 .. left_drift_mm_max) per line!
            mu = rng.uniform(0.4, min(1.4, left_drift_mm_max * 0.55))
            drifts = []
            cur = rng.uniform(0.0, left_drift_mm_max * 0.65)
            for li in range(n_lines + 3):
                if li > 0:
                    step = (mu - cur) * 0.35 + rng.gauss(0.0, 0.65)
                    step = max(-1.3, min(1.3, step))
                    cur = max(0.0, min(left_drift_mm_max, cur + step))
                drifts.append(round(cur, 2))
            floats_html = "".join(
                f'<div style="float:left;clear:left;width:{d:.2f}mm;height:{line_h_mm:.3f}mm;"></div>'
                for d in drifts
            )
            extra_css_2 = f"""
            .content-box {{
              width: {w_cells * CELL_MM:.3f}mm;
              text-align: left;
              font-size: {font_size_pt:.1f}pt;
              line-height: {line_h_mm:.3f}mm;
              text-indent: {first_line_indent_mm:.2f}mm;
              padding-left: {hanging_indent_mm:.2f}mm;
            }}
            """
            body_2 = f'<div class="stage"><div id="box" class="content-box snapped">{floats_html}{inner_html}</div></div>'
            self._load_html(body_2, extra_css=extra_css_2)
            metrics = self._eval_js(_LINE_COUNT_JS)
            n_lines = int(metrics["n_lines"])
            line_drifts = drifts[:n_lines]
        else:
            line_drifts = [0.0] * n_lines

        overlays = self._collect_dom_overlays()
        # Extra 1-cell breathing room if a single-line block contains an inline fraction so bar/den stay crisp
        has_frac = len(overlays.get("fbars", [])) > 0
        h_cells = int(math.ceil(n_lines * line_cells))
        if has_frac and line_cells <= 2.0:
            h_cells = max(h_cells, n_lines * 2 + 1)
        stage_w_css = (w_cells + PAD_LEFT_CELLS + PAD_RIGHT_CELLS) * CELL_CSS_PX
        stage_h_css = (h_cells + PAD_TOP_CELLS + PAD_BOTTOM_CELLS) * CELL_CSS_PX

        img = self._capture_png(stage_w_css, stage_h_css)
        img = self._draw_overlays_from_dom(img, overlays, seed=seed)

        return {
            "image": img,
            "w_cells": w_cells,
            "h_cells": h_cells,
            "n_lines": n_lines,
            "line_drifts_mm": line_drifts,
            "anchor_px": [PAD_LEFT_PX, PAD_TOP_PX],
            "font_size_pt": font_size_pt,
        }

    def render_text_block_autofit(self, blk: dict, seed: int) -> dict:
        """
        Renders a text block; if single_line=True and it wrapped onto >1 line,
        steps font_size_pt down gently (max -5 pt, floor 26.5 pt) to stay on 1 crisp line!
        """
        sz = float(blk.get("font_size_pt", FONT_SIZE_PT))
        single = bool(blk.get("single_line", False))
        min_sz = max(26.5, sz - 5.5)
        while True:
            res = self.render_text_block(
                text=blk["text"],
                w_cells=blk["w_cells"],
                seed=seed,
                align=blk.get("align", "left"),
                font_size_pt=sz,
                left_drift_mm_max=blk.get(
                    "left_drift_mm_max",
                    0.0 if blk["kind"] == "title" else (1.2 if blk["kind"] == "heading" else 2.2),
                ),
                hanging_indent_mm=blk.get("hanging_indent_mm", 0.0),
                center_underline=blk.get("center_underline", blk["kind"] == "title"),
                line_cells=blk.get("line_cells", LINE_CELLS),
            )
            if not single or res["n_lines"] <= 1 or sz - 1.0 < min_sz:
                return res
            sz -= 1.0

    def render_formula_block(
        self,
        expr: str,
        w_cells: float,
        seed: int,
        boxed: bool = False,
        align: str = "center",
        font_size_pt: float = FONT_SIZE_PT,
        underbrace_target: str = None,
        underbrace_label: str = None,
        min_h_cells: int = 3,
    ) -> dict:
        """
        Renders a standalone or boxed formula block using BOCHKAS_Pro_VF (weight 500)
        plus StrokeEngine hand-drawn bars, radicals, boxes, and optional underbrace.
        Quantizes vertical height strictly to integer grid cells (5 mm steps).
        """
        inner_html = markup_to_html(expr, seed=seed, is_math_block=True, base_font_size_pt=font_size_pt)
        if underbrace_target and underbrace_label:
            # Keep LHS & RHS on ONE exact horizontal axis by positioning the Δξ label absolutely below LHS!
            t_html = markup_to_html(underbrace_target, seed=seed + 777, is_math_block=True, base_font_size_pt=font_size_pt)
            l_html = markup_to_html(underbrace_label, seed=seed + 888, is_math_block=True, base_font_size_pt=font_size_pt)
            rest_expr = expr.replace(underbrace_target, "", 1)
            r_html = markup_to_html(rest_expr, seed=seed + 999, is_math_block=True, base_font_size_pt=font_size_pt)
            inner_html = (
                f'<span class="ub-group" style="position:relative;display:inline-flex;align-items:center;">'
                f'<span data-underbrace="1" style="display:inline-flex;align-items:center;">{t_html}</span>'
                f'<span style="position:absolute;top:100%;left:0;right:0;text-align:center;margin-top:2.2mm;font-size:{font_size_pt*0.88:.1f}pt;">{l_html}</span>'
                f'</span>'
                f'<span style="display:inline-flex;align-items:center;margin-left:0.15em;">{r_html}</span>'
            )

        box_attr = ' data-box="1"' if boxed else ""
        cls_extra = (" boxed" if boxed else "") + (" with-underbrace" if underbrace_label else "")
        justify = {"left": "flex-start", "center": "center", "right": "flex-end"}.get(align, "center")
        extra_css = f"""
        .fwrap {{
          width: {w_cells * CELL_MM:.3f}mm;
          display: flex;
          justify-content: {justify};
          align-items: center;
          padding-top: {2.4 if boxed else 1.0:.1f}mm;
        }}
        .formula-block {{
          font-size: {font_size_pt:.1f}pt;
        }}
        """
        body = (
            f'<div class="stage"><div class="fwrap">'
            f'<div class="formula-block{cls_extra}"{box_attr}>{inner_html}</div>'
            f'</div></div>'
        )
        self._load_html(body, extra_css=extra_css)
        m = self._eval_js(
            """
            (() => {
              const fb = document.querySelector('.formula-block').getBoundingClientRect();
              return {w: fb.width, h: fb.height};
            })()
            """
        )
        content_h_mm = m["h"] / CSS_PX_PER_MM
        # Reserve 3.2mm top clearance for boxed formulas so box top edge never grazes descenders above
        top_clr_mm = 3.4 if boxed else 0.8
        h_cells = max(min_h_cells, int(math.ceil((content_h_mm + top_clr_mm + 0.6) / CELL_MM)))
        stage_w_css = (w_cells + PAD_LEFT_CELLS + PAD_RIGHT_CELLS) * CELL_CSS_PX
        stage_h_css = (h_cells + PAD_TOP_CELLS + PAD_BOTTOM_CELLS) * CELL_CSS_PX

        # Bias vertical centering slightly downward inside h_cells so top border stays clear of previous line's descenders
        extra_css_centered = extra_css + (
            f"\n.fwrap {{ height: {h_cells * CELL_MM:.3f}mm; padding-top: {top_clr_mm:.2f}mm; padding-bottom: 0.4mm; align-items: flex-start; }}"
        )
        self._load_html(body, extra_css=extra_css_centered)
        overlays = self._collect_dom_overlays()

        img = self._capture_png(stage_w_css, stage_h_css)
        img = self._draw_overlays_from_dom(img, overlays, seed=seed)
        return {
            "image": img,
            "w_cells": w_cells,
            "h_cells": h_cells,
            "n_lines": 1,
            "anchor_px": [PAD_LEFT_PX, PAD_TOP_PX],
            "font_size_pt": font_size_pt,
            "content_w_mm": round(m["w"] / CSS_PX_PER_MM, 2),
            "content_h_mm": round(content_h_mm, 2),
        }

    def render_label_png(
        self,
        text: str,
        seed: int,
        font_size_pt: float = 28.0,
        underline: bool = False,
        is_math: bool = False,
    ) -> Image.Image:
        """
        Renders a tightly cropped transparent label PNG using BOCHKAS_Pro_VF (weight 500)
        at 300 DPI for stamping onto hand-drawn physics diagrams!
        """
        src = f"{{u:{text}}}" if underline else text
        inner_html = markup_to_html(src, seed=seed, is_math_block=is_math)
        extra_css = f"""
        .lbl {{
          display: inline-block;
          white-space: nowrap;
          font-size: {font_size_pt:.1f}pt;
          line-height: 1.25;
          padding: 3mm 3mm 4mm 3mm;
        }}
        """
        body = f'<div class="lbl">{inner_html}</div>'
        self._load_html(body, extra_css=extra_css)
        m = self._eval_js(
            "(() => { const b = document.querySelector('.lbl').getBoundingClientRect(); return {w: b.width, h: b.height}; })()"
        )
        overlays = self._collect_dom_overlays()
        img = self._capture_png(max(20.0, m["w"] + 4.0), max(20.0, m["h"] + 4.0))
        img = self._draw_overlays_from_dom(img, overlays, seed=seed)
        # Tight crop with 4 px padding
        arr = np.array(img)
        ys, xs = np.where(arr[:, :, 3] > 8)
        if len(ys) == 0:
            return img
        y0 = max(0, int(ys.min()) - 4)
        y1 = min(img.height, int(ys.max()) + 5)
        x0 = max(0, int(xs.min()) - 4)
        x1 = min(img.width, int(xs.max()) + 5)
        return img.crop((x0, y0, x1, y1))


# ---------------------------------------------------------------------------
# Modular Block Cache & Page Compositor (Conspect_RENDER--attempt_N)
# ---------------------------------------------------------------------------

class GridConspectPipeline:
    """
    Manages:
      - Conspect_RENDER/Conspect_RENDER--attempt_N/Conspect_RENDER--blocks/
      - Conspect_RENDER/Conspect_RENDER--attempt_N/Conspect_RENDER--pages/
      - Conspect_RESULT/Conspect_RESULT--attempt_N/Конспект_attempt_N.{docx,pdf}
    Supports hash-based caching so editing a single block re-renders ONLY that block
    and recomposes pages instantly.
    """

    def __init__(self, attempt_n: int):
        self.attempt_n = attempt_n
        self.render_dir = RENDER_ROOT / f"Conspect_RENDER--attempt_{attempt_n}"
        self.blocks_dir = self.render_dir / "Conspect_RENDER--blocks"
        self.pages_dir = self.render_dir / "Conspect_RENDER--pages"
        self.result_dir = RESULT_DIR / f"Conspect_RESULT--attempt_{attempt_n}"

        for d in (self.render_dir, self.blocks_dir, self.pages_dir, self.result_dir):
            d.mkdir(parents=True, exist_ok=True)

        self.blocks_meta_path = self.render_dir / "blocks_meta.json"
        self.manifest_path = self.render_dir / "manifest.json"
        self.layout_path = self.render_dir / "layout.json"

    @staticmethod
    def _spec_hash(spec: dict) -> str:
        payload = json.dumps(
            {"v": ENGINE_VERSION, "font_mtime": int(FONT_VF_PATH.stat().st_mtime), "spec": spec},
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def save_block(self, block_id: str, img: Image.Image, meta: dict) -> Path:
        img = enforce_monochrome_black(img)
        p = self.blocks_dir / f"{block_id}.png"
        img.save(p, optimize=True)
        meta_copy = {k: v for k, v in meta.items() if k != "image"}
        meta_copy["png"] = p.name
        meta_copy["px_size"] = [img.width, img.height]
        return p

    def compose_pages(self, placements: list, blocks_meta: dict) -> list:
        """
        Composes full B5 300 DPI pages (1713x2388 px, pure monochrome RGBA) by
        alpha-compositing each cached block PNG onto its exact grid coordinates (col, row).
        """
        by_page = {}
        for pl in placements:
            by_page.setdefault(pl["page"], []).append(pl)

        # Clean stale page PNGs if page count shrank
        for old in self.pages_dir.glob("page_*.png"):
            old.unlink()

        page_paths = []
        for pg_num in sorted(by_page.keys()):
            canvas = Image.new("RGBA", (PAGE_W_PX, PAGE_H_PX), (0, 0, 0, 0))
            for pl in by_page[pg_num]:
                bid = pl["id"]
                meta = blocks_meta[bid]
                blk_img = Image.open(self.blocks_dir / meta["png"]).convert("RGBA")
                ax, ay = meta["anchor_px"]
                dest_x = int(round(pl["col"] * CELL_PX)) - ax
                dest_y = int(round(pl["row"] * CELL_PX)) - ay
                # Safely composite even if transparent padding overhangs slightly beyond canvas edges
                src_x0 = max(0, -dest_x)
                src_y0 = max(0, -dest_y)
                dst_x0 = max(0, dest_x)
                dst_y0 = max(0, dest_y)
                w_copy = min(blk_img.width - src_x0, PAGE_W_PX - dst_x0)
                h_copy = min(blk_img.height - src_y0, PAGE_H_PX - dst_y0)
                if w_copy > 0 and h_copy > 0:
                    crop = blk_img.crop((src_x0, src_y0, src_x0 + w_copy, src_y0 + h_copy))
                    canvas.alpha_composite(crop, dest=(dst_x0, dst_y0))

            canvas = enforce_monochrome_black(canvas)
            out_p = self.pages_dir / f"page_{pg_num:02d}.png"
            canvas.save(out_p, dpi=(DPI, DPI), optimize=True)
            page_paths.append(out_p)
        return page_paths

    def build_docx(self, page_paths: list) -> Path:
        """
        Builds a clean full-bleed B5 DOCX (exact CORE.docx 8220x11460 twips, zero margins)
        with one full-sheet 300 DPI page PNG per page and zero trailing blank pages.
        """
        doc = docx.Document()
        sec = doc.sections[0]
        sec.page_width = Emu(PAGE_W_TWIPS * 635)
        sec.page_height = Emu(PAGE_H_TWIPS * 635)
        sec.top_margin = Emu(0)
        sec.bottom_margin = Emu(0)
        sec.left_margin = Emu(0)
        sec.right_margin = Emu(0)
        sec.header_distance = Emu(0)
        sec.footer_distance = Emu(0)

        # Clear initial empty paragraph if present
        if doc.paragraphs:
            p0 = doc.paragraphs[0]._element
            p0.getparent().remove(p0)

        # Exact EMU width/height (tiny -1 pt vertical safety prevents Word/Pages from pushing an extra blank page!)
        img_w_emu = Emu(PAGE_W_TWIPS * 635)
        img_h_emu = Emu((PAGE_H_TWIPS - 10) * 635)

        for idx, pp in enumerate(page_paths):
            p = doc.add_paragraph()
            pPr = p._p.get_or_add_pPr()
            pPr.append(parse_xml(f'<w:spacing {nsdecls("w")} w:before="0" w:after="0" w:line="240" w:lineRule="auto"/>'))
            if idx > 0:
                pPr.append(parse_xml(f'<w:pageBreakBefore {nsdecls("w")}/>'))
            run = p.add_run()
            run.add_picture(str(pp), width=img_w_emu, height=img_h_emu)

        out_docx = self.result_dir / f"Конспект_attempt_{self.attempt_n}.docx"
        doc.save(str(out_docx))
        return out_docx

    def export_pdf_via_pages(self, docx_path: Path) -> Path:
        """Exports the DOCX to PDF via native macOS Apple Pages."""
        out_pdf = self.result_dir / f"Конспект_attempt_{self.attempt_n}.pdf"
        if out_pdf.exists():
            out_pdf.unlink()
        script = f'''
        set inputDoc to POSIX file "{docx_path}"
        set outputPdf to POSIX file "{out_pdf}"
        tell application "Pages"
            set doc to open inputDoc
            export doc to outputPdf as PDF
            close doc saving no
        end tell
        '''
        subprocess.run(["osascript", "-e", script], check=True, timeout=120)
        return out_pdf


# ---------------------------------------------------------------------------
# Run Manager & Manifest Auto-Normalizer (Token-Efficient Defaults for LLMs)
# ---------------------------------------------------------------------------

class RunManagerV2:
    """Manages attempt numbering and reference archival without legacy V1 dependencies."""

    @staticmethod
    def get_next_attempt() -> int:
        nums = []
        for root, pat in (
            (RESULT_DIR, "Conspect_RESULT--attempt_*"),
            (RENDER_ROOT, "Conspect_RENDER--attempt_*"),
            (OUTDATED_ROOT, "Conspect_OUTDATED_REFERENCES--attempt_*"),
        ):
            if not root.exists():
                continue
            for p in root.glob(pat):
                m = re.search(r"attempt_(\d+)$", p.name)
                if m:
                    nums.append(int(m.group(1)))
        if not nums:
            return 1
        max_n = max(nums)
        res_dir = RESULT_DIR / f"Conspect_RESULT--attempt_{max_n}"
        if res_dir.exists() and any(f.suffix in (".docx", ".pdf") for f in res_dir.iterdir()):
            return max_n + 1
        return max_n

    @staticmethod
    def archive_references(attempt_n: int) -> int:
        out_dir = OUTDATED_ROOT / f"Conspect_OUTDATED_REFERENCES--attempt_{attempt_n}"
        out_dir.mkdir(parents=True, exist_ok=True)
        moved = 0
        if REFERENCES_DIR.exists():
            for f in sorted(REFERENCES_DIR.iterdir()):
                if f.name.startswith("."):
                    continue
                shutil.move(str(f), str(out_dir / f.name))
                moved += 1
        return moved


def normalize_manifest(raw_manifest: list) -> list:
    """
    Fills sensible V2 grid defaults so LLMs can write minimal-token manifests:
      - Auto-generates missing block ids (b01, b02, ...)
      - Defaults col=MARGIN_LEFT_CELLS (2), w_cells=USABLE_COLS (26), gap_after=0
      - Auto-sets hanging_indent_mm=3.5 for sub-bullets starting with '- '
      - Auto-sets line_cells=2.5 when text contains {frac:...}
      - Auto-sets keep_with_next=True on titles & headings
      - For row_pair: auto-assigns left/right col & w_cells if omitted
    """
    counter = [0]

    def norm_leaf(blk: dict, default_col: int = MARGIN_LEFT_CELLS, default_w: int = USABLE_COLS) -> dict:
        counter[0] += 1
        b = dict(blk)
        kind = b.get("kind", "paragraph")
        b["kind"] = kind
        if not b.get("id"):
            b["id"] = f"b{counter[0]:02d}_{kind[:4]}"
        b.setdefault("col", default_col)
        if kind == "diagram" and "spec" in b:
            b.setdefault("w_cells", b["spec"].get("w_cells", default_w))
        else:
            b.setdefault("w_cells", default_w)
        b.setdefault("gap_after", 1 if kind == "title" else 0)

        if kind == "title":
            b.setdefault("align", "center")
            b.setdefault("font_size_pt", 36.0)
            b.setdefault("center_underline", True)
            b.setdefault("keep_with_next", True)
        elif kind == "heading":
            b.setdefault("keep_with_next", True)
        elif kind == "paragraph":
            txt = b.get("text", "")
            if txt.startswith("- ") and "hanging_indent_mm" not in b and b["w_cells"] >= 20:
                b["hanging_indent_mm"] = 3.5
            if ("{frac:" in txt or "{sqrtfrac:" in txt) and "line_cells" not in b:
                b["line_cells"] = 2.5
        elif kind == "formula":
            b.setdefault("align", "center")
            b.setdefault("boxed", False)
            b.setdefault("min_h_cells", 5 if b.get("boxed") or "{frac:" in b.get("expr", "") or "{sqrtfrac:" in b.get("expr", "") else 4)
        return b

    out = []
    for item in raw_manifest:
        if item.get("kind") == "row_pair":
            counter[0] += 1
            rp = dict(item)
            rp.setdefault("id", f"row_{counter[0]:02d}")
            rp.setdefault("gap_after", 0)
            left_raw = rp.get("left", [])
            right_raw = rp.get("right", [])
            # Auto split 26 cols cleanly if child cols/widths omitted
            l_w = left_raw[0].get("w_cells", left_raw[0].get("spec", {}).get("w_cells", 13)) if left_raw else 13
            r_col = MARGIN_LEFT_CELLS + l_w
            r_w = max(4, (MARGIN_LEFT_CELLS + USABLE_COLS) - r_col)
            rp["left"] = [norm_leaf(b, MARGIN_LEFT_CELLS, l_w) for b in left_raw]
            rp["right"] = [norm_leaf(b, r_col, r_w) for b in right_raw]
            out.append(rp)
        else:
            out.append(norm_leaf(item))
    return out
