using ZelForge.Core.Domain.Time;

namespace ZelForge.Core.Tests.Domain.Time;

public sealed class DurationTests
{
    [Fact]
    public void FromMinutes_creates_duration_with_expected_total_minutes()
    {
        var duration = Duration.FromMinutes(25);

        Assert.Equal(25, duration.Time.TotalMinutes);
    }

    [Fact]
    public void FromMinutes_allows_zero_minutes()
    {
        var duration = Duration.FromMinutes(0);

        Assert.Equal(TimeSpan.Zero, duration.Time);
    }

    [Fact]
    public void FromMinutes_rejects_negative_values()
    {
        var action = () => Duration.FromMinutes(-1);

        Assert.Throws<ArgumentOutOfRangeException>(action);
    }

    [Fact]
    public void FromSeconds_creates_duration_with_expected_total_seconds()
    {
        var duration = Duration.FromSeconds(30);

        Assert.Equal(30, duration.Time.TotalSeconds);
    }

    [Fact]
    public void FromHours_creates_duration_with_expected_total_hours()
    {
        var duration = Duration.FromHours(2);

        Assert.Equal(2, duration.Time.TotalHours);
    }

    [Fact]
    public void FromDays_creates_duration_with_expected_total_days()
    {
        var duration = Duration.FromDays(3);

        Assert.Equal(3, duration.Time.TotalDays);
    }

    [Fact]
    public void Calculate_returns_duration_between_two_times()
    {
        var start = new DateTime(2026, 12, 25, 10, 0, 0);
        var end = new DateTime(2026, 12, 25, 10, 25, 0);

        var duration = Duration.Calculate(start, end);

        Assert.Equal(25, duration.Time.TotalMinutes);
    }

    [Fact]
    public void Calculate_rejects_an_end_time_before_the_start_time()
    {
        var start = new DateTime(2026, 12, 25, 10, 25, 0);
        var end = new DateTime(2026, 12, 25, 10, 0, 0);

        var action = () => Duration.Calculate(start, end);

        Assert.Throws<ArgumentException>(action);
    }
}
