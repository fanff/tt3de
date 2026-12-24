# -*- coding: utf-8 -*-
"""
Launch any demo under ``demos/2d/`` or ``demos/3d/`` from a Textual menu.

Each demo describes itself. The menu reads two things from the source text of a
demo file, without importing it:

- the docstring: its first line is ``Title: summary`` (the file name is the
  title when there is no ``:``), the rest is shown in the details pane;
- ``DEMO_TAGS``: a tuple of tags at module level, for example
  ``DEMO_TAGS = ("scene", "interactive", "ttsl")``. The folder gives one more
  tag, ``2d`` or ``3d``. The known tags are in ``TAG_GROUPS`` below.

In the menu:

- type in the search box (``/``) to filter by name, description or tag;
- click a tag, or go to the tags (``t``) and press ``space``: only the demos
  that carry every selected tag stay. The number on a tag is the number of
  demos you would get by selecting it;
- ``Enter`` runs the highlighted demo, ``Escape`` comes back from it. A rolling
  median FPS overlay (last 50 samples) is shown while a demo runs.

Run from the repository root (``models/`` and other assets are cwd-relative):

    uv run python demos/all.py
    uv run python demos/all.py --tag game --tag 3d    # start with tags selected
    uv run python demos/all.py --list                 # print the demos, no menu

The launcher lists demo files immediately and imports a module only when you
select it, so a slow or failing import cannot block the menu. The process
working directory is set to the repo root on startup so asset paths resolve.
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import inspect
import os
import re
import statistics
import sys
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
from time import perf_counter
from typing import Callable, Iterable, Literal

from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.geometry import Size
from textual.message import Message
from textual.screen import Screen
from textual.widget import Widget
from textual.widgets import Footer, Header, Input, OptionList, Static
from textual.widgets.option_list import Option

from tt3de.textual_standalone import TT3DViewStandAlone


REPO_ROOT = Path(__file__).resolve().parents[1]

DEMO_TAGS_NAME = "DEMO_TAGS"


# --------------------------------------------------------------------------
# Tags
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class TagGroup:
    """Tags that answer the same question, drawn in the same color."""

    name: str
    text_color: str  # for a tag written on the background
    fill_color: str  # background of a selected tag
    tags: dict[str, str]  # tag -> what it means


TAG_GROUPS: tuple[TagGroup, ...] = (
    TagGroup(
        "dimension",
        "$text-primary",
        "$primary",
        {
            "2d": "a flat scene, from demos/2d",
            "3d": "a scene with a camera and depth, from demos/3d",
        },
    ),
    TagGroup(
        "kind",
        "$text-accent",
        "$accent",
        {
            "basics": "small, one feature at a time: read these first",
            "scene": "a complete scene to watch or to play with",
            "game": "rules, a goal and a way to lose or win",
        },
    ),
    TagGroup(
        "input",
        "$text-success",
        "$success",
        {
            "interactive": "reacts to the mouse or to the keyboard",
        },
    ),
    TagGroup(
        "technique",
        "$text-secondary",
        "$secondary",
        {
            "ttsl": "a TTSL shader written in the demo",
            "glyphs": "characters carry the picture, not only colored blocks",
            "half-block": "two colors per cell with the half block",
            "lights": "lights from the LightBuffer",
            "textures": "a texture, loaded from a file or made in code",
            "transparency": "shapes drawn over the scene in the transparent pass",
            "text": "text written over the picture with draw_text",
            "assets": "needs files from models/ (or a download)",
        },
    ),
)

# Tags that are not in TAG_GROUPS still work; they come last, in this color.
OTHER_TAGS = TagGroup("other", "$text-warning", "$warning", {})

KIND_TAGS: tuple[str, ...] = tuple(TAG_GROUPS[1].tags)
KNOWN_TAGS: dict[str, str] = {
    tag: meaning for group in TAG_GROUPS for tag, meaning in group.tags.items()
}
_TAG_GROUP: dict[str, TagGroup] = {
    tag: group for group in TAG_GROUPS for tag in group.tags
}
_TAG_ORDER: dict[str, int] = {tag: i for i, tag in enumerate(KNOWN_TAGS)}


def tag_group(tag: str) -> TagGroup:
    return _TAG_GROUP.get(tag, OTHER_TAGS)


def sort_tags(tags: Iterable[str]) -> list[str]:
    """Known tags in the order of ``TAG_GROUPS``, then the others by name."""
    return sorted(set(tags), key=lambda t: (_TAG_ORDER.get(t, len(_TAG_ORDER)), t))


# --------------------------------------------------------------------------
# What a demo says about itself (read from the source, no import)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class DemoMetadata:
    title: str
    summary: str
    doc: str  # the docstring after its first paragraph
    tags: tuple[str, ...]  # declared in the file; the folder tag is not in it


_UPPER_WORDS = {"ttsl": "TTSL", "2d": "2D", "3d": "3D"}
_MAX_TITLE = 40


def title_from_stem(stem: str) -> str:
    """``ttsl_texture_cube`` -> ``TTSL texture cube``."""
    words = [_UPPER_WORDS.get(w, w) for w in stem.split("_") if w]
    text = " ".join(words)
    return text[:1].upper() + text[1:]


def _plain(text: str) -> str:
    """Drop the reStructuredText marks of a docstring line."""
    return text.replace("``", "").replace("**", "")


def split_docstring(stem: str, doc: str | None) -> tuple[str, str, str]:
    """Return ``(title, summary, rest)`` from a module docstring."""
    paragraphs = (doc or "").strip().split("\n\n", 1)
    first = " ".join(line.strip() for line in paragraphs[0].splitlines()).strip()
    rest = paragraphs[1].strip("\n") if len(paragraphs) > 1 else ""
    head, sep, tail = first.partition(": ")
    if sep and len(head) <= _MAX_TITLE:
        title, summary = _plain(head), tail
    else:
        title, summary = title_from_stem(stem), first
    summary = _plain(summary).strip()
    return title, summary[:1].upper() + summary[1:], rest


def _declared_tags(tree: ast.Module) -> tuple[str, ...]:
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        if not any(isinstance(t, ast.Name) and t.id == DEMO_TAGS_NAME for t in targets):
            continue
        try:
            found = ast.literal_eval(value)
        except ValueError:
            return ()
        if isinstance(found, str):
            found = (found,)
        if not isinstance(found, (tuple, list, set, frozenset)):
            return ()
        tags = [t.strip().lower() for t in found if isinstance(t, str) and t.strip()]
        return tuple(dict.fromkeys(tags))
    return ()


def read_demo_metadata(path: Path) -> DemoMetadata:
    """Title, summary and tags of a demo file. Never raises, never imports."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return DemoMetadata(title_from_stem(path.stem), "", "", ())
    title, summary, rest = split_docstring(path.stem, ast.get_docstring(tree))
    return DemoMetadata(title, summary, rest, _declared_tags(tree))


# --------------------------------------------------------------------------
# Finding and loading the demos
# --------------------------------------------------------------------------


def discover_demo_paths(repo_root: Path) -> list[tuple[Literal["2d", "3d"], Path]]:
    """Return sorted ``(category, path)`` pairs for each ``demos/{2d,3d}/*.py``."""
    out: list[tuple[Literal["2d", "3d"], Path]] = []
    for sub in ("2d", "3d"):
        d = repo_root / "demos" / sub
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.py")):
            out.append((sub, p.resolve()))
    return out


def load_demo_module(category: str, path: Path):
    """Load a demo file as a module (no ``demos`` package required)."""
    module_name = f"tt3de_demo_launcher.{category}.{path.stem}"
    existing = sys.modules.get(module_name)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load module spec for {path}")
    mod = importlib.util.module_from_spec(spec)
    # Register before exec so dataclasses / Textual widgets can resolve ``__module__``.
    sys.modules[module_name] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    return mod


def find_standalone_view_class(
    module,
) -> tuple[type[TT3DViewStandAlone] | None, str | None]:
    """Find exactly one concrete ``TT3DViewStandAlone`` subclass defined in *module*."""
    candidates: list[type[TT3DViewStandAlone]] = []
    for _, obj in inspect.getmembers(module, inspect.isclass):
        if getattr(obj, "__module__", None) != module.__name__:
            continue
        if not issubclass(obj, TT3DViewStandAlone) or obj is TT3DViewStandAlone:
            continue
        if inspect.isabstract(obj):
            continue
        candidates.append(obj)
    if len(candidates) == 1:
        return candidates[0], None
    if len(candidates) == 0:
        return None, "No TT3DViewStandAlone subclass found in module."
    names = ", ".join(sorted(c.__name__ for c in candidates))
    return None, f"Multiple viewer classes ({names}); expected exactly one."


@dataclass(frozen=True)
class DemoEntry:
    category: Literal["2d", "3d"]
    path: Path
    label: str  # "3d/ttsl_planet.py": unique, used as the id of the menu row
    view_cls: type[TT3DViewStandAlone] | None
    widget_factory: Callable[[], Widget] | None
    load_error: str | None
    title: str = ""
    summary: str = ""
    doc: str = ""
    tags: tuple[str, ...] = ()  # the folder tag, then the tags of the file

    @property
    def is_loaded(self) -> bool:
        return self.view_cls is not None or self.widget_factory is not None


def find_launcher_widget_factory(
    module,
) -> tuple[Callable[[], Widget] | None, str | None]:
    """Return optional ``build_demo_widget`` factory for launcher-only wrappers."""
    factory = getattr(module, "build_demo_widget", None)
    if factory is None:
        return None, None
    if not callable(factory):
        return None, "`build_demo_widget` exists but is not callable."
    return factory, None


def stub_demo_entry(category: Literal["2d", "3d"], path: Path) -> DemoEntry:
    """Menu row that has not imported the demo file yet."""
    meta = read_demo_metadata(path)
    return DemoEntry(
        category,
        path,
        f"{category}/{path.name}",
        None,
        None,
        None,
        title=meta.title,
        summary=meta.summary,
        doc=meta.doc,
        tags=tuple(sort_tags((category, *meta.tags))),
    )


def analyze_demo(category: Literal["2d", "3d"], path: Path) -> DemoEntry:
    """Import the demo and find what the launcher must mount."""
    entry = stub_demo_entry(category, path)
    try:
        mod = load_demo_module(category, path)
        factory, factory_err = find_launcher_widget_factory(mod)
        if factory_err:
            return replace(entry, load_error=factory_err)
        cls, err = find_standalone_view_class(mod)
        if factory is not None:
            # If the module offers a launcher wrapper, use it and keep optional direct
            # TT3DView class metadata when available.
            return replace(
                entry, view_cls=None if err else cls, widget_factory=factory
            )
        if err:
            return replace(entry, load_error=err)
        return replace(entry, view_cls=cls)
    except Exception as exc:  # noqa: BLE001 — surface loader failures in the UI
        return replace(entry, load_error=str(exc))


def list_demo_entries(repo_root: Path) -> list[DemoEntry]:
    """File list only — imports happen when a demo is selected or analyzed."""
    return [stub_demo_entry(cat, p) for cat, p in discover_demo_paths(repo_root)]


def build_demo_entries(repo_root: Path) -> list[DemoEntry]:
    """Import every demo (used by tests). Prefer ``list_demo_entries`` at startup."""
    return [analyze_demo(cat, p) for cat, p in discover_demo_paths(repo_root)]


# --------------------------------------------------------------------------
# Filtering
# --------------------------------------------------------------------------


def entry_matches(entry: DemoEntry, query: str, tags: Iterable[str]) -> bool:
    """
    True when *entry* carries every tag and contains every word of *query*.

    The words are looked for in the title, the summary, the path, the tags and the
    rest of the docstring.
    """
    if not set(tags) <= set(entry.tags):
        return False
    text = " ".join(
        (entry.title, entry.summary, entry.label, *entry.tags, entry.doc)
    ).lower()
    return all(word in text for word in query.lower().split())


def filter_entries(
    entries: Iterable[DemoEntry], query: str = "", tags: Iterable[str] = ()
) -> list[DemoEntry]:
    wanted = frozenset(tags)
    return [e for e in entries if entry_matches(e, query, wanted)]


def all_tags(entries: Iterable[DemoEntry]) -> list[str]:
    """Every tag carried by at least one demo, in display order."""
    return sort_tags(tag for e in entries for tag in e.tags)


def tag_counts(
    entries: list[DemoEntry], query: str, selected: Iterable[str]
) -> dict[str, int]:
    """For each tag, how many demos stay if it is selected too."""
    chosen = frozenset(selected)
    return {
        tag: len(filter_entries(entries, query, chosen | {tag}))
        for tag in all_tags(entries)
    }


# --------------------------------------------------------------------------
# Running a demo
# --------------------------------------------------------------------------


class DemoRunnerPane(Container):
    """Hosts the engine widget with an FPS overlay (median over last 50 samples)."""

    DEFAULT_CSS = """
    DemoRunnerPane {
        height: 1fr;
        width: 100%;
        layers: base overlay;
    }

    #demo-slot {
        layer: base;
        width: 100%;
        height: 100%;
    }

    #fps-row {
        layer: overlay;
        dock: top;
        height: auto;
        width: 100%;
    }
    #fps-row-spacer {
        width: 1fr;
    }
    #fps-overlay {
        width: auto;
        height: auto;
        background: $surface;
        color: $text;
        padding: 0 1;
    }
    """

    def __init__(self, entry: DemoEntry) -> None:
        super().__init__()
        self._entry = entry
        self._fps_samples: deque[float] = deque(maxlen=50)
        self._last_frame_idx: int = 0
        self._last_sample_t: float = perf_counter()
        self._primed: bool = False

    def compose(self) -> ComposeResult:
        with Horizontal(id="fps-row"):
            yield Static("", id="fps-row-spacer")
            yield Static("…", id="fps-overlay", markup=False)
        yield Container(id="demo-slot")

    async def on_mount(self) -> None:
        try:
            if self._entry.widget_factory is not None:
                root_widget = self._entry.widget_factory()
            else:
                assert self._entry.view_cls is not None
                root_widget = self._entry.view_cls()
            slot = self.query_one("#demo-slot")
            await slot.mount(root_widget)
            root_widget.focus()
            self._primed = True
            self.set_interval(1 / 120.0, self._tick_fps)
        except Exception as exc:  # noqa: BLE001 — surface init failures in the TUI
            self.app.notify(
                str(exc),
                title=f"Failed to start {self._entry.label}",
                severity="error",
                timeout=12,
            )

    def _tick_fps(self) -> None:
        if not self._primed:
            return
        try:
            demo = self.query_one(TT3DViewStandAlone)
        except Exception:
            return
        overlay = self.query_one("#fps-overlay", Static)
        idx = demo.frame_idx
        now = perf_counter()
        if idx > self._last_frame_idx:
            dt = now - self._last_sample_t
            if dt > 1e-9:
                delta = idx - self._last_frame_idx
                self._fps_samples.append(delta / dt)
            self._last_frame_idx = idx
            self._last_sample_t = now
        w, h = demo.size.width, demo.size.height
        render_ms = demo.frame_timings.render_duration * 1000.0
        if self._fps_samples:
            fps_median = statistics.median(self._fps_samples)
            overlay.update(f"{w}x{h}  FPS: {fps_median:.1f}  r: {render_ms:.2f} ms")
        else:
            overlay.update(f"{w}x{h}  FPS: …  r: {render_ms:.2f} ms")


class DemoRunScreen(Screen):
    """Fullscreen demo with Escape to return to the menu."""

    BINDINGS = [
        Binding("escape", "back", "Menu", priority=True),
    ]

    def __init__(self, entry: DemoEntry) -> None:
        super().__init__()
        self._entry = entry

    def compose(self) -> ComposeResult:
        yield Header()
        yield DemoRunnerPane(self._entry)

    def on_mount(self) -> None:
        self.app.title = "TT3DE Demo Launcher"
        self.app.sub_title = f"{self._entry.title} · {self._entry.label}"

    def action_back(self) -> None:
        self.app.pop_screen()
        self.app.sub_title = ""


# --------------------------------------------------------------------------
# The menu
# --------------------------------------------------------------------------


class TagBar(Widget, can_focus=True):
    """
    Tags as a row of chips that wraps on several lines.

    Click a chip, or move with ``left`` / ``right`` and press ``space``. The widget
    places the chips itself (``_rows``), so it knows which one is under the mouse.
    """

    DEFAULT_CSS = """
    TagBar {
        width: 1fr;
        height: auto;
    }
    """

    BINDINGS = [
        Binding("left", "move(-1)", "Previous tag", show=False),
        Binding("right", "move(1)", "Next tag", show=False),
        Binding("space,enter", "toggle", "Select tag"),
    ]

    class Changed(Message):
        """The set of selected tags changed."""

        def __init__(self, selected: frozenset[str]) -> None:
            super().__init__()
            self.selected = selected

    class Pointed(Message):
        """Another tag is under the keyboard cursor or the mouse (``None``: no tag)."""

        def __init__(self, tag: str | None) -> None:
            super().__init__()
            self.tag = tag

    def __init__(
        self, tags: Iterable[str], selected: Iterable[str] = (), *, id: str | None = None
    ) -> None:
        super().__init__(id=id)
        self._tags = list(tags)
        self._counts: dict[str, int] = dict.fromkeys(self._tags, 0)
        self.selected: frozenset[str] = frozenset(selected) & frozenset(self._tags)
        self._cursor = 0
        self._hover: str | None = None

    # -- state ------------------------------------------------------------

    @property
    def cursor_tag(self) -> str | None:
        return self._tags[self._cursor] if self._tags else None

    def set_counts(self, counts: dict[str, int]) -> None:
        self._counts = dict(counts)
        self.refresh(layout=True)

    def set_selected(self, selected: Iterable[str]) -> None:
        """Replace the selection (no ``Changed`` message)."""
        self.selected = frozenset(selected) & frozenset(self._tags)
        self.refresh()

    def toggle(self, tag: str) -> None:
        self.selected = self.selected ^ {tag}
        self.refresh()
        self.post_message(self.Changed(self.selected))

    # -- layout and drawing -----------------------------------------------

    def _chip_width(self, tag: str) -> int:
        return len(tag) + len(str(self._counts.get(tag, 0))) + 3

    def _rows(self, width: int) -> list[list[tuple[int, str]]]:
        """Chips packed in rows: ``(first column, tag)``. Groups are 3 cells apart."""
        rows: list[list[tuple[int, str]]] = [[]]
        x = 0
        previous: TagGroup | None = None
        for tag in self._tags:
            group = tag_group(tag)
            gap = 0 if not rows[-1] else (3 if group is not previous else 1)
            chip = self._chip_width(tag)
            if rows[-1] and x + gap + chip > width:
                rows.append([])
                x = gap = 0
            rows[-1].append((x + gap, tag))
            x += gap + chip
            previous = group
        return rows

    def get_content_height(self, container: Size, viewport: Size, width: int) -> int:
        return len(self._rows(width))

    def _chip(self, tag: str) -> tuple[str, str]:
        count = self._counts.get(tag, 0)
        group = tag_group(tag)
        chosen = tag in self.selected
        pointed = self.has_focus and tag == self.cursor_tag
        lead = "▸" if pointed else ("✓" if chosen else " ")
        if chosen:
            style = f"bold $background on {group.fill_color}"
        elif count == 0:
            style = "dim on $surface"
        else:
            style = f"{group.text_color} on $surface"
        if pointed:
            style += " underline"
        return f"{lead}{tag} {count} ", style

    def render(self) -> Content:
        lines: list[Content] = []
        for row in self._rows(self.size.width):
            parts: list[str | tuple[str, str]] = []
            x = 0
            for start, tag in row:
                gap = start - x
                if gap == 3:
                    parts.append((" │ ", "dim"))
                elif gap:
                    parts.append(" " * gap)
                text, style = self._chip(tag)
                parts.append((text, style))
                x = start + len(text)
            lines.append(Content.assemble(*parts))
        return Content("\n").join(lines)

    # -- keyboard and mouse -----------------------------------------------

    def action_move(self, step: int) -> None:
        if not self._tags:
            return
        self._cursor = (self._cursor + step) % len(self._tags)
        self.refresh()
        self.post_message(self.Pointed(self.cursor_tag))

    def action_toggle(self) -> None:
        if self.cursor_tag is not None:
            self.toggle(self.cursor_tag)

    def _tag_at(self, event: events.MouseEvent) -> str | None:
        offset = event.get_content_offset(self)
        if offset is None:
            return None
        rows = self._rows(self.size.width)
        if 0 <= offset.y < len(rows):
            for start, tag in rows[offset.y]:
                if start <= offset.x < start + self._chip_width(tag):
                    return tag
        return None

    def on_click(self, event: events.Click) -> None:
        tag = self._tag_at(event)
        if tag is not None:
            self._cursor = self._tags.index(tag)
            self.toggle(tag)

    def on_mouse_move(self, event: events.MouseMove) -> None:
        tag = self._tag_at(event)
        if tag != self._hover:
            self._hover = tag
            self.post_message(self.Pointed(tag or self._focused_tag()))

    def on_leave(self, _event: events.Leave) -> None:
        self._hover = None
        self.post_message(self.Pointed(self._focused_tag()))

    def _focused_tag(self) -> str | None:
        return self.cursor_tag if self.has_focus else None

    def on_focus(self, _event: events.Focus) -> None:
        self.refresh()
        self.post_message(self.Pointed(self.cursor_tag))

    def on_blur(self, _event: events.Blur) -> None:
        self.refresh()
        self.post_message(self.Pointed(None))


_INLINE_MARKS = re.compile(r"\*\*(.+?)\*\*|``(.+?)``", re.DOTALL)


def reflow(text: str) -> str:
    """
    Join the lines of each paragraph, so that the pane wraps them at its own width.

    A list item (``- `` or ``* ``) starts a new line; an indented block after a blank
    line (a command, a diagram) is kept as it is.
    """
    out: list[str] = []
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            out.append(" ".join(paragraph))
            paragraph.clear()

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            flush()
            out.append("")
        elif stripped.startswith(("- ", "* ")):
            flush()
            indent = line[: len(line) - len(line.lstrip())]
            paragraph.append(f"{indent}• {stripped[2:]}")
        elif line.startswith("    ") and not paragraph:
            out.append(line)
        else:
            paragraph.append(stripped)
    flush()
    return "\n".join(out)


def docstring_content(text: str) -> Content:
    """The few reStructuredText marks the demo docstrings use: bold and code."""
    text = reflow(text)
    parts: list[str | tuple[str, str]] = []
    position = 0
    for match in _INLINE_MARKS.finditer(text):
        parts.append(text[position : match.start()])
        if match.group(1) is not None:
            parts.append((match.group(1), "bold"))
        else:
            parts.append((match.group(2), "$text-accent"))
        position = match.end()
    parts.append(text[position:])
    return Content.assemble(*parts)


def tags_content(tags: Iterable[str], *, chips: bool = False) -> Content:
    """Tags in the color of their group, as words or as small chips."""
    if chips:
        return Content(" ").join(
            Content.styled(f" {t} ", f"{tag_group(t).text_color} on $surface")
            for t in tags
        )
    return Content(" ").join(
        Content.styled(t, tag_group(t).text_color) for t in tags
    )


class DemoMenuScreen(Screen):
    """Search box, tag chips, the list of demos and the details of the current one."""

    HORIZONTAL_BREAKPOINTS = [(0, "-narrow"), (100, "-wide")]

    BINDINGS = [
        # The list handles Enter itself; this one serves the other panes.
        Binding("enter", "run_highlighted", "Run", show=False),
        Binding("slash", "focus_search", "Search"),
        Binding("t", "focus_tags", "Tags"),
        Binding("escape", "reset", "Clear filters"),
        Binding("down", "focus_list", "List", show=False),
    ]

    DEFAULT_CSS = """
    DemoMenuScreen #menu {
        height: 1fr;
        padding: 1 2 0 2;
    }
    DemoMenuScreen #search-row {
        height: 1;
    }
    DemoMenuScreen #search-label {
        width: auto;
        color: $text-muted;
    }
    DemoMenuScreen #search {
        width: 1fr;
    }
    DemoMenuScreen #demo-tags {
        margin-top: 1;
    }
    DemoMenuScreen #hint {
        height: 1;
        margin-top: 1;
    }
    DemoMenuScreen #browser {
        height: 1fr;
    }
    DemoMenuScreen #demo-list {
        width: 1fr;
        height: 100%;
        padding: 0 1;
        border: round $panel;
        border-title-color: $foreground 70%;
        border-subtitle-color: $foreground 70%;
        background: transparent;
        scrollbar-size-vertical: 1;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    DemoMenuScreen #demo-list:focus {
        border: round $primary;
    }
    /* A quiet highlight, so the colors of the tags stay readable on it. */
    DemoMenuScreen #demo-list > .option-list--option-highlighted,
    DemoMenuScreen #demo-list:focus > .option-list--option-highlighted {
        color: $text;
        background: $primary-muted;
        text-style: none;
    }
    DemoMenuScreen #detail {
        width: 1fr;
        max-width: 96;
        height: 100%;
        padding: 0 0 0 2;
        border: round $panel;
        border-title-color: $foreground 70%;
        scrollbar-size-vertical: 1;
    }
    DemoMenuScreen #detail-body {
        padding-right: 2;
    }
    DemoMenuScreen #detail:focus {
        border: round $primary;
    }
    DemoMenuScreen.-narrow #detail {
        display: none;
    }
    """

    def __init__(self, entries: list[DemoEntry], tags: Iterable[str] = ()) -> None:
        super().__init__()
        ordered = sorted(entries, key=lambda e: (e.title.lower(), e.label))
        self._entries: dict[str, DemoEntry] = {e.label: e for e in ordered}
        self._query = ""
        self._selected: frozenset[str] = frozenset(tags) & frozenset(all_tags(ordered))
        self._pointed: str | None = None

    # -- widgets ----------------------------------------------------------

    def compose(self) -> ComposeResult:
        entries = list(self._entries.values())
        yield Header()
        with Vertical(id="menu"):
            with Horizontal(id="search-row"):
                yield Static("Search ", id="search-label", markup=False)
                yield Input(
                    placeholder="name, description or tag",
                    id="search",
                    compact=True,
                )
            yield TagBar(all_tags(entries), self._selected, id="demo-tags")
            yield Static("", id="hint")
            with Horizontal(id="browser"):
                yield OptionList(id="demo-list")
                with VerticalScroll(id="detail"):
                    yield Static("", id="detail-body")
        yield Footer()

    def on_mount(self) -> None:
        self.app.title = "TT3DE Demo Launcher"
        self.app.sub_title = ""
        self.query_one("#demo-list", OptionList).border_subtitle = "enter: run"
        self.query_one("#detail", VerticalScroll).border_title = "Details"
        self._refresh_list()
        self.query_one("#demo-list", OptionList).focus()

    # -- what is shown ----------------------------------------------------

    @property
    def visible_entries(self) -> list[DemoEntry]:
        return filter_entries(self._entries.values(), self._query, self._selected)

    @property
    def highlighted_entry(self) -> DemoEntry | None:
        option_list = self.query_one("#demo-list", OptionList)
        option = option_list.highlighted_option
        return self._entries.get(option.id or "") if option is not None else None

    @staticmethod
    def _row(entry: DemoEntry) -> Content:
        if entry.load_error:
            error = entry.load_error.strip().splitlines() or ["cannot load"]
            return Content.assemble(
                (entry.title, "dim"), "\n  ", (error[0], "$text-error")
            )
        return Content.assemble(
            (entry.title, "bold"),
            "  ",
            (entry.summary, "dim"),
            "\n  ",
            tags_content(entry.tags),
        )

    def _refresh_list(self) -> None:
        """Rebuild the rows after a change of filter, keeping the highlighted demo."""
        option_list = self.query_one("#demo-list", OptionList)
        current = self.highlighted_entry
        visible = self.visible_entries
        option_list.set_options(
            Option(self._row(e), id=e.label, disabled=e.load_error is not None)
            for e in visible
        )
        if visible:
            keep = current.label if current in visible else visible[0].label
            option_list.highlighted = option_list.get_option_index(keep)
        option_list.border_title = f"Demos · {len(visible)} of {len(self._entries)}"
        self.query_one("#demo-tags", TagBar).set_counts(
            tag_counts(list(self._entries.values()), self._query, self._selected)
        )
        self._refresh_hint()
        self._refresh_detail()

    def _refresh_hint(self) -> None:
        hint = self.query_one("#hint", Static)
        if self._pointed is not None:
            meaning = KNOWN_TAGS.get(self._pointed, "a tag used by one of the demos")
            hint.update(
                Content.assemble(
                    (self._pointed, f"bold {tag_group(self._pointed).text_color}"),
                    (f": {meaning}", "dim"),
                )
            )
            return
        parts: list[str | Content | tuple[str, str]] = []
        if self._selected:
            parts += [("Tags: ", "dim"), tags_content(sort_tags(self._selected))]
        if self._query.strip():
            parts += [("   " if parts else ""), ("Search: ", "dim"), self._query.strip()]
        if not parts:
            parts = [("Select tags or type to narrow the list.", "dim")]
        hint.update(Content.assemble(*parts))

    def _refresh_detail(self) -> None:
        body = self.query_one("#detail-body", Static)
        entry = self.highlighted_entry
        if entry is None:
            body.update(
                Content.assemble(
                    ("No demo matches.", "bold"),
                    ("\n\nEscape clears the search and the tags.", "dim"),
                )
            )
            return
        parts: list[str | Content | tuple[str, str]] = [
            (entry.title, "bold $text-primary"),
            "\n",
            entry.summary,
            "\n\n",
            tags_content(entry.tags, chips=True),
            "\n\n",
            ("File  ", "dim"),
            f"demos/{entry.label}\n",
            ("Run   ", "dim"),
            f"uv run python demos/{entry.label}\n",
        ]
        if entry.load_error:
            parts += ["\n", (entry.load_error.strip(), "$text-error"), "\n"]
        if entry.doc:
            parts += ["\n", docstring_content(entry.doc)]
        body.update(Content.assemble(*parts))
        self.query_one("#detail", VerticalScroll).scroll_home(animate=False)

    # -- events -----------------------------------------------------------

    def on_input_changed(self, event: Input.Changed) -> None:
        self._query = event.value
        self._refresh_list()

    def on_input_submitted(self, _event: Input.Submitted) -> None:
        self.action_run_highlighted()

    def on_tag_bar_changed(self, event: TagBar.Changed) -> None:
        self._selected = event.selected
        self._refresh_list()

    def on_tag_bar_pointed(self, event: TagBar.Pointed) -> None:
        self._pointed = event.tag
        self._refresh_hint()

    def on_option_list_option_highlighted(
        self, _event: OptionList.OptionHighlighted
    ) -> None:
        self._refresh_detail()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option.id is not None:
            self._run(event.option.id)

    # -- actions ----------------------------------------------------------

    def action_focus_search(self) -> None:
        self.query_one("#search", Input).focus()

    def action_focus_tags(self) -> None:
        self.query_one("#demo-tags", TagBar).focus()

    def action_focus_list(self) -> None:
        self.query_one("#demo-list", OptionList).focus()

    def action_reset(self) -> None:
        """Drop the search and the tags, and go back to the list."""
        self._selected = frozenset()
        self.query_one("#demo-tags", TagBar).set_selected(())
        search = self.query_one("#search", Input)
        if search.value:
            search.value = ""  # Input.Changed refreshes the list
        else:
            self._refresh_list()
        self.action_focus_list()

    def action_run_highlighted(self) -> None:
        entry = self.highlighted_entry
        if entry is not None:
            self._run(entry.label)

    def _run(self, label: str) -> None:
        entry = self._entries[label]
        if not entry.is_loaded and entry.load_error is None:
            entry = analyze_demo(entry.category, entry.path)
            self._entries[label] = entry
            if entry.load_error is not None or not entry.is_loaded:
                # Keep the error visible: the row stays, greyed out.
                option_list = self.query_one("#demo-list", OptionList)
                option_list.replace_option_prompt(label, self._row(entry))
                option_list.disable_option(label)
                self._refresh_detail()
        if not entry.is_loaded:
            self.app.notify(
                entry.load_error or "Demo unavailable",
                title="Cannot load demo",
                severity="error",
                timeout=8,
            )
            return
        self.app.push_screen(DemoRunScreen(entry))


class DemoLauncherApp(App):
    """Textual app: demo menu + stacked run screens."""

    TITLE = "TT3DE Demo Launcher"
    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit", show=True),
    ]

    def __init__(
        self, entries: list[DemoEntry] | None = None, tags: Iterable[str] = ()
    ) -> None:
        super().__init__()
        self._entries = list_demo_entries(REPO_ROOT) if entries is None else entries
        self._tags = tuple(tags)

    def on_mount(self) -> None:
        os.chdir(REPO_ROOT)
        self.push_screen(DemoMenuScreen(self._entries, self._tags))


def print_demo_list(entries: list[DemoEntry]) -> None:
    """One line per demo: path, title, tags."""
    path_width = max((len(e.label) for e in entries), default=0)
    title_width = max((len(e.title) for e in entries), default=0)
    for e in entries:
        print(f"{e.label:<{path_width}}  {e.title:<{title_width}}  {', '.join(e.tags)}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Browse and run the tt3de demos. Each demo carries its own tags."
    )
    parser.add_argument(
        "--tag",
        action="append",
        default=[],
        metavar="TAG",
        help="start with this tag selected (repeat for several)",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="print the demos and their tags, filtered by --tag, and exit",
    )
    ns = parser.parse_args(argv)

    # List files only. Importing every demo at startup used to hang the menu
    # when a script had import-time side effects (network, asset downloads).
    entries = list_demo_entries(REPO_ROOT)
    tags = [t.strip().lower() for t in ns.tag]
    unknown = sorted(set(tags) - set(all_tags(entries)))
    if unknown:
        parser.error(
            f"no demo has the tag {', '.join(unknown)}; "
            f"tags in use: {', '.join(all_tags(entries))}"
        )
    if ns.list:
        print_demo_list(filter_entries(entries, tags=tags))
        return
    app = DemoLauncherApp(entries, tags)
    app._disable_tooltips = True
    app.run()


if __name__ == "__main__":
    main()
