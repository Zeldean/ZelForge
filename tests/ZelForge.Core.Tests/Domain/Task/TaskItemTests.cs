using ZelForge.Core.Domain.Task;

namespace ZelForge.Core.Tests.Domain.Task;
public sealed class TaskTests {

    [Fact]
    public void Create_assigns_a_non_empty_version_7_id()
    {
        var task = TaskItem.Create("Learn C#");

        Assert.NotEqual(Guid.Empty, task.Id);
        Assert.Equal(7, task.Id.Version);
    }
}


