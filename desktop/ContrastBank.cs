using System.IO;
using System.Reflection;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace TranslateCraft;

internal sealed record ContrastWord(
    [property: JsonPropertyName("text")] string Text,
    [property: JsonPropertyName("ipa")] string Ipa,
    [property: JsonPropertyName("meaningZh")] string MeaningZh,
    [property: JsonPropertyName("phones")] string[] Phones,
    [property: JsonPropertyName("cmu")] string? Cmu = null,
    [property: JsonPropertyName("stress")] int[]? Stress = null,
    [property: JsonPropertyName("senseNoteZh")] string? SenseNoteZh = null,
    [property: JsonPropertyName("spokenText")] string? SpokenText = null,
    [property: JsonPropertyName("cmuWord")] string? CmuWord = null)
{
    [JsonIgnore] public string AudioText => string.IsNullOrWhiteSpace(SpokenText) ? Text : SpokenText;
}

internal sealed record ContrastFrame(
    [property: JsonPropertyName("id")] string Id,
    [property: JsonPropertyName("sentence")] string Sentence,
    [property: JsonPropertyName("meaningZh")] string[] MeaningZh,
    [property: JsonPropertyName("locales")] string[]? Locales = null);

internal sealed record ContrastPair(
    [property: JsonPropertyName("id")] string Id,
    [property: JsonPropertyName("legacyKey")] string? LegacyKey,
    [property: JsonPropertyName("type")] string Type,
    [property: JsonPropertyName("position")] string Position,
    [property: JsonPropertyName("locales")] string[] Locales,
    [property: JsonPropertyName("disabledLocales")] string[]? DisabledLocales,
    [property: JsonPropertyName("words")] ContrastWord[] Words,
    [property: JsonPropertyName("frames")] ContrastFrame[]? Frames,
    [property: JsonPropertyName("source")] string Source,
    [property: JsonPropertyName("status")] string Status,
    [property: JsonPropertyName("audioVerified")] bool AudioVerified = false,
    [property: JsonPropertyName("localeNoteZh")] string? LocaleNoteZh = null);

internal sealed record ContrastGroup(
    [property: JsonPropertyName("id")] string Id,
    [property: JsonPropertyName("category")] string Category,
    [property: JsonPropertyName("subcategory")] string Subcategory,
    [property: JsonPropertyName("titleZh")] string TitleZh,
    [property: JsonPropertyName("displayOrder")] int DisplayOrder,
    [property: JsonPropertyName("contrast")] string[] Contrast,
    [property: JsonPropertyName("labels")] string[] Labels,
    [property: JsonPropertyName("locales")] string[] Locales,
    [property: JsonPropertyName("tipsZh")] string[] TipsZh,
    [property: JsonPropertyName("pairs")] ContrastPair[] Pairs,
    [property: JsonPropertyName("localeNoteZh")] string? LocaleNoteZh = null);

internal sealed record ContrastBankFile(
    [property: JsonPropertyName("schemaVersion")] int SchemaVersion,
    [property: JsonPropertyName("contentVersion")] string ContentVersion,
    [property: JsonPropertyName("groups")] ContrastGroup[] Groups);

internal enum LegacyMatchKind { Exact, Swapped, Ambiguous, Missing }

internal sealed record LegacyMatch(
    LegacyMatchKind Kind,
    ContrastGroup? Group,
    ContrastPair? Pair,
    bool Swapped);

internal sealed record SoundGroupLink(ContrastGroup Group, int Side);
internal sealed record SoundPairLink(ContrastGroup Group, ContrastPair Pair, int Side);

internal sealed class ContrastBank
{
    internal const int SupportedSchemaVersion = 1;
    static readonly JsonSerializerOptions JsonOptions = new() { PropertyNameCaseInsensitive = true };
    static readonly HashSet<string> AllowedCategories = ["vowel", "consonant", "special"];
    static readonly HashSet<string> AllowedTypes = ["minimal", "near-minimal", "epenthesis", "word-stress", "inflection", "contextual"];
    static readonly HashSet<string> AllowedLocales = ["en-US", "en-GB"];

    readonly Dictionary<string, ContrastGroup> groupsById = new(StringComparer.Ordinal);
    readonly Dictionary<string, (ContrastGroup Group, ContrastPair Pair)> pairsById = new(StringComparer.Ordinal);
    readonly Dictionary<string, (ContrastGroup Group, ContrastPair Pair)> pairsByLegacyKey = new(StringComparer.Ordinal);
    readonly Dictionary<string, List<SoundGroupLink>> groupsBySound = new(StringComparer.Ordinal);

    internal int SchemaVersion { get; }
    internal string ContentVersion { get; }
    internal PhonemeCatalog Phonemes { get; }
    internal IReadOnlyList<ContrastGroup> Groups { get; }
    internal int VerifiedPairCount { get; }
    internal int DraftPairCount { get; }

    static readonly Lazy<ContrastBank> Embedded = new(() => LoadEmbedded(PhonemeCatalog.Default));
    internal static ContrastBank Default => Embedded.Value;

    ContrastBank(ContrastBankFile raw, PhonemeCatalog catalog, bool includeDrafts)
    {
        Phonemes = catalog;
        var errors = Validate(raw, catalog);
        if (errors.Count > 0)
            throw new InvalidDataException("易混音词库校验失败：\n" + string.Join("\n", errors.Take(10)));

        SchemaVersion = raw.SchemaVersion;
        ContentVersion = raw.ContentVersion;

        int verified = 0, draft = 0;
        var activeGroups = new List<ContrastGroup>();
        foreach (var group in raw.Groups)
        {
            var activePairs = new List<ContrastPair>();
            foreach (var pair in group.Pairs)
            {
                if (pair.Status == "verified") verified++;
                else draft++;
                if (pair.Status == "verified" || includeDrafts)
                    activePairs.Add(pair);
            }
            if (activePairs.Count == 0) continue;
            var materialized = group with { Pairs = activePairs.ToArray() };
            activeGroups.Add(materialized);
        }

        // Preserve loaded order when displayOrder ties, but identity lookup never relies on order.
        Groups = activeGroups.ToArray();
        VerifiedPairCount = verified;
        DraftPairCount = draft;

        foreach (var group in Groups)
        {
            groupsById[group.Id] = group;
            for (int side = 0; side < Math.Min(2, group.Contrast.Length); side++)
            {
                var soundId = group.Contrast[side];
                if (catalog.FindById(soundId) == null) continue;
                if (!groupsBySound.TryGetValue(soundId, out var list))
                    groupsBySound[soundId] = list = [];
                if (!list.Any(l => l.Group.Id == group.Id && l.Side == side))
                    list.Add(new(group, side));
            }
            foreach (var pair in group.Pairs)
            {
                pairsById[pair.Id] = (group, pair);
                if (!string.IsNullOrEmpty(pair.LegacyKey))
                    pairsByLegacyKey[pair.LegacyKey] = (group, pair);
            }
        }
    }

    internal static ContrastBank LoadEmbedded(PhonemeCatalog? catalog = null)
    {
        var asm = Assembly.GetExecutingAssembly();
        const string resourceName = "TranslateCraft.Data.contrast-bank.json";
        using var stream = asm.GetManifestResourceStream(resourceName)
            ?? throw new FileNotFoundException($"缺少内嵌资源：{resourceName}");
        using var reader = new StreamReader(stream);
        return LoadJson(reader.ReadToEnd(), catalog ?? PhonemeCatalog.Default);
    }

    internal static ContrastBank LoadJson(string json, PhonemeCatalog? catalog = null, bool includeDrafts = false)
    {
        var file = JsonSerializer.Deserialize<ContrastBankFile>(json, JsonOptions)
            ?? throw new InvalidDataException("易混音词库 JSON 解析失败");
        return new ContrastBank(file, catalog ?? PhonemeCatalog.Default, includeDrafts);
    }

    internal static List<string> Validate(ContrastBankFile file, PhonemeCatalog catalog)
    {
        var errors = new List<string>();
        if (file == null) { errors.Add("词库对象为空"); return errors; }
        if (file.SchemaVersion != SupportedSchemaVersion)
            errors.Add($"不支持的 schemaVersion：{file.SchemaVersion}");
        if (string.IsNullOrWhiteSpace(file.ContentVersion))
            errors.Add("缺少 contentVersion");
        if (file.Groups == null || file.Groups.Length == 0)
        {
            errors.Add("groups 为空");
            return errors;
        }

        var groupIds = new HashSet<string>(StringComparer.Ordinal);
        var pairIds = new HashSet<string>(StringComparer.Ordinal);
        var frameIds = new HashSet<string>(StringComparer.Ordinal);
        var legacyKeys = new HashSet<string>(StringComparer.Ordinal);

        foreach (var g in file.Groups)
        {
            if (g == null) { errors.Add("存在空 group"); continue; }
            if (string.IsNullOrWhiteSpace(g.Id)) errors.Add("group 缺少 id");
            else if (!groupIds.Add(g.Id)) errors.Add($"重复的 group id：{g.Id}");
            if (!AllowedCategories.Contains(g.Category ?? ""))
                errors.Add($"{g.Id}: 无效的 category '{g.Category}'");
            if (g.Labels == null || g.Labels.Length != 2 || g.Labels.Any(string.IsNullOrWhiteSpace))
                errors.Add($"{g.Id}: labels 必须包含 2 个非空项");
            if (g.TipsZh == null || g.TipsZh.Length != 2 || g.TipsZh.Any(string.IsNullOrWhiteSpace))
                errors.Add($"{g.Id}: tipsZh 必须包含 2 条非空说明");
            if (g.Locales == null || g.Locales.Length == 0 || g.Locales.Any(l => !AllowedLocales.Contains(l)))
                errors.Add($"{g.Id}: locales 无效");
            if (g.Contrast == null || g.Contrast.Length != 2)
                errors.Add($"{g.Id}: contrast 必须包含 2 个标识");
            else if (g.Category != "special")
            {
                foreach (var cid in g.Contrast)
                    if (catalog.FindById(cid) == null)
                        errors.Add($"{g.Id}: 未知音素引用 '{cid}'");
            }
            if (g.Pairs == null || g.Pairs.Length == 0) { errors.Add($"{g.Id}: pairs 为空"); continue; }

            var unorderedWordPairs = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var p in g.Pairs)
            {
                if (p == null) { errors.Add($"{g.Id}: 存在空 pair"); continue; }
                if (string.IsNullOrWhiteSpace(p.Id)) errors.Add($"{g.Id}: pair 缺少 id");
                else if (!pairIds.Add(p.Id)) errors.Add($"重复的 pair id：{p.Id}");
                if (!string.IsNullOrEmpty(p.LegacyKey) && !legacyKeys.Add(p.LegacyKey))
                    errors.Add($"重复的 legacyKey：{p.LegacyKey}");
                if (!AllowedTypes.Contains(p.Type ?? ""))
                    errors.Add($"{p.Id}: 无效的 type '{p.Type}'");
                if (string.IsNullOrWhiteSpace(p.Position))
                    errors.Add($"{p.Id}: 缺少 position");
                if (p.Status is not ("verified" or "draft"))
                    errors.Add($"{p.Id}: 无效的 status '{p.Status}'");
                if (p.Locales == null || p.Locales.Length == 0 || p.Locales.Any(l => !AllowedLocales.Contains(l)))
                    errors.Add($"{p.Id}: locales 无效");
                if (p.Words == null || p.Words.Length != 2)
                {
                    errors.Add($"{p.Id}: words 必须包含 2 项");
                    continue;
                }
                foreach (var w in p.Words)
                {
                    if (w == null || string.IsNullOrWhiteSpace(w.Text) || string.IsNullOrWhiteSpace(w.Ipa)
                        || string.IsNullOrWhiteSpace(w.MeaningZh) || w.Phones == null || w.Phones.Length == 0)
                        errors.Add($"{p.Id}: 词项缺少 text / ipa / meaningZh / phones");
                }
                if (p.Words[0] != null && p.Words[1] != null)
                {
                    var w0 = p.Words[0].Text.Trim();
                    var w1 = p.Words[1].Text.Trim();
                    if (p.Type != "word-stress" && string.Equals(w0, w1, StringComparison.OrdinalIgnoreCase))
                        errors.Add($"{p.Id}: 非重音对立词对的两侧拼写相同 '{w0}'");
                    var unordered = string.Compare(w0, w1, StringComparison.OrdinalIgnoreCase) <= 0
                        ? $"{w0}|{w1}" : $"{w1}|{w0}";
                    if (!unorderedWordPairs.Add(unordered))
                        errors.Add($"{g.Id}/{p.Id}: 组内存在重复或反向重复词对 ({w0} / {w1})");

                    if (p.Type == "minimal" && g.Category != "special" && g.Contrast?.Length == 2
                        && p.Words[0].Phones is { Length: > 0 } ph0 && p.Words[1].Phones is { Length: > 0 } ph1)
                    {
                        ValidateMinimalPair(g, p, ph0, ph1, catalog, errors);
                    }
                }
                foreach (var frame in p.Frames ?? [])
                {
                    if (frame == null || string.IsNullOrWhiteSpace(frame.Id))
                        errors.Add($"{p.Id}: frame 缺少 id");
                    else if (!frameIds.Add(frame.Id))
                        errors.Add($"重复的 frame id：{frame.Id}");
                    if (string.IsNullOrWhiteSpace(frame?.Sentence) || CountOccurrences(frame.Sentence, "___") != 1)
                        errors.Add($"{p.Id}/{frame?.Id}: 例句必须包含且仅包含一个 ___ 空槽");
                    if (frame?.MeaningZh == null || frame.MeaningZh.Length != 2 || frame.MeaningZh.Any(string.IsNullOrWhiteSpace))
                        errors.Add($"{p.Id}/{frame?.Id}: 例句缺少双选项中文释义");
                }
            }
        }
        return errors;
    }

    static void ValidateMinimalPair(ContrastGroup g, ContrastPair p, string[] ph0, string[] ph1, PhonemeCatalog catalog, List<string> errors)
    {
        if (ph0.Length != ph1.Length)
        {
            errors.Add($"{p.Id}: minimal 词对音素长度不同 ({ph0.Length} vs {ph1.Length})");
            return;
        }
        var diffs = new List<int>();
        string locale = p.Locales.FirstOrDefault() ?? "en-US";
        for (int i = 0; i < ph0.Length; i++)
            if (!catalog.SamePhone(ph0[i], ph1[i], locale)) diffs.Add(i);

        if (diffs.Count != 1)
        {
            errors.Add($"{p.Id}: minimal 词对必须恰有 1 处音素差异，实际 {diffs.Count} 处");
            return;
        }
        int idx = diffs[0];
        var leftId = catalog.CanonicalUnit(ph0[idx], locale);
        var rightId = catalog.CanonicalUnit(ph1[idx], locale);
        if (leftId != g.Contrast[0] || rightId != g.Contrast[1])
            errors.Add($"{p.Id}: 差异音素 ({leftId} vs {rightId}) 与组别 ({g.Contrast[0]} vs {g.Contrast[1]}) 不符");

        if (p.Words[0].Stress is { Length: > 0 } s0 && p.Words[1].Stress is { Length: > 0 } s1
            && !s0.SequenceEqual(s1))
            errors.Add($"{p.Id}: minimal 词对重音模式不一致");
    }

    static int CountOccurrences(string text, string pattern)
    {
        int count = 0, pos = 0;
        while ((pos = text.IndexOf(pattern, pos, StringComparison.Ordinal)) >= 0)
        {
            count++;
            pos += pattern.Length;
        }
        return count;
    }

    internal ContrastGroup? FindGroup(string groupId) =>
        string.IsNullOrEmpty(groupId) ? null : groupsById.GetValueOrDefault(groupId);

    internal (ContrastGroup Group, ContrastPair Pair)? FindPair(string pairId) =>
        string.IsNullOrEmpty(pairId) ? null : pairsById.TryGetValue(pairId, out var found) ? found : null;

    internal IReadOnlyList<ContrastPair> PairsForLocale(ContrastGroup group, string locale) =>
        group.Pairs.Where(p => IsEnabledForLocale(p, locale)).ToArray();

    internal static bool IsEnabledForLocale(ContrastPair pair, string locale) =>
        pair.Locales.Contains(locale, StringComparer.Ordinal)
        && !(pair.DisabledLocales?.Contains(locale, StringComparer.Ordinal) ?? false);

    internal IReadOnlyList<SoundGroupLink> GroupsForSound(string soundId) =>
        groupsBySound.TryGetValue(soundId, out var list) ? list : [];

    internal SoundPairLink? FindPairForSoundAndWord(string soundId, string word, string? locale = null)
    {
        if (string.IsNullOrEmpty(soundId) || string.IsNullOrWhiteSpace(word)) return null;
        foreach (var link in GroupsForSound(soundId))
        {
            foreach (var pair in link.Group.Pairs)
            {
                if (locale != null && !IsEnabledForLocale(pair, locale)) continue;
                if (string.Equals(pair.Words[link.Side].Text, word, StringComparison.OrdinalIgnoreCase))
                    return new(link.Group, pair, link.Side);
            }
        }
        return null;
    }

    internal LegacyMatch FindByLegacyWords(string left, string right)
    {
        if (string.IsNullOrWhiteSpace(left) || string.IsNullOrWhiteSpace(right))
            return new(LegacyMatchKind.Missing, null, null, false);

        var directKey = left + "|" + right;
        if (pairsByLegacyKey.TryGetValue(directKey, out var directLegacy))
            return new(LegacyMatchKind.Exact, directLegacy.Group, directLegacy.Pair, false);

        var swappedKey = right + "|" + left;
        if (pairsByLegacyKey.TryGetValue(swappedKey, out var swappedLegacy))
            return new(LegacyMatchKind.Swapped, swappedLegacy.Group, swappedLegacy.Pair, true);

        var matches = new List<(ContrastGroup Group, ContrastPair Pair, bool Swapped)>();
        foreach (var group in Groups)
        {
            foreach (var pair in group.Pairs)
            {
                if (string.Equals(pair.Words[0].Text, left, StringComparison.Ordinal)
                    && string.Equals(pair.Words[1].Text, right, StringComparison.Ordinal))
                    matches.Add((group, pair, false));
                else if (string.Equals(pair.Words[0].Text, right, StringComparison.Ordinal)
                    && string.Equals(pair.Words[1].Text, left, StringComparison.Ordinal))
                    matches.Add((group, pair, true));
            }
        }
        if (matches.Count == 0) return new(LegacyMatchKind.Missing, null, null, false);
        if (matches.Count > 1) return new(LegacyMatchKind.Ambiguous, null, null, false);
        var only = matches[0];
        return new(only.Swapped ? LegacyMatchKind.Swapped : LegacyMatchKind.Exact, only.Group, only.Pair, only.Swapped);
    }

    internal static string CanonicalTaskKey(ContrastPair pair, string mode = "blind", string? frameId = null)
    {
        if (mode == "blind" && !string.IsNullOrEmpty(pair.LegacyKey))
            return pair.LegacyKey;
        return string.IsNullOrEmpty(frameId)
            ? $"pair:{pair.Id}|mode:{mode}"
            : $"pair:{pair.Id}|mode:{mode}|frame:{frameId}";
    }

    internal static string CategoryLabelZh(string category) => category switch
    {
        "vowel" => "元音组",
        "consonant" => "辅音组",
        "special" => "专项组",
        _ => "对照组"
    };
}
