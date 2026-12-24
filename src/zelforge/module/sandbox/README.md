# Sandbox Module

Standalone Textual TUI playground (`zelsandbox hub`) for trying frontend
ideas — layout, widgets, theming — with no real service/storage layer; state
lives only in memory for the run.

```bash
zelsandbox hub
```

The Hub mocks tasks, trackers, an XP/leveling system, notes, a timer, a day
schedule, a fake repo dashboard, achievements, and an activity feed across
eleven tabs sharing one in-memory store — a sandbox stand-in for what the real
modules will eventually drive.

```text
click a tab / ctrl+left/right  switch pages
:                               command palette
q                               quit
```

Promote an idea into its own real module (with `service.py`/`storage.py`)
once it proves out — don't grow this one into production logic.
