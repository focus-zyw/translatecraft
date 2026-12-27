using System.IO;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace TranslateCraft;

internal sealed record CoachConfig(
    int WindowDays = 14,
    int MinListeningItems = 6,
    int MinListeningErrors = 3,
    int MinSpeakingTakes = 3,
    int MinSpeakingWords = 2,
    double LowScoreThreshold = 80.0,
    Dictionary<string, DateTimeOffset>? DeferredUntil = null)
{
    internal CoachConfig Normalized() => new(
        Math.Clamp(WindowDays, 3, 90),
        Math.Clamp(MinListeningItems, 2, 50),
        Math.Clamp(MinListeningErrors, 1, Math.Clamp(MinListeningItems, 2, 50)),
        Math.Clamp(MinSpeakingTakes, 1, 30),
        Math.Clamp(MinSpeakingWords, 1, 20),
        Math.Clamp(LowScoreThreshold, 50, 95),
        DeferredUntil ?? new Dictionary<string, DateTimeOffset>(StringComparer.Ordinal));
}

internal sealed record OriginSession(
    string Sentence,
    string Translation,
    string Accent,
    int CaretIndex = 0,
    int SelectionStart = 0,
    int SelectionLength = 0,
    string? FocusWord = null,
    string? TargetSoundId = null,
    string? TargetSoundIpa = null,
    int? MaterialId = null,
    string? MaterialKind = null,
    int? MaterialVersion = null,
    double? BaselineScore = null,
    bool ReturnedFromDrill = false);

internal sealed record ListeningRecommendation(
    string RecommendationKey,
    ContrastGroup Group,
    string Mode,
    string Accent,
    int WindowDays,
    int DistinctItems,
    int FirstAttemptErrors,
    int Side0As1Errors,
    int Side1As0Errors,
    string DirectionZh,
    string ReasonZh,
    string EvidenceZh,
    string RecommendedPairId,
    string? RecommendedFrameId,
    bool IsDeferred,
    bool IsSkipped);

internal sealed record ListeningDiagnosis(
    string Accent,
    int WindowDays,
    int TotalAttemptsInWindow,
    int MaxGroupDistinctItems,
    int LegacyUnknownAccentCount,
    IReadOnlyList<ListeningRecommendation> Recommendations,
    string StatusNoteZh);

internal sealed record SpeakingRecommendation(
    string RecommendationKey,
    string SoundId,
    string TeachingIpa,
    string Accent,
    int WindowDays,
    int ValidRecordingCount,
    string[] DistinctWords,
    double MeanScore,
    string LowestWord,
    string? ContextSentence,
    IReadOnlyList<SoundGroupLink> LinkedGroups,
    string ReasonZh,
    string EvidenceZh,
    bool IsDeferred,
    bool IsSkipped);

internal sealed record SpeakingDiagnosis(
    string Accent,
    int WindowDays,
    int TotalScoredTakesInWindow,
    int MaxSoundTakeCount,
    int MaxSoundWordCount,
    bool HasAnyCloudScores,
    IReadOnlyList<SpeakingRecommendation> Recommendations,
    string StatusNoteZh);

internal enum MaterialSyncStatus { NotMaterial, Ok, Updated, Deleted }
internal sealed record MaterialSyncCheck(MaterialSyncStatus Status, string? MessageZh, int? LatestVersion = null, string? LatestEnglish = null);

internal sealed class LabCoach
{
    readonly string configPath;
    internal CoachConfig Config { get; private set; }
    internal string? Error { get; private set; }

    internal LabCoach(string path, CoachConfig? initial = null)
    {
        configPath = string.IsNullOrEmpty(path) ? path : Path.GetFullPath(path);
        if (initial != null)
        {
            Config = initial.Normalized();
            return;
        }
        Config = new CoachConfig().Normalized();
        try
        {
            if (string.IsNullOrEmpty(path)) return;
            var loaded = JsonSerializer.Deserialize<CoachConfig>(File.ReadAllText(path));
            if (loaded == null) throw new JsonException();
            Config = loaded.Normalized();
        }
        catch (FileNotFoundException) { }
        catch (DirectoryNotFoundException) { }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException)
        {
            Error = "推荐配置无法读取，已保留原文件。更改仅本次生效，请检查 lab-coach.json 后重启。";
        }
    }

    internal void UpdateConfig(CoachConfig updated, CoachConfig? original = null)
    {
        // The dialog submits all six fields. Only apply edits relative to what it displayed.
        var old = original ?? Config;
        Save(current => current with
        {
            WindowDays = updated.WindowDays == old.WindowDays ? current.WindowDays : updated.WindowDays,
            MinListeningItems = updated.MinListeningItems == old.MinListeningItems ? current.MinListeningItems : updated.MinListeningItems,
            MinListeningErrors = updated.MinListeningErrors == old.MinListeningErrors ? current.MinListeningErrors : updated.MinListeningErrors,
            MinSpeakingTakes = updated.MinSpeakingTakes == old.MinSpeakingTakes ? current.MinSpeakingTakes : updated.MinSpeakingTakes,
            MinSpeakingWords = updated.MinSpeakingWords == old.MinSpeakingWords ? current.MinSpeakingWords : updated.MinSpeakingWords,
            LowScoreThreshold = updated.LowScoreThreshold == old.LowScoreThreshold ? current.LowScoreThreshold : updated.LowScoreThreshold
        });
    }

    internal void Defer(string recommendationKey, DateTimeOffset now, int hours = 24) =>
        Save(current => current with
        {
            DeferredUntil = new Dictionary<string, DateTimeOffset>(current.DeferredUntil ?? [], StringComparer.Ordinal)
            {
                [recommendationKey] = now.AddHours(hours)
            }
        });

    internal void ClearDeferred() => Save(current => current with { DeferredUntil = null });

    internal void Reset() => Save(_ => new CoachConfig());

    internal bool IsDeferred(string recommendationKey, DateTimeOffset now) =>
        Config.DeferredUntil != null
        && Config.DeferredUntil.TryGetValue(recommendationKey, out var until)
        && until > now;

    void Save(Func<CoachConfig, CoachConfig> edit)
    {
        Config = edit(Config).Normalized();
        if (Error != null || string.IsNullOrEmpty(configPath)) return;
        try
        {
            using var writer = LabArchive.AcquireWriter(configPath);
            var latest = new LabCoach(configPath);
            if (latest.Error != null) { Error = latest.Error; return; }
            Config = edit(latest.Config).Normalized();
            LabArchive.Write(configPath, Config, new JsonSerializerOptions { WriteIndented = true });
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            Error = "无法写入推荐配置，当前更改仅在本次会话生效。请检查磁盘空间和权限后重启。";
        }
    }

    internal ListeningDiagnosis AnalyzeListening(
        IReadOnlyList<PairAttempt> attempts,
        ContrastBank bank,
        string accent,
        DateTimeOffset now,
        ISet<string>? skippedTaskKeys = null)
    {
        var cutoff = now.AddDays(-Config.WindowDays);
        int legacyUnknown = 0;
        var inWindow = new List<ResolvedAttempt>();

        foreach (var item in attempts)
        {
            if (item.Time < cutoff || item.Time > now) continue;
            if (item.EffectiveLang == "unknown") { legacyUnknown++; continue; }
            if (!string.Equals(item.EffectiveLang, accent, StringComparison.Ordinal)) continue;
            var resolved = LabHistory.Resolve(item, bank);
            if (resolved.Group == null || resolved.Pair == null) continue;
            inWindow.Add(resolved);
        }

        // Group by (GroupId, Mode), then take ONLY chronological FIRST attempt per distinct item (PairId, FrameId).
        var buckets = inWindow.GroupBy(r => (GroupId: r.Group!.Id, Mode: r.Raw.EffectiveMode));
        var recs = new List<ListeningRecommendation>();
        int maxDistinct = 0;

        foreach (var bucket in buckets)
        {
            var firstByItem = bucket
                // LabHistory stores newest first. Stable time sorting must prefer the earlier append on ties.
                .Reverse()
                .OrderBy(r => r.Raw.Time)
                .GroupBy(r => (PairId: r.Pair!.Id, FrameId: r.Raw.FrameId ?? ""))
                .Select(g => g.First())
                .ToList();

            int distinctCount = firstByItem.Count;
            if (distinctCount > maxDistinct) maxDistinct = distinctCount;
            var errors = firstByItem.Where(r => !r.Correct).ToList();
            if (distinctCount < Config.MinListeningItems || errors.Count < Config.MinListeningErrors)
                continue;

            var group = firstByItem[0].Group!;
            int s0As1 = errors.Count(r => r.CanonicalAnswer == 0 && r.CanonicalChoice == 1);
            int s1As0 = errors.Count(r => r.CanonicalAnswer == 1 && r.CanonicalChoice == 0);
            string l0 = PronunciationLab.FormatGroupLabel(group, 0);
            string l1 = PronunciationLab.FormatGroupLabel(group, 1);
            string dirText = (s0As1, s1As0) switch
            {
                (> 0, 0) => $"主要将 {l0} 误听为 {l1}（{s0As1} 次）",
                (0, > 0) => $"主要将 {l1} 误听为 {l0}（{s1As0} 次）",
                _ => $"双向混淆：{l0}→{l1} {s0As1} 次，{l1}→{l0} {s1As0} 次"
            };

            string recKey = $"coach:listen:{accent}:{group.Id}:{bucket.Key.Mode}";
            string taskHash = PronunciationLab.TaskKey(recKey);
            bool deferred = IsDeferred(recKey, now);
            bool skipped = skippedTaskKeys?.Contains(taskHash) == true;
            var target = errors[^1];
            double acc = 100.0 * (distinctCount - errors.Count) / distinctCount;
            string modeLabel = PairQuizState.ModeLabelZh(bucket.Key.Mode);
            string reason = $"近 {Config.WindowDays} 天 {accent} {modeLabel}：首次作答 {distinctCount} 题错 {errors.Count} 题（正确率 {acc:0.#}%），{dirText}。";
            string evidence = $"触发规则：最近 {Config.WindowDays} 天内，同口音同题型不同题目 ≥ {Config.MinListeningItems} 题且首次答错 ≥ {Config.MinListeningErrors} 题。"
                + $"\n当前样本：{distinctCount} 题，首次答错 {errors.Count} 题（重复重练不重复计入首次样本）。\n误选方向：{dirText}。";

            recs.Add(new(
                recKey, group, bucket.Key.Mode, accent, Config.WindowDays,
                distinctCount, errors.Count, s0As1, s1As0,
                dirText, reason, evidence,
                target.Pair!.Id, target.Raw.FrameId,
                deferred, skipped));
        }

        recs = recs.OrderBy(r => r.IsDeferred || r.IsSkipped)
            .ThenByDescending(r => r.FirstAttemptErrors / (double)r.DistinctItems)
            .ThenByDescending(r => r.FirstAttemptErrors)
            .ToList();

        string statusNote = recs.Count > 0
            ? $"近 {Config.WindowDays} 天（{accent}）定位到 {recs.Count} 组听辨薄弱项。"
            : maxDistinct < Config.MinListeningItems
                ? $"样本不足 · 继续收集（近 {Config.WindowDays} 天 {accent} 单组单题型最多已收集 {maxDistinct} / {Config.MinListeningItems} 题，暂不输出诊断）。"
                : $"近 {Config.WindowDays} 天 {accent} 听辨表现稳定（暂未触发复练阈值）。";

        return new(accent, Config.WindowDays, inWindow.Count, maxDistinct, legacyUnknown, recs, statusNote);
    }

    internal SpeakingDiagnosis AnalyzeSpeaking(
        IReadOnlyList<Take> takes,
        ContrastBank bank,
        string accent,
        DateTimeOffset now,
        ISet<string>? skippedTaskKeys = null)
    {
        var cutoff = now.AddDays(-Config.WindowDays);
        var accentAll = takes.Where(t => string.Equals(t.Lang, accent, StringComparison.Ordinal) && t.At <= now).ToList();
        bool hasAnyScores = accentAll.Any(t => t.Phones.Length > 0 || t.Total.HasValue || t.Accuracy.HasValue);

        var recent = accentAll.Where(t => t.At >= cutoff && t.Phones.Length > 0).ToList();
        var bySound = new Dictionary<string, (List<(Take Take, SoundGrade Grade)> Entries, HashSet<Take> DistinctTakes, HashSet<string> Words)>(StringComparer.Ordinal);

        foreach (var take in recent)
        {
            foreach (var phone in take.Phones)
            {
                // Missing/invalid scores are never counted as 0.
                if (!double.IsFinite(phone.Score) || phone.Score < 0 || phone.Score > 100) continue;
                var resolved = bank.Phonemes.Resolve(phone.Sound, accent);
                string soundId = resolved.Entry?.Id ?? phone.Sound;
                if (!bySound.TryGetValue(soundId, out var acc))
                    bySound[soundId] = acc = ([], new HashSet<Take>(), new HashSet<string>(StringComparer.OrdinalIgnoreCase));
                acc.Entries.Add((take, phone));
                acc.DistinctTakes.Add(take);
                if (!string.IsNullOrWhiteSpace(phone.Word)) acc.Words.Add(phone.Word.Trim());
            }
        }

        int maxTakes = bySound.Values.Select(v => v.DistinctTakes.Count).DefaultIfEmpty(0).Max();
        int maxWords = bySound.Values.Select(v => v.Words.Count).DefaultIfEmpty(0).Max();
        var recs = new List<SpeakingRecommendation>();

        foreach (var (soundId, data) in bySound)
        {
            int validTakeCount = data.DistinctTakes.Count;
            int wordCount = data.Words.Count;
            if (validTakeCount < Config.MinSpeakingTakes || wordCount < Config.MinSpeakingWords)
                continue;
            double mean = data.Entries.Average(e => e.Grade.Score);
            if (mean >= Config.LowScoreThreshold)
                continue;

            var entry = bank.Phonemes.FindById(soundId);
            string teachingIpa = entry?.TeachingIpa ?? data.Entries[0].Grade.Sound;
            var lowest = data.Entries.MinBy(e => e.Grade.Score);
            string? contextSentence = data.DistinctTakes
                .OrderByDescending(t => t.At)
                .Select(t => t.Text)
                .FirstOrDefault(txt => txt.Contains(' '));

            var linked = bank.GroupsForSound(soundId);
            string recKey = $"coach:speak:{accent}:{soundId}";
            string taskHash = PronunciationLab.TaskKey(recKey);
            bool deferred = IsDeferred(recKey, now);
            bool skipped = skippedTaskKeys?.Contains(taskHash) == true;
            var wordList = data.Words.OrderBy(w => w, StringComparer.OrdinalIgnoreCase).Take(6).ToArray();

            string reason = $"近 {Config.WindowDays} 天 {accent}：{validTakeCount} 次有效录音（覆盖 {wordCount} 个词：{string.Join("、", wordList.Take(4))}）中 /{teachingIpa}/ 均分 {mean:0.#}（低于 {Config.LowScoreThreshold:0.#}）。";
            string evidence = $"触发规则：最近 {Config.WindowDays} 天内，至少 {Config.MinSpeakingTakes} 次有效评分录音且跨 ≥ {Config.MinSpeakingWords} 个不同单词出现同一音素均分 < {Config.LowScoreThreshold:0.#}。"
                + $"\n当前样本：{validTakeCount} 次录音，涉及单词：{string.Join(", ", wordList)}，均分 {mean:0.#}（评分缺失不计零分）。"
                + "\n重要边界：单音低分仅说明该音需加强，无法单独断定具体混淆对象；建议先查看发音原理，再按需对照辨音并放回原句跟读。";

            recs.Add(new(
                recKey, soundId, teachingIpa, accent, Config.WindowDays,
                validTakeCount, wordList, mean, lowest.Grade.Word, contextSentence,
                linked, reason, evidence, deferred, skipped));
        }

        recs = recs.OrderBy(r => r.IsDeferred || r.IsSkipped)
            .ThenBy(r => r.MeanScore)
            .ToList();

        string statusNote = !hasAnyScores
            ? "未检测到云端发音评分 · 离线模式同样支持盲听错题、本地示范、双词挑战与影子跟读自评。"
            : recs.Count > 0
                ? $"近 {Config.WindowDays} 天（{accent}）定位到 {recs.Count} 个需加强发音音素。"
                : $"样本不足 · 继续收集（近 {Config.WindowDays} 天 {accent} 有效评分录音 {recent.Count} 次，需同音 ≥ {Config.MinSpeakingTakes} 次且跨 ≥ {Config.MinSpeakingWords} 词才触发诊断）。";

        return new(accent, Config.WindowDays, recent.Count, maxTakes, maxWords, hasAnyScores, recs, statusNote);
    }

    internal static MaterialSyncCheck CheckMaterialStatus(OriginSession? session, JsonNode? materialNode)
    {
        if (session == null || session.MaterialId == null)
            return new(MaterialSyncStatus.NotMaterial, null);
        if (materialNode == null)
            return new(MaterialSyncStatus.Deleted, $"原保存材料 #{session.MaterialId} 已被删除，无法跨次恢复原文（系统不从临时指纹反推文本）。");
        int latestVer = materialNode["current_version"]?.GetValue<int>() ?? 0;
        var versions = materialNode["versions"]?.AsArray();
        var latestContent = versions != null && versions.Count > 0 ? versions[0]?["content"]?.ToString() ?? "" : "";
        var src = materialNode["source_text"]?.ToString() ?? "";
        var dir = materialNode["direction"]?.ToString() ?? "en2zh";
        var english = dir == "zh2en" ? latestContent : src;
        if (session.MaterialVersion.HasValue && latestVer != session.MaterialVersion.Value)
            return new(MaterialSyncStatus.Updated,
                $"原保存材料 #{session.MaterialId} 已更新至第 {latestVer} 版（当前回练基于第 {session.MaterialVersion} 版），已保留本次原句，可按需切到最新版。",
                latestVer, english);
        return new(MaterialSyncStatus.Ok, null, latestVer, english);
    }
}
