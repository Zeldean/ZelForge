# Cheat sheet: C# rewrite learning path

This is a sequence of small vertical lessons. Finish and test one checkpoint before starting the next.

## 1. Complete `Duration`

**Learn:** class, constructor, property, factory method, validation, and xUnit.

- Decide whether zero minutes is allowed.
- Add a test for negative minutes.
- Make `Duration.FromMinutes` enforce the decision.
- Run `dotnet test`.

**Done when:** valid and invalid inputs are both covered by tests.

## 2. Create the task domain

**Learn:** domain entities, enums, and state transitions.

- Add `Domain/Tasks/TaskItem.cs`.
- Give it an identity, title, status, and creation time.
- Add `TaskStatus`.
- Test that a task cannot have an empty title.

**Done when:** the task rules are testable without a database or UI.

## 3. Complete a task

**Learn:** methods that protect valid state changes.

- Add a `Complete` operation to `TaskItem`.
- Decide what happens when an already-completed task is completed again.
- Test both normal and invalid paths.

**Done when:** completing a task is one Core rule, not a CLI/UI rule.

## 4. Add recurrence to Tasks

**Learn:** keep related domain concepts together as they grow.

- Start `RecurrenceRule` in `Domain/Tasks/`.
- Define a small first scope: for example, daily or weekly only.
- Test next-occurrence calculation.
- Move recurrence into `Tasks/Recurrence/` only when several recurrence-specific types make the flat folder difficult to scan.

**Done when:** recurrence is modeled independently of the eventual database and UI.

## 5. Add a use case

**Learn:** application coordination versus domain rules.

- Add `Application/Tasks/CreateTask.cs`.
- Let it use `TaskItem` and an `ITaskRepository` interface.
- Test it with an in-memory fake repository.

**Done when:** an application action can be called by any future interface.

## 6. Add SQLite infrastructure

**Learn:** ports/interfaces and implementations.

- Create `ZelForge.Infrastructure` only now.
- Implement the task repository using SQLite.
- Keep SQL and connection details out of Core.

**Done when:** Core tests do not require SQLite.

## 7. Add the CLI

**Learn:** an adapter translates terminal input into a use case call.

- Create `ZelForge.Cli`.
- Implement one command: add a task.
- Do not duplicate title validation in the command handler.

**Done when:** the command creates a task through the same Core use case.

## 8. Add the desktop UI

**Learn:** MVVM and a second adapter over the same use cases.

- Create `ZelForge.Desktop`.
- Show and create tasks.
- Keep task rules out of views and view models.

**Done when:** the UI and CLI produce identical task behavior.

## When uncertain

Read [Architecture.md](../Architecture.md), then the cheat sheet nearest to the file you are editing. Prefer the smallest next lesson over designing future features early.
