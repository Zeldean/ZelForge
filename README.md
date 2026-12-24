<p align="center">
  <img src="assets/branding/zelforge-logo-title.png" alt="ZelForge" width="720">
</p>

<p align="center">
  CLI-first personal productivity tools rebuilt into one Python package.
</p>

# ZelForge

ZelForge is a rebuild of an earlier set of Zel command-line tools into one
small, deliberate Python package for tracking time, tasks, notes, media,
scripts, repos, habits, and planning blocks.

CLI-first by design: a future TUI or web interface calls the same service
layer as the CLI instead of becoming a separate app with separate logic.

## Status

| Module | Command | Status |
| --- | --- | --- |
| Core | `zel` | Init, paths, config, module listing, shared domains |
| Timer | `zeltimer` | Timers, live log, save, status, switches, macros, backdating, Textual TUI |
| Task | `zeltask` | Tasks, subtasks, priorities, shared domains, Textual TUI |
| Journal | `zeljournal` | Quick markdown note capture (CLI + Textual TUI), tag/domain tagging |
| Media | `zelmedia` | Movies + series: layered offline + TMDB-verified rename, JSON metadata store |
| Sandbox | `zelsandbox` | Standalone Textual TUI playground for trying frontend ideas |

Running `zel`, `zeltimer`, `zeltask`, or `zeljournal` with no subcommand opens
that module's TUI. `zelscript`, `zelrepo`, `zelhabit`, and `zelblock` are
placeholders for modules still being rebuilt.

## Quick Start

```bash
python -m pip install -e .
zel init
zel modules
zeltimer status
zeltask list
```

## Commands

```bash
zel init
zel version
zel modules
zel paths list
zel config show
zel domains list

zeltimer add "Career Work" --code 10
zeltimer start 10 --title "Daily Stand-Up"
zeltimer stop 10
zeltimer status
zeltimer save
zeltimer          # opens the Textual TUI

zeltask add "Review timer flow" --priority 3 --domain career
zeltask list
zeltask show <task-id>
zeltask done <task-id>
zeltask           # opens the Textual TUI

zeljournal init
zeljournal note "Worked on timer architecture" --tag journal --domain cwo
zeljournal list
zeljournal      # opens the Textual TUI

zelmedia init ~/Media --api-key <TMDB_V3_KEY>
zelmedia status
zelmedia movies rename --dry-run
zelmedia shows rename [--dry-run] [--offline]
zelmedia anime rename [--dry-run] [--offline]
zelmedia intake plan --dry-run --out plan.json
zelmedia intake plan skip plan.json 0
zelmedia intake apply plan.json
```

## Storage

Default runtime paths:

```text
state   ~/.local/state/zelforge
config  ~/.config/zelforge
cache   ~/.cache/zelforge
```

Override with `ZEL_STATE_DIR`, `ZEL_CONFIG_DIR`, `ZEL_CACHE_DIR`.

## Architecture

CLI-first with a thin interface layer over per-module `service.py` /
`storage.py`, plus shared infrastructure in `core/`. See `Architecture.md`
for the package shape.

## License / Status

Personal project, early rebuild — expect breaking changes.
