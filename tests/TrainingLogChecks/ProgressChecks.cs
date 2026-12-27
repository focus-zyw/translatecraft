using System.Text.Json;
using System.Text.Json.Nodes;

namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    readonly ProgressApi api = new();
    string message = "";
    void status(string text) => message = text;
    void ShowTraining() => throw new NotSupportedException();
    void SelectMode(bool _) => throw new NotSupportedException();
    void ReviewPairs(List<string> _) => throw new NotSupportedException();
    List<string> Mistakes() => [];

    sealed class ProgressApi
    {
        internal int Writes;
        internal TaskCompletionSource<JsonNode>? Delay;
        internal bool Offline = true;
        internal HashSet<string> Grades = [];
        internal Task<JsonNode> Request(string path, object body)
        {
            if (path == "/api/learning/today")
                return Task.FromResult(JsonNode.Parse("""{"completed":[],"skipped":[]}""")!);
            Writes++;
            var data = JsonSerializer.SerializeToNode(body)!;
            if (Offline && data["mode"]!.ToString() == "listening") throw new IOException();
            Grades.Add(data["attempt_id"]!.ToString());
            if (Offline) throw new IOException("lost acknowledgement");
            return Delay?.Task ?? Task.FromResult(JsonNode.Parse("""{"saved":true}""")!);
        }
    }

    internal static async Task CheckProgress(Action<bool, string> check)
    {
        var lab = new PronunciationLab();
        await lab.Complete("sample", "listening", "known");
        lab.recordingAttempt = Guid.NewGuid().ToString("N");
        await lab.Complete("sample", "shadow", "complete", lab.recordingAttempt);
        check(lab.api.Grades.Count == 1 && lab.unsaved.Count == 2, "progress write failure and lost acknowledgement");
        check(lab.message.Contains("未确认") && lab.message.Contains("退出"), "progress warns about restart");
        var reopened = new PronunciationLab();
        check(reopened.unsaved.Count == 0, "no automatic replay on restart");
        var ids = lab.unsaved.Keys.ToArray();
        await lab.Complete("sample", "shadow", "complete", lab.recordingAttempt);
        lab.api.Offline = false;
        await lab.RefreshPlan();
        check(lab.api.Writes == 2 && lab.unsaved.Count == 2, "plan refresh never retries progress");
        lab.api.Offline = true;
        await lab.RetryGrades();
        check(lab.PendingGrades == 2 && lab.api.Writes == 3, "failed explicit retry stops and retains both grades");
        lab.api.Offline = false;
        lab.api.Delay = new();
        var first = lab.RetryGrades();
        await lab.RetryGrades();
        check(lab.api.Writes == 4 && lab.PendingGrades == 2, "overlapping retry cannot resubmit a pending grade");
        lab.api.Delay.SetResult(JsonNode.Parse("""{"saved":true}""")!);
        await first;
        await lab.RetryGrades();
        check(lab.api.Grades.SetEquals(ids) && lab.api.Writes == 5 && lab.PendingGrades == 0,
              "explicit retry reuses both ids and clears only acknowledged grades");
    }
}
