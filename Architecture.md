# ZelForge Architecture

ZelForge is one Python package instead of many separate tools, kept CLI-first
today with room for a future TUI or web dashboard without rewriting behavior.

## Main Idea

```text
CLI command -> app service -> app storage -> data
TUI screen   -> app service -> app storage -> data
Web route   -> app service -> app storage -> data
```

Interfaces stay thin (parse input, print/display results). Business rules
live in each module's `service.py`.

## Package Shape

```text
src/zelforge/
  cli.py
  core/            # shared infra only: paths, storage, config, domains, shared tui widgets
  module/
    timer/ task/ journal/ media/ script/ repo/ habit/ block/ sandbox/
      cli.py service.py storage.py models.py
```

`core/` must stay app-neutral — no module-specific logic. Each module owns its
own `cli.py` / `service.py` / `storage.py` / `models.py`.

## Storage

JSON files under `~/.local/state/zelforge/`, one file per data lifecycle
(e.g. `timer/timers.json` vs `timer/sessions.json`). Standard shape: an `id`,
`schema_version`, `created_at`/`updated_at` (UTC), plus a top-level array
matching the filename.

## Root Commands

`zel` handles ZelForge-wide setup/config (`zel init`, `zel paths`, `zel config`,
`zel modules`, `zel domains`). Each module has its own root command
(`zeltimer`, `zeltask`, etc.) for fast daily use.

Full design rationale, the original timer-slice build plan, and historical
notes are kept in the project's Second-Brain vault, not here.
