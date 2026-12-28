# Cheat sheet: Domain

## What “Domain” means

The domain is ZelForge's business vocabulary and rules. It answers questions such as:

- What is a task?
- When is a task title valid?
- What does it mean to complete a task?
- How is the next occurrence of a recurring task calculated?
- What is a valid duration?

A domain type should make sense even if there is no terminal, desktop application, database, or network connection.

## Folder rule

Create a folder for a **cohesive business concept** when it has more than one related type or is expected to grow.

Use plural concept names:

```text
Domain/
  Tasks/
  Time/
```

Do **not** create `Domain/TaskItem/` just because the first class is named `TaskItem`. A class is a file; a folder represents the wider task concept.

## Where the first task files go

When the task feature starts, use:

```text
Domain/
  Tasks/
    TaskItem.cs        # one task and its rules
    TaskStatus.cs      # Open, Completed, etc.
```

Keep these files together because they change for the same business reason: task behavior.

## Where recurring tasks go

Recurring behavior is part of the task concept, so begin in the same folder:

```text
Domain/
  Tasks/
    TaskItem.cs
    TaskStatus.cs
    RecurrenceRule.cs
    RecurrencePattern.cs
```

Do not create a separate `RecurringTasks/` folder at first. It would split closely related rules and make navigation harder.

Create a nested folder only if recurrence becomes a substantial sub-concept with several dedicated types:

```text
Domain/
  Tasks/
    TaskItem.cs
    TaskStatus.cs
    Recurrence/
      RecurrenceRule.cs
      RecurrencePattern.cs
      NextOccurrenceCalculator.cs
```

This is a growth step, not a starting requirement.

## What belongs in Domain

| Put in Domain | Keep out of Domain |
| --- | --- |
| `TaskItem` and its valid state transitions | SQLite table mapping or SQL |
| `Duration` and its validity rules | an Avalonia text box |
| recurrence calculation rules | a cron expression parser tied to an external service |
| task priority/status meanings | JSON, HTTP, or database DTOs |

## Before adding a file

Ask these questions:

1. Which business concept owns this idea: Tasks, Time, Media, or something else?
2. Is it a real business rule or only a storage/UI detail?
3. Will it change when the owning concept changes?
4. Does an existing concept folder already own it?

If it is a task rule, start in `Domain/Tasks/`. Do not add more nesting until it helps navigation.

## Tests mirror source folders

A domain file has a similarly placed test:

```text
src/ZelForge.Core/Domain/Tasks/TaskItem.cs
tests/ZelForge.Core.Tests/Domain/Tasks/TaskItemTests.cs
```
