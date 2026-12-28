# Cheat sheet: ZelForge.Core

## Purpose

`ZelForge.Core` is the application brain. It describes what ZelForge means and what actions are allowed, without knowing how a user typed, clicked, stored, or displayed anything.

## Put these here

- Domain classes and value objects: `TaskItem`, `Duration`, `RecurrenceRule`.
- Enums representing business state: `TaskStatus`.
- Business validation and state transitions: completing a task, calculating the next occurrence.
- Use cases that coordinate the domain: `CreateTask`, `CompleteTask` (when needed).
- Interfaces that Core needs from storage or other outside systems: `ITaskRepository` (when needed).

## Do not put these here

- Avalonia views, buttons, XAML, or view models.
- CLI argument parsing or console output.
- SQLite connections, SQL statements, or ORM configuration.
- HTTP clients or API-specific response models.
- Configuration file parsing and file paths specific to one machine.

Those are adapters around Core, not Core itself.

## Placement question

Ask: **Would this rule still make sense if ZelForge had no UI and stored nothing yet?**

- Yes: it probably belongs in Core.
- No: it probably belongs in an interface project or Infrastructure.

## Naming rule

Use a folder for a business concept, not one folder for every individual class. Prefer `Domain/Tasks/TaskItem.cs`, not `Domain/TaskItem/TaskItem.cs`.

For the detailed domain rule, read [Domain/CheatSheet-Domain.md](Domain/CheatSheet-Domain.md).
