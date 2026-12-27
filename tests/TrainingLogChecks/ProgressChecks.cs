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
        internal bool Reject;
        internal HashSet<string> Grades = [];
        internal Task<JsonNode> Request(string path, object body)
        {
            if (path == "/api/learning/today")
                return Task.FromResult(JsonNode.Parse("""{"completed":[],"skipped":[]}""")!);
            Writes++;
            var data = JsonSerializer.SerializeToNode(body)!;
            if (Reject || Offline && data["mode"]!.ToString() == "listening") throw new IOException();
            Grades.Add(data["attempt_id"]!.ToString());
            if (Offline) throw new IOException("lost acknowledgement");
            return Delay?.Task ?? Task.FromResult(JsonNode.Parse("""{"saved":true}""")!);
        }
    }

    internal static async Task CheckScoreWrites(string root, Action<bool, string> check)
    {
        var path = Path.Combine(root, "scores.json");
        var lab = new PronunciationLab();
        var take = Take.Parse("synthetic", lab.Lang, JsonNode.Parse("""{"PronScore":78,"Words":[]}""")!);
        lab.training.Add(take with { Text = "prior" });
        var prior = File.ReadAllBytes(path);

        // A recorded shadow session already completed before the user requested a score.
        lab.api.Offline = false;
        await lab.CompleteRecording(take.Text);
        lab.api.Offline = true;
        Directory.CreateDirectory(path + ".tmp");
        lab.training.Add(take);
        Directory.Delete(path + ".tmp");
        await lab.CompleteRecording(take.Text);
        check(lab.training.Error != null && prior.SequenceEqual(File.ReadAllBytes(path)),
              "failed score staging preserves prior archive and reports session-only score");
        check(lab.api.Writes == 1 && lab.PendingGrades == 0,
              "assessment cannot turn acknowledged shadow progress into a pending grade");

        // A standalone assessment saves its score even when the ledger fails.
        lab = new PronunciationLab();
        lab.training.Add(take);
        lab.api.Reject = true;
        await lab.CompleteRecording(take.Text);
        var saved = File.ReadAllBytes(path);
        check(lab.PendingGrades == 1 && new TrainingLog(path).Matches(take.Text, lab.Lang).Count() == 1,
              "failed progress leaves one durable score");
        var id = lab.unsaved.Keys.Single();
        check(id == lab.recordingAttempt, "standalone score keeps its original attempt identity");
        lab.api.Reject = lab.api.Offline = false;
        await lab.RetryGrades();
        check(lab.api.Grades.SetEquals([id]) && lab.PendingGrades == 0 && saved.SequenceEqual(File.ReadAllBytes(path)),
              "explicit retry only writes original grade without touching score history");
    }

    internal static async Task CheckProgress(Action<bool, string> check)
    {
        var lab = new PronunciationLab();
        await lab.Complete("sample", "listening", "known");
        await lab.CompleteRecording("sample");
        check(lab.api.Grades.Count == 1 && lab.unsaved.Count == 2, "progress write failure and lost acknowledgement");
        check(lab.message.Contains("未确认") && lab.message.Contains("退出"), "progress warns about restart");
        var reopened = new PronunciationLab();
        check(reopened.unsaved.Count == 0, "no automatic replay on restart");
        var ids = lab.unsaved.Keys.ToArray();
        await lab.CompleteRecording("sample");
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
