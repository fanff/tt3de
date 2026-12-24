# Agent Guidelines for tt3de

## Build

This is a mixed Rust/Python project using [maturin](https://www.maturin.rs/).

- **Compile Python extension locally**: `uv run maturin develop --uv` (dev profile) or `uv run maturin develop --uv --profile release`
- **Rust check (all workspace targets)**: `cargo check --workspace --all-targets` — use this to surface all warnings, including from tests, examples, and benchmarks.
- **Pure Rust core tests**: `cargo test -p tt3de-core` (or use `scripts/cargo_test.sh` / `.ps1`; these do not need Python or PyO3 setup)
- **Python tests**: `uv run pytest` — see [Testing](#testing) for `PYTHONPATH` when running pytest directly.
- **Regenerate TTSL opcodes**: `bash scripts/gen_opcodes.sh` or `powershell -ExecutionPolicy Bypass -File scripts/gen_opcodes.ps1` — this regenerates `python/tt3de/ttsl/ttisa/ttisa_opcodes.py` and `source/opcode_reference.md`. Run it after any change to `python/tt3de/ttsl/ttisa/low_level_def.py`. Equivalent: **`make gen-opcodes`** (invokes the shell script; requires `bash` on `PATH`). Development-only helpers under `scripts/` are not shipped in the published wheel.

## Platform Notes

- On Windows/PowerShell, redirect cargo stderr with: `cmd /c "cargo check --workspace --all-targets 2> output.txt"` (PowerShell `2>&1` piping mangles cargo output).
- Detect or confirm the operating system before suggesting or running commands. Use PowerShell syntax on Windows and bash/zsh on macOS or Linux; do not assume one shell works everywhere.

## Testing

When running pytest directly (not via a wrapper that already sets paths), set `PYTHONPATH` to the repository root so imports like `tests.*` resolve correctly.

- **Windows (PowerShell)**:

```powershell
$env:PYTHONPATH='.'; uv run pytest <test-path-or-args>
```

- **macOS/Linux (bash/zsh)**:

```bash
PYTHONPATH=. uv run pytest <test-path-or-args>
```

## Demos

- Demos live under `demos/2d/` and `demos/3d/`; `demos/all.py` lists and hosts them. A demo file exposes exactly one `TT3DViewStandAlone` subclass, or a `build_demo_widget()` factory.
- **A demo describes itself** for the launcher: a docstring whose first line is `Title: summary`, and a module-level `DEMO_TAGS = ("scene", "ttsl", ...)` with exactly one of `basics` / `scene` / `game` plus the technique tags that apply. The tags and their meaning: [`source/demo_gallery.md`](source/demo_gallery.md#tags). `uv run python demos/all.py --list` prints every demo with its tags.
- **Check performance when you add or change a demo**: run the headless benchmark and compare the result before and after your change.

```bash
uv run python scripts/dev_demo_bench.py demos/3d/<demo>.py
```

It reports per-frame timing statistics and a per-phase breakdown (scene code, render stages, conversion to Textual). Options and how to read the report: [`source/demo_benchmark.md`](source/demo_benchmark.md).
- **List the demo** in [`source/demo_gallery.md`](source/demo_gallery.md), and read that page before writing a new one.
- **Look at the result without a terminal**: `scripts/dev_tt3de_screenshot.py --app demos/3d/<demo>.py:<AppClass> --time <seconds> -o artifacts/<name>.svg` captures one frame at a chosen moment. Guide: [`source/demo_preview.md`](source/demo_preview.md).
- **Record a clip to show a demo**: `uv run python scripts/dev_demo_video.py demos/3d/<demo>.py` writes `artifacts/3d_<demo>.mp4` (H.264) and `artifacts/3d_<demo>.gif`: the view alone, no window frame, 20 FPS, simulated clock. It needs `ffmpeg` on `PATH`. Guide: [`source/demo_video.md`](source/demo_video.md).

## Scratch files: `artifacts/`

- Put every temporary file of a work session in **`artifacts/`** at the repository root: screenshots (SVG, PNG), benchmark JSON, debug variants of a demo, throwaway scripts.
- The folder is listed in `.gitignore`, so nothing in it is ever committed, and it can be deleted at any time. `scripts/dev_tt3de_screenshot.py` and `scripts/dev_demo_bench.py --json` create it when it is missing.
- Use it to iterate: capture, look, change, capture again. Do not write such files next to the sources, in `source/`, or in `/tmp`.
- A file that must be kept (for example a screenshot shown in the docs) does not belong there: see [Documentation](#documentation).

## Documentation

- The `source/` folder is a [Sphinx](https://www.sphinx-doc.org/) documentation project. Generated docs (e.g. `source/opcode_reference.md`) are written there so Sphinx can include them in the built site.

- **reStructuredText pages (`.rst`)**: use **only one top-level heading per page** — the title underlined with `=` (same convention as `high_level_api.rst`). Additional sections must use deeper adornments (`-`, then `^`, and so on). Multiple `===`-style headings split the document into parallel top-level sections and break the table of contents / navigation.

- **Screenshots tracked in Sphinx static assets**: the dual-panel composite used in the docs lives under `source/_static/screenshots/`. After changing [`scripts/screenshot_apps/dual_panel.py`](scripts/screenshot_apps/dual_panel.py) or dependencies it renders, regenerate from the repository root:

 **`make regen-doc-screenshot`**, **`bash scripts/regen_doc_screenshot.sh`**, or **`powershell -ExecutionPolicy Bypass -File scripts/regen_doc_screenshot.ps1`**.

 These invoke [`scripts/dev_tt3de_screenshot.py`](scripts/dev_tt3de_screenshot.py) with `--width 200`, `--height 56`, and write `dual_panel.svg` under `source/_static/screenshots/`. Sphinx and the README embed that SVG.

 Optional: `uv run --no-sync python scripts/dev_regen_doc_screenshot.py` runs the same capture with `COLORTERM` set for truecolor-friendly exports.

 The documentation workflow (`docbuild.yml`, currently [off](#repository-and-ci)) regenerates these after `maturin develop --uv`, before **`sphinx-build`**. Commit updated screenshots when you touch the dual-panel app so local **`sphinx-build`** stays accurate offline too.

## Dependencies

- **Runtime (`[project] dependencies`)**: keep absolutely minimal — every addition here is pulled in by every user. Only add a package when there is no reasonable way to avoid it.
- **Dev (`[dependency-groups] dev`)**: adding tooling, linters, doc-build helpers, and test utilities here is fine. Use `uv add --dev <pkg>` (never manual edits to the list).
- When proposing a new runtime dependency, justify the need and check whether an existing dependency already covers the use case.

## Conventions

- **Python GLM imports**: use `from pyglm import glm` (not `import glm` or `import pyglm as glm`). For TTSL shader source strings, the compiler injects the same prelude.
- **Evolution documents** (`.evolution/`): one markdown per proposal. Use subfolders for lifecycle — `draft/` (active), `done/` (landed or closed narrative kept for history), `to_implement/` (queued follow-ups) — and **move files** between them instead of embedding a `status` field in the document. Authoring flow: `.cursor/skills/tt3de-evol/SKILL.md`.
- Keep changes scoped; avoid unrelated refactors in the same edit.
- Keep engine logic in `crates/tt3de-core/`; keep PyO3 bindings thin under `crates/tt3de-py/`.
- Run `cargo check --workspace --all-targets` after Rust edits to verify zero warnings.
- Run `cargo test -p tt3de-core` for Python-independent engine behavior.
- Run `uv run pytest` after changes that touch Python bindings.

## Repository and CI

- The repository lives on **Gitea**: <https://gitea.home.glhfgg.info/botbot/tt3de> (`origin`, `git@gitea.home.glhfgg.info:botbot/tt3de.git`). It is not on GitHub, so `gh` does not work here: use the `tea` CLI.

```bash
tea pr create --repo botbot/tt3de --base master --head <branch> --title "feat: <what changed>" --description "<why>"
tea pr merge --repo botbot/tt3de --style merge <number>
```

- **CI is off**: Gitea has no runner yet. The workflows are kept in `.github/workflows/` (Gitea reads that folder) with their automatic triggers commented out; uncomment them once a runner exists. This includes the release workflows, so pushing a `v*` tag publishes nothing.
- Until then, nothing checks a branch for you: run `cargo check --workspace --all-targets`, `cargo test -p tt3de-core` and `uv run pytest` locally before merging.

## Git workflow

Before starting new feature or chore work, update your local base from `master` (for example: pull latest `master` first, then branch).

- **Commits belong on the session branch only**: make every commit on the branch checked out for the current work (`feat/…`, `chore/…`, `evol/…`, or another task branch). **Do not commit on `master`** — keep `master` for fast-forwarding from upstream only.
- **Push when branching is routine**: if the git steps are straightforward (branch from an updated base, normal commits, no conflicts or unusual risk), **`git push` may be fully automatic** without pausing for confirmation.

- Branch naming should usually follow:
  - `feat/<short-description>`
  - `chore/<short-description>`
  - `evol/<evol-description>`
- Commit messages must follow release-standard Conventional Commits, such as:
  - `feat: <what changed>`
  - `chore: <what changed>`
  - `fix: <what changed>`
  - `docs: <what changed>`
- Keep commit message prefixes consistent so release automation and changelog tooling remain reliable.

### Example command sequence (Windows PowerShell)

```powershell
git checkout master
git pull
git checkout -b feat/<short-description>
git add .
git commit -m "feat: <what changed>"
```
