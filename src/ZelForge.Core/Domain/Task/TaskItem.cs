using System.Xml;

namespace ZelForge.Core.Domain.Task;

public sealed class TaskItem
{
    public Guid Id { get; }
    public string TaskName { get; }

    private TaskItem(string name)
    {
        Id = Guid.CreateVersion7();
        TaskName = name;
    }

    public static TaskItem Create(string name)
    {
        return new TaskItem(name);
    }

}
