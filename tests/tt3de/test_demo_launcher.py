# -*- coding: utf-8 -*-
"""Lightweight checks for ``demos/all.py`` discovery (no terminal UI)."""

from __future__ import annotations

import runpy
from pathlib import Path


def _launcher_namespace():
    repo = Path(__file__).resolve().parents[2]
    path = repo / "demos" / "all.py"
    return runpy.run_path(str(path), run_name="_tt3de_demo_launcher_test")


def test_discover_demo_paths_includes_known_scripts():
    ns = _launcher_namespace()
    discover = ns["discover_demo_paths"]
    repo = Path(__file__).resolve().parents[2]
    pairs = discover(repo)
    stems = {p.name for _, p in pairs}
    assert "standalone.py" in stems
    assert "ttsl_texture_cube.py" in stems
    assert "ttsl_lighting.py" in stems
    assert "dust.py" in stems
    assert all(cat in ("2d", "3d") for cat, _ in pairs)


def test_list_demo_entries_does_not_import_scripts():
    """The menu must list files without executing demo modules (network, etc.)."""
    ns = _launcher_namespace()
    list_entries = ns["list_demo_entries"]
    repo = Path(__file__).resolve().parents[2]
    entries = list_entries(repo)
    assert len(entries) >= 8
    assert any(e.label == "3d/ttsl_lighting.py" for e in entries)
    assert all(e.view_cls is None for e in entries)
    assert all(e.widget_factory is None for e in entries)
    assert all(e.load_error is None for e in entries)


def test_dust_demo_import_has_no_network_side_effects(monkeypatch):
    """``demos/3d/dust.py`` used to download assets at import; that hung all.py."""
    ns = _launcher_namespace()
    load_demo_module = ns["load_demo_module"]
    repo = Path(__file__).resolve().parents[2]
    dust_path = repo / "demos" / "3d" / "dust.py"

    def _blocked_get(*_args, **_kwargs):
        raise AssertionError("dust.py import must not download assets")

    monkeypatch.setattr("requests.get", _blocked_get, raising=False)
    # If requests is imported only inside download_extract, patch the name
    # after a cheap import so a later call would still be caught.
    try:
        import requests

        monkeypatch.setattr(requests, "get", _blocked_get)
    except ImportError:
        pass

    mod = load_demo_module("3d", dust_path)
    assert hasattr(mod, "GLMTester")
    assert not (repo / "demos" / "3d" / "Dust").exists()


def test_build_demo_entries_all_resolve():
    ns = _launcher_namespace()
    build = ns["build_demo_entries"]
    repo = Path(__file__).resolve().parents[2]
    entries = build(repo)
    assert len(entries) >= 8
    ok = [e for e in entries if e.view_cls is not None or e.widget_factory is not None]
    assert len(ok) == len(entries), [
        (e.label, e.load_error)
        for e in entries
        if e.view_cls is None and e.widget_factory is None
    ]
    labels = {e.label for e in entries}
    assert "3d/ttsl_lighting.py" in labels
    lighting = next(e for e in entries if e.label == "3d/ttsl_lighting.py")
    assert lighting.view_cls is not None
    assert lighting.load_error is None


# --------------------------------------------------------------------------
# Tags, and the menu that filters with them
# --------------------------------------------------------------------------


def _launcher_module():
    """``demos/all.py`` as a registered module, as the Textual app needs it."""
    import importlib.util
    import sys

    name = "tt3de_demo_launcher_under_test"
    if name in sys.modules:
        return sys.modules[name]
    repo = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location(name, repo / "demos" / "all.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_every_demo_describes_itself():
    """A new demo needs a docstring and ``DEMO_TAGS`` taken from ``TAG_GROUPS``."""
    launcher = _launcher_module()
    problems = []
    for entry in launcher.list_demo_entries(launcher.REPO_ROOT):
        declared = entry.tags[1:]
        kinds = [t for t in declared if t in launcher.KIND_TAGS]
        if entry.tags[0] != entry.category:
            problems.append(f"{entry.label}: the folder tag must come first")
        if not entry.summary:
            problems.append(f"{entry.label}: no docstring to take a summary from")
        if len(kinds) != 1:
            problems.append(
                f"{entry.label}: DEMO_TAGS needs exactly one of {launcher.KIND_TAGS}"
            )
        unknown = sorted(set(declared) - set(launcher.KNOWN_TAGS))
        if unknown:
            problems.append(f"{entry.label}: tags not in TAG_GROUPS: {unknown}")
    assert not problems, "\n".join(problems)


def test_metadata_is_read_without_running_the_file(tmp_path):
    launcher = _launcher_module()
    demo = tmp_path / "ttsl_sea_storm.py"
    demo.write_text(
        '"""Sea storm: waves made of ``~`` and\n**lightning**.\n\n- **space**: thunder.\n"""\n'
        'DEMO_TAGS = ("Scene", "ttsl", "scene")\n'
        'raise RuntimeError("the menu must not import a demo to list it")\n',
        encoding="utf-8",
    )
    meta = launcher.read_demo_metadata(demo)
    assert meta.title == "Sea storm"
    assert meta.summary == "Waves made of ~ and lightning."
    assert meta.doc == "- **space**: thunder."
    assert meta.tags == ("scene", "ttsl")

    # No "Title: summary" line: the file name gives the title.
    demo.write_text('"""A storm at sea."""\n', encoding="utf-8")
    meta = launcher.read_demo_metadata(demo)
    assert (meta.title, meta.summary, meta.tags) == (
        "TTSL sea storm",
        "A storm at sea.",
        (),
    )

    # A file that does not parse is still listed.
    demo.write_text("def broken(:\n", encoding="utf-8")
    assert launcher.read_demo_metadata(demo).title == "TTSL sea storm"


def test_filter_by_tags_and_words():
    launcher = _launcher_module()
    entries = launcher.list_demo_entries(launcher.REPO_ROOT)
    labels = lambda found: {e.label for e in found}  # noqa: E731

    games = launcher.filter_entries(entries, tags=["game"])
    assert "3d/cube_snake.py" in labels(games)
    assert all("game" in e.tags for e in games)

    # Every selected tag must be there.
    games_2d = launcher.filter_entries(entries, tags=["game", "2d"])
    assert labels(games_2d) == {"2d/dungeon_torch.py"}
    assert launcher.filter_entries(entries, tags=["2d", "3d"]) == []

    # Words are looked for in the title, the summary, the path, the tags, the docstring.
    assert labels(launcher.filter_entries(entries, "SNAKE cube")) == {"3d/cube_snake.py"}
    assert "2d/aquarium.py" in labels(launcher.filter_entries(entries, "shark"))
    assert launcher.filter_entries(entries, "snake", ["2d"]) == []

    # The number on a tag is what selecting it would leave.
    counts = launcher.tag_counts(entries, "", ["game"])
    assert counts["game"] == len(games)
    assert counts["2d"] == 1
    assert counts["basics"] == 0


def test_menu_filters_and_runs_a_demo():
    import asyncio

    from textual.widgets import Input, OptionList

    launcher = _launcher_module()
    entries = launcher.list_demo_entries(launcher.REPO_ROOT)
    games = launcher.filter_entries(entries, tags=["game"])

    async def run():
        app = launcher.DemoLauncherApp(entries)
        async with app.run_test(size=(130, 40)) as pilot:
            await pilot.pause()
            menu = app.screen
            demo_list = menu.query_one("#demo-list", OptionList)
            tag_bar = menu.query_one(launcher.TagBar)
            assert demo_list.option_count == len(entries)

            # Keyboard: go to the tags, move to "game", select it.
            steps = launcher.all_tags(entries).index("game")
            await pilot.press("t", *["right"] * steps, "space")
            await pilot.pause()
            assert tag_bar.selected == {"game"}
            assert demo_list.option_count == len(games)

            # Mouse: a click on the first chip adds "2d".
            await pilot.click(launcher.TagBar, offset=(2, 0))
            await pilot.pause()
            assert tag_bar.selected == {"game", "2d"}
            assert [o.id for o in demo_list.options] == ["2d/dungeon_torch.py"]

            # Escape drops the filters.
            await pilot.press("escape")
            await pilot.pause()
            assert tag_bar.selected == frozenset()
            assert demo_list.option_count == len(entries)

            # Search, then Enter runs the demo that is highlighted.
            await pilot.press("slash", *"standalone")
            await pilot.pause()
            assert menu.query_one("#search", Input).value == "standalone"
            assert [o.id for o in demo_list.options] == ["2d/standalone.py"]
            await pilot.press("enter")
            await pilot.pause()
            assert isinstance(app.screen, launcher.DemoRunScreen)
            assert app.screen.query(launcher.TT3DViewStandAlone)

            # Escape comes back to the menu, with the search still there.
            await pilot.press("escape")
            await pilot.pause()
            assert app.screen is menu
            assert demo_list.option_count == 1

    asyncio.run(run())


def test_menu_keeps_a_demo_that_fails_to_load(tmp_path):
    import asyncio

    from textual.widgets import OptionList

    launcher = _launcher_module()
    broken = tmp_path / "broken.py"
    broken.write_text(
        '"""Broken: it cannot be imported."""\n'
        'DEMO_TAGS = ("basics",)\n'
        'raise RuntimeError("no engine today")\n',
        encoding="utf-8",
    )
    entry = launcher.stub_demo_entry("2d", broken)
    assert entry.tags == ("2d", "basics") and entry.load_error is None

    async def run():
        app = launcher.DemoLauncherApp([entry])
        async with app.run_test(size=(130, 40)) as pilot:
            await pilot.pause()
            menu = app.screen
            await pilot.press("enter")
            await pilot.pause()
            assert app.screen is menu
            option = menu.query_one("#demo-list", OptionList).get_option_at_index(0)
            assert option.disabled
            assert "no engine today" in str(option.prompt)

    asyncio.run(run())


def test_gallery_page_explains_every_tag():
    launcher = _launcher_module()
    page = (launcher.REPO_ROOT / "source" / "demo_gallery.md").read_text("utf-8")
    missing = [tag for tag in launcher.KNOWN_TAGS if f"`{tag}`" not in page]
    assert not missing, f"add these tags to source/demo_gallery.md: {missing}"
