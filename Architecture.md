# ZelForge architecture

This document describes the target shape of the C# rewrite and distinguishes it from what exists today.

## Goal

ZelForge should have one place for business rules. A terminal command and a desktop button must create, validate, complete, and schedule tasks in the same way.

```text
CLI (later)          Desktop UI (later)
     \                    /
      \                  /
             Core
              |
       Infrastructure (later)
              |
     SQLite / filesystem / external services
```

## Dependency direction

Dependencies point inward toward the business rules:

```text
CLI ------------> Core <------------ Desktop
                     ^
                     |
              Infrastructure
```

- `Core` must not reference the CLI, desktop UI, SQLite, Avalonia, or a web framework.
- `Infrastructure` may reference Core because it implements interfaces Core defines.
- Executable applications may reference Core and Infrastructure to wire them together at startup.
- Tests reference the project whose behavior they test.

## Projects

### Present now

| Project | Responsibility |
| --- | --- |
| `ZelForge.Core` | Domain concepts and rules. |
| `ZelForge.Core.Tests` | Automated tests for Core behavior. |

### Planned later

| Project | Responsibility |
| --- | --- |
| `ZelForge.Infrastructure` | SQLite, files, import/export, and other outside-world implementations. |
| `ZelForge.Cli` | Parses commands and prints results. |
| `ZelForge.Desktop` | Avalonia views and view models. |

Do not create a planned project merely to make the diagram complete. Create it when its first feature requires it.

## Core layout

```text
ZelForge.Core/
  Domain/          business concepts and their invariants
  Application/     use cases that coordinate domain concepts (later)
  Ports/           interfaces Core needs from the outside world (later)
```

`Domain` is organised by business concept, not by C# class type. For example, task-related types belong together under `Domain/Tasks/`.

```text
Domain/
  Tasks/
    TaskItem.cs
    TaskStatus.cs
    RecurrenceRule.cs
  Time/
    Duration.cs
```

The exact files grow only as the feature grows. See the [Domain cheat sheet](src/ZelForge.Core/Domain/CheatSheet-Domain.md) for placement decisions.

## A future task flow

When tasks exist, a CLI command and desktop action should follow the same path:

```text
input -> CreateTask use case -> TaskItem rules -> task repository -> SQLite
```

The interface should translate input and output. It should not contain the rule that decides whether a task title is valid.

## Current example

`Duration` currently lives in `Domain/Time/` because it represents a business value: an amount of time. It is not a UI widget, database record, or command-line argument parser.
