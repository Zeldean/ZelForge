namespace ZelForge.Core.Domain.Time;

public sealed class Duration
{
    public TimeSpan Time { get; }

    private Duration(TimeSpan time)
    {
        if (time < TimeSpan.Zero)
        {
            throw new ArgumentOutOfRangeException(
                nameof(time),
                time,
                "Duration cannot be negative.");
        }

        Time = time;
    }

    public static Duration FromSeconds(int totalSeconds) => new(TimeSpan.FromSeconds(totalSeconds));
    public static Duration FromMinutes(int totalMinutes) => new(TimeSpan.FromMinutes(totalMinutes));
    public static Duration FromHours(int totalHours) => new(TimeSpan.FromHours(totalHours));
    public static Duration FromDays(int totalDays) => new(TimeSpan.FromDays(totalDays));

    public static Duration Calculate(DateTime startDateTime, DateTime endDateTime)
    {
        if (endDateTime < startDateTime)
        {
            throw new ArgumentException(
                "Start time must be before or equal to end time.",
                nameof(endDateTime));
        }

        return new Duration(endDateTime - startDateTime);
    }
}
