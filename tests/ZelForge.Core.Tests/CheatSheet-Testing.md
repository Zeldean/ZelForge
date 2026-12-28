# Cheat sheet: Testing Core

## Purpose

Tests describe and protect the behavior of `ZelForge.Core`. They are not tests for the terminal or desktop UI yet.

## Mirror the source layout

Put a test next to the same conceptual path used by the source file:

```text
src/ZelForge.Core/Domain/Time/Duration.cs
tests/ZelForge.Core.Tests/Domain/Time/DurationTests.cs

src/ZelForge.Core/Domain/Tasks/TaskItem.cs
tests/ZelForge.Core.Tests/Domain/Tasks/TaskItemTests.cs
```

## The learning loop: red, green, refactor

1. **Red** — write one focused test for a behavior that does not work yet. Run `dotnet test`; it should fail for the expected reason.
2. **Green** — write the smallest implementation that makes the test pass. Run `dotnet test` again.
3. **Refactor** — improve names or structure without changing behavior. Run `dotnet test` once more.

## Good test shape

Use a descriptive method name and separate Arrange, Act, Assert sections when they help readability:

```csharp
[Fact]
public void FromMinutes_rejects_negative_values()
{
    // Arrange
    var minutes = -1;

    // Act
    var action = () => Duration.FromMinutes(minutes);

    // Assert
    Assert.Throws<ArgumentOutOfRangeException>(action);
}
```

The exact exception or policy is a domain decision. The important lesson is to make the decision explicit and test it.

## Commands

From the repository root:

```bash
dotnet test
dotnet build
```

Run tests before considering a small learning step complete.
