# Task Module

Manages active tasks, completed work, and subtasks. Priorities are 0 (none) to
4 (urgent); tasks can carry a shared domain code (`zel domains list`).

## Commands

```bash
zeltask add "Write timer service" [--priority N] [--tag X] [--domain CODE]
zeltask list [--all]
zeltask show <task-id>
zeltask edit <task-id> --title "..."
zeltask done|cancel|reopen <task-id>

zeltask sub add|list|edit|done|cancel|reopen|remove <task-id> [<subtask-id>] ...
```

## TUI

`zeltask` with no subcommand opens a Textual TUI: task list + detail panel,
subtask management, priority/domain pickers.

```text
tab switch panels | a add task | s add subtask | e edit | d done
c cancel | o reopen | x remove subtask | r refresh | : palette | q quit
```
