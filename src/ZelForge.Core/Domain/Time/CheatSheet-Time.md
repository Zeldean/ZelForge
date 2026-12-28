# Cheat sheet: Time domain

## Purpose

`Domain/Time/` contains business meanings of time, not UI clocks or database timestamps.

The current `Duration` type represents an amount of elapsed or planned time through `TimeSpan`. It can be created from seconds, minutes, hours, or days. It is a small first example of a **value object**: its usefulness comes from the value it represents, not from a database identity.

## Put these here

- `Duration` — a meaningful amount of elapsed or planned time.
- Time-related validation rules.
- Later, task-session or scheduling values that genuinely belong to time itself.

## Do not put these here

- `DateTime.Now` calls scattered through application code.
- Avalonia time-picker controls.
- SQLite timestamp conversion.
- A desktop countdown timer implementation.

Those are infrastructure or UI concerns. Core may define a time abstraction later if it needs controllable “now” behavior for business rules.

## `Duration` learning checkpoints

Before treating `Duration` as complete, it should be able to answer:

- Can it be created from a positive minute count?
- What happens for zero minutes?
- What happens for negative minutes?
- Are those decisions protected by tests?

Keep the type small. Add operations only when a real ZelForge feature requires them.
