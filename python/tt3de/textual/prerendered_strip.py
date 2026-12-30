# -*- coding: utf-8 -*-
"""
A Textual ``Strip`` created from the text Textual would render for it.

The canvas export writes, in Rust, the exact text ``Strip.render`` produces for a
row on a truecolor console. Textual's display path only asks a strip for that text,
so the segments of the row are not needed to draw it. ``PrerenderedStrip`` keeps
the text and builds the segments only when something reads them (a crop or a cut
because another widget overlaps the view, a filter, a comparison).

This relies on three private attributes of ``textual.strip.Strip``
(``_segments``, ``_render_cache``, ``_cell_count``). ``PRERENDER_SUPPORTED`` is
False when the installed Textual does not have them; the callers then export
plain segments.
"""

from __future__ import annotations

from rich.color import Color
from rich.console import Console
from rich.segment import Segment
from rich.style import Style
from textual.strip import Strip

_STRIP_SLOTS = tuple(getattr(Strip, "__slots__", ()))
_SEGMENTS_SLOT = Strip.__dict__.get("_segments")

PRERENDER_SUPPORTED: bool = (
    _SEGMENTS_SLOT is not None
    and hasattr(_SEGMENTS_SLOT, "__set__")
    and "_render_cache" in _STRIP_SLOTS
    and "_cell_count" in _STRIP_SLOTS
)

_RESET = "\x1b[0m"
_MAX_STYLES = 16384
# "38;2;r;g;b;48;2;r;g;b" -> Style
_styles: dict[str, Style] = {}


def console_is_truecolor(console: Console) -> bool:
    """True when Textual renders strips for ``console`` with 24 bit colours."""
    return console.color_system in (None, "truecolor")


def _style_from_codes(codes: str) -> Style:
    fields = codes.split(";")
    style = Style.from_color(
        Color.from_rgb(int(fields[2]), int(fields[3]), int(fields[4])),
        Color.from_rgb(int(fields[7]), int(fields[8]), int(fields[9])),
    )
    if len(_styles) >= _MAX_STYLES:
        _styles.clear()
    _styles[codes] = style
    return style


def segments_from_ansi(ansi: str) -> list[Segment]:
    """
    Segments of a row from its text, as written by ``to_textual_ansi``.

    The text is a sequence of ``ESC[38;2;r;g;b;48;2;r;g;bm<glyphs>ESC[0m``.
    """
    segments: list[Segment] = []
    append = segments.append
    get_style = _styles.get
    for run in ansi.split(_RESET):
        if run:
            codes, _, text = run.partition("m")
            codes = codes[2:]
            append(Segment(text, get_style(codes) or _style_from_codes(codes)))
    return segments


class PrerenderedStrip(Strip):
    """A strip known by its rendered text; its segments are built on demand."""

    __slots__ = ("_ansi",)

    def __init__(self, ansi: str, cell_length: int) -> None:
        super().__init__((), cell_length)
        _SEGMENTS_SLOT.__set__(self, None)
        self._ansi = ansi
        self._render_cache = ansi
        # every glyph of the canvas is one character in one cell
        self._cell_count = cell_length

    @property
    def _segments(self) -> list[Segment]:
        segments = _SEGMENTS_SLOT.__get__(self)
        if segments is None:
            segments = segments_from_ansi(self._ansi)
            _SEGMENTS_SLOT.__set__(self, segments)
        return segments

    @_segments.setter
    def _segments(self, segments: list[Segment]) -> None:
        _SEGMENTS_SLOT.__set__(self, segments)

    @property
    def segments_built(self) -> bool:
        """True once something has read the segments (for tests and profiling)."""
        return _SEGMENTS_SLOT.__get__(self) is not None
