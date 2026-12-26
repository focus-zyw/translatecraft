using System.IO;
using System.Reflection;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace TranslateCraft;

internal sealed record PhonemeEntry(
    [property: JsonPropertyName("id")] string Id,
    [property: JsonPropertyName("teachingIpa")] string TeachingIpa,
    [property: JsonPropertyName("category")] string Category,
    [property: JsonPropertyName("cmu")] string[] Cmu,
    [property: JsonPropertyName("aliases")] Dictionary<string, string[]> Aliases);

internal sealed record PhonemeAliasFile(
    [property: JsonPropertyName("schemaVersion")] int SchemaVersion,
    [property: JsonPropertyName("contentVersion")] string ContentVersion,
    [property: JsonPropertyName("multiCharUnits")] string[] MultiCharUnits,
    [property: JsonPropertyName("phonemes")] PhonemeEntry[] Phonemes);

internal sealed record PhonemeResolution(string Raw, PhonemeEntry? Entry, string Locale, bool IsExactTeachingIpa);

internal sealed class PhonemeCatalog
{
    internal const int SupportedSchemaVersion = 1;
    static readonly JsonSerializerOptions JsonOptions = new() { PropertyNameCaseInsensitive = true };

    readonly Dictionary<string, PhonemeEntry> byId = new(StringComparer.Ordinal);
    readonly Dictionary<string, PhonemeEntry> byIpa = new(StringComparer.Ordinal);
    readonly Dictionary<string, Dictionary<string, PhonemeEntry>> byLocaleAlias = new(StringComparer.Ordinal);
    readonly string[] multiUnits;

    internal int SchemaVersion { get; }
    internal string ContentVersion { get; }
    internal IReadOnlyList<PhonemeEntry> Entries { get; }

    static readonly Lazy<PhonemeCatalog> Embedded = new(LoadEmbedded);
    internal static PhonemeCatalog Default => Embedded.Value;

    PhonemeCatalog(PhonemeAliasFile data)
    {
        if (data.SchemaVersion != SupportedSchemaVersion)
            throw new InvalidDataException($"不支持的音素别名表版本：{data.SchemaVersion}");
        if (string.IsNullOrWhiteSpace(data.ContentVersion))
            throw new InvalidDataException("音素别名表缺少 contentVersion");
        if (data.Phonemes == null || data.Phonemes.Length == 0)
            throw new InvalidDataException("音素别名表为空");

        SchemaVersion = data.SchemaVersion;
        ContentVersion = data.ContentVersion;
        Entries = data.Phonemes;
        multiUnits = (data.MultiCharUnits ?? [])
            .Where(u => !string.IsNullOrEmpty(u))
            .Distinct(StringComparer.Ordinal)
            .OrderByDescending(u => u.Length)
            .ToArray();

        foreach (var entry in data.Phonemes)
        {
            if (entry == null || string.IsNullOrWhiteSpace(entry.Id) || string.IsNullOrWhiteSpace(entry.TeachingIpa))
                throw new InvalidDataException("音素条目缺少 id 或 teachingIpa");
            if (!byId.TryAdd(entry.Id, entry))
                throw new InvalidDataException($"重复的音素 ID：{entry.Id}");
            if (!byIpa.TryAdd(entry.TeachingIpa, entry))
                throw new InvalidDataException($"重复的教学音标：{entry.TeachingIpa}");

            if (entry.Aliases == null) continue;
            foreach (var (scope, list) in entry.Aliases)
            {
                if (!byLocaleAlias.TryGetValue(scope, out var map))
                    byLocaleAlias[scope] = map = new(StringComparer.Ordinal);
                foreach (var alias in list ?? [])
                {
                    if (!string.IsNullOrEmpty(alias) && !map.ContainsKey(alias))
                        map[alias] = entry;
                }
            }
        }
    }

    internal static PhonemeCatalog LoadEmbedded()
    {
        var asm = Assembly.GetExecutingAssembly();
        const string resourceName = "TranslateCraft.Data.phoneme-aliases.json";
        using var stream = asm.GetManifestResourceStream(resourceName)
            ?? throw new FileNotFoundException($"缺少内嵌资源：{resourceName}");
        using var reader = new StreamReader(stream);
        return LoadJson(reader.ReadToEnd());
    }

    internal static PhonemeCatalog LoadJson(string json)
    {
        var data = JsonSerializer.Deserialize<PhonemeAliasFile>(json, JsonOptions)
            ?? throw new InvalidDataException("音素别名表 JSON 解析失败");
        return new PhonemeCatalog(data);
    }

    internal PhonemeEntry? FindById(string id) =>
        string.IsNullOrEmpty(id) ? null : byId.GetValueOrDefault(id);

    internal PhonemeEntry? FindByIpa(string ipa) =>
        string.IsNullOrEmpty(ipa) ? null : byIpa.GetValueOrDefault(ipa);

    internal PhonemeResolution Resolve(string rawSymbol, string locale = "en-US")
    {
        var raw = rawSymbol ?? "";
        var clean = raw.Trim().Trim('/', '[', ']');
        if (clean.Length == 0) return new(raw, null, locale, false);
        if (byLocaleAlias.TryGetValue(locale, out var scoped) && scoped.TryGetValue(clean, out var localHit))
            return new(raw, localHit, locale, localHit.TeachingIpa == clean);
        if (byIpa.TryGetValue(clean, out var exact))
            return new(raw, exact, locale, true);
        if (byLocaleAlias.TryGetValue("all", out var common) && common.TryGetValue(clean, out var fallback))
            return new(raw, fallback, locale, fallback.TeachingIpa == clean);
        return new(raw, null, locale, false);
    }

    internal string[] TokenizeIpa(string ipa, bool stripStress = true)
    {
        if (string.IsNullOrWhiteSpace(ipa)) return [];
        var clean = ipa.Trim().Trim('/', '[', ']');
        var units = new List<string>();
        int i = 0;
        while (i < clean.Length)
        {
            char c = clean[i];
            if (char.IsWhiteSpace(c) || c == '.') { i++; continue; }
            if (stripStress && c is 'ˈ' or 'ˌ') { i++; continue; }
            string? matched = null;
            foreach (var unit in multiUnits)
            {
                if (i + unit.Length <= clean.Length && string.CompareOrdinal(clean, i, unit, 0, unit.Length) == 0)
                {
                    matched = unit;
                    break;
                }
            }
            if (matched != null)
            {
                units.Add(matched);
                i += matched.Length;
            }
            else
            {
                units.Add(clean[i].ToString());
                i++;
            }
        }
        return units.ToArray();
    }

    internal string CanonicalUnit(string phone, string locale = "en-US") =>
        Resolve(phone, locale).Entry?.Id ?? phone.Trim();

    internal bool SamePhone(string a, string b, string locale = "en-US") =>
        string.Equals(CanonicalUnit(a, locale), CanonicalUnit(b, locale), StringComparison.Ordinal);

    internal bool SameSequence(IReadOnlyList<string> a, IReadOnlyList<string> b, string locale = "en-US")
    {
        if (a.Count != b.Count) return false;
        for (int i = 0; i < a.Count; i++)
            if (!SamePhone(a[i], b[i], locale)) return false;
        return true;
    }
}
