#if DEBUG
using System.IO;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace TranslateCraft;

internal static class LabUnitTests
{
    static void Assert(bool condition, string message)
    {
        if (!condition) throw new Exception("ASSERT FAILED: " + message);
    }

    internal static int RunAll(string? reportPath = null)
    {
        var results = new List<string>();
        void Run(string name, Action test)
        {
            test();
            results.Add("PASS " + name);
        }

        Run("EmbeddedLoadOutsideRepoCwd", TestEmbeddedLoadOutsideRepoCwd);
        Run("PhonemeCatalogAliasesAndMultiUnits", TestPhonemeCatalog);
        Run("ShuffledBankOrderIndependence", TestShuffledBankOrderIndependence);
        Run("ValidatorRejectsBadBanks", TestValidatorRejectsBadBanks);
        Run("LegacyTaskKeysAndSwapInvariance", TestLegacyTaskKeysAndSwapInvariance);
        Run("LegacyHistoryCompatibility", TestLegacyHistoryCompatibility);

        results.Add($"ALL {results.Count} C# LAB UNIT TESTS PASSED");
        var text = string.Join(Environment.NewLine, results);
        if (!string.IsNullOrEmpty(reportPath)) File.WriteAllText(reportPath, text);
        Console.WriteLine(text);
        return 0;
    }

    static void TestEmbeddedLoadOutsideRepoCwd()
    {
        var originalCwd = Environment.CurrentDirectory;
        var temp = Path.Combine(Path.GetTempPath(), "tc_cwd_" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temp);
        try
        {
            Environment.CurrentDirectory = temp;
            var phonemes = PhonemeCatalog.LoadEmbedded();
            var bank = ContrastBank.LoadEmbedded(phonemes);
            Assert(phonemes.Entries.Count == 47, $"Expected 47 phonemes, got {phonemes.Entries.Count}");
            Assert(bank.SchemaVersion == 1, "Unexpected schemaVersion");
            Assert(bank.Groups.Count >= 8, $"Expected >= 8 groups, got {bank.Groups.Count}");
            Assert(bank.VerifiedPairCount >= 32, $"Expected >= 32 pairs, got {bank.VerifiedPairCount}");
            Assert(bank.DraftPairCount == 0, "Default bank should have 0 drafts");
        }
        finally
        {
            Environment.CurrentDirectory = originalCwd;
            Directory.Delete(temp, true);
        }
    }

    static void TestPhonemeCatalog()
    {
        var catalog = PhonemeCatalog.Default;
        var r = catalog.Resolve("r", "en-US");
        Assert(r.Raw == "r" && r.Entry?.Id == "r" && r.Entry.TeachingIpa == "ɹ", "Alias r -> ɹ failed");
        var g = catalog.Resolve("g", "en-US");
        Assert(g.Raw == "g" && g.Entry?.Id == "g" && g.Entry.TeachingIpa == "ɡ", "Alias g -> ɡ failed");
        var iUs = catalog.Resolve("i", "en-US");
        Assert(iUs.Raw == "i" && iUs.Entry?.Id == "fleece", "Alias i -> fleece failed");
        var eUk = catalog.Resolve("e", "en-GB");
        Assert(eUk.Raw == "e" && eUk.Entry?.Id == "dress", "Alias e -> dress failed");
        var ju = catalog.Resolve("ju", "en-US");
        Assert(ju.Raw == "ju" && ju.Entry?.Id == "goose", "Alias ju -> goose failed");
        var nurseUs = catalog.Resolve("ɜ", "en-US");
        var nurseGb = catalog.Resolve("ɜ", "en-GB");
        Assert(nurseUs.Entry?.Id == "nurse_r" && nurseGb.Entry?.Id == "nurse", "Locale-scoped ɜ alias failed");

        var tokens = catalog.TokenizeIpa("/ˈtʃaɪld/");
        Assert(tokens.SequenceEqual(["tʃ", "aɪ", "l", "d"]), "Multi-char IPA tokenization failed: " + string.Join(",", tokens));
        var ship = catalog.TokenizeIpa("ʃɪp");
        var chip = catalog.TokenizeIpa("tʃɪp");
        Assert(ship.Length == 3 && chip.Length == 3, "Affricate tʃ must be single phoneme unit");
    }

    static void TestShuffledBankOrderIndependence()
    {
        var original = ContrastBank.Default;
        var asm = typeof(ContrastBank).Assembly;
        using var stream = asm.GetManifestResourceStream("TranslateCraft.Data.contrast-bank.json")!;
        using var reader = new StreamReader(stream);
        var root = JsonNode.Parse(reader.ReadToEnd())!.AsObject();
        var groups = root["groups"]!.AsArray();
        var reversedGroups = new JsonArray();
        for (int i = groups.Count - 1; i >= 0; i--)
        {
            var g = groups[i]!.DeepClone().AsObject();
            var pairs = g["pairs"]!.AsArray();
            var reversedPairs = new JsonArray();
            for (int j = pairs.Count - 1; j >= 0; j--)
                reversedPairs.Add(pairs[j]!.DeepClone());
            g["pairs"] = reversedPairs;
            reversedGroups.Add(g);
        }
        root["groups"] = reversedGroups;
        var shuffled = ContrastBank.LoadJson(root.ToJsonString());

        Assert(shuffled.Groups[0].Id != original.Groups[0].Id, "Shuffle did not change group order");
        Assert(shuffled.Groups.Count == original.Groups.Count, "Shuffled group count mismatch");

        // Sound -> exact pair mapping must be completely invariant to order!
        var ngOrig = original.FindPairForSoundAndWord("ng", "sing", "en-US");
        var ngShuf = shuffled.FindPairForSoundAndWord("ng", "sing", "en-US");
        Assert(ngOrig != null && ngShuf != null && ngOrig.Group.Id == ngShuf.Group.Id && ngOrig.Pair.Id == ngShuf.Pair.Id && ngOrig.Side == ngShuf.Side,
            "Sound-to-pair lookup changed after shuffling");

        // Legacy word lookup and swapped lookup must be identical!
        var m1 = shuffled.FindByLegacyWords("ship", "sheep");
        Assert(m1.Kind == LegacyMatchKind.Exact && m1.Pair?.Id == "pair-ship-sheep" && !m1.Swapped, "Legacy exact match failed after shuffle");
        var m2 = shuffled.FindByLegacyWords("sheep", "ship");
        Assert(m2.Kind == LegacyMatchKind.Swapped && m2.Pair?.Id == "pair-ship-sheep" && m2.Swapped, "Legacy swapped match failed after shuffle");
    }

    static void TestValidatorRejectsBadBanks()
    {
        var asm = typeof(ContrastBank).Assembly;
        using var stream = asm.GetManifestResourceStream("TranslateCraft.Data.contrast-bank.json")!;
        using var reader = new StreamReader(stream);
        var baseJson = reader.ReadToEnd();

        void ExpectInvalid(string label, Action<JsonObject> mutate)
        {
            var doc = JsonNode.Parse(baseJson)!.AsObject();
            mutate(doc);
            var file = JsonSerializer.Deserialize<ContrastBankFile>(doc.ToJsonString(), new JsonSerializerOptions { PropertyNameCaseInsensitive = true })!;
            var errs = ContrastBank.Validate(file, PhonemeCatalog.Default);
            Assert(errs.Count > 0, $"Validator should reject: {label}");
        }

        ExpectInvalid("unknown schemaVersion", d => d["schemaVersion"] = 99);
        ExpectInvalid("duplicate group id", d => d["groups"]!.AsArray()[1]!["id"] = d["groups"]!.AsArray()[0]!["id"]!.ToString());
        ExpectInvalid("duplicate pair id", d => d["groups"]!.AsArray()[0]!["pairs"]!.AsArray()[1]!["id"] = d["groups"]!.AsArray()[0]!["pairs"]!.AsArray()[0]!["id"]!.ToString());
        ExpectInvalid("unknown phoneme contrast", d => d["groups"]!.AsArray()[0]!["contrast"]!.AsArray()[0] = "nonexistent_sound");
        ExpectInvalid("empty meaningZh", d => d["groups"]!.AsArray()[0]!["pairs"]!.AsArray()[0]!["words"]!.AsArray()[0]!["meaningZh"] = "");
        ExpectInvalid("reverse duplicate pair", d =>
        {
            var pairs = d["groups"]!.AsArray()[0]!["pairs"]!.AsArray();
            var clone = pairs[0]!.DeepClone().AsObject();
            clone["id"] = "pair-sheep-ship-dup";
            clone["legacyKey"] = null;
            var w = clone["words"]!.AsArray();
            var w0 = w[0]!.DeepClone(); var w1 = w[1]!.DeepClone();
            w.Clear(); w.Add(w1); w.Add(w0);
            pairs.Add(clone);
        });
        ExpectInvalid("non-minimal marked minimal", d =>
        {
            var p = d["groups"]!.AsArray()[0]!["pairs"]!.AsArray()[0]!.AsObject();
            p["words"]!.AsArray()[1]!["phones"] = new JsonArray("k", "iː", "t");
        });
        ExpectInvalid("frame missing slot", d =>
        {
            var p = d["groups"]!.AsArray()[0]!["pairs"]!.AsArray()[0]!.AsObject();
            p["frames"] = new JsonArray(new JsonObject
            {
                ["id"] = "frame-bad",
                ["sentence"] = "No slot here.",
                ["meaningZh"] = new JsonArray("a", "b")
            });
        });

        // Draft pairs must NOT enter default loaded bank!
        var withDraft = JsonNode.Parse(baseJson)!.AsObject();
        var draftPair = withDraft["groups"]!.AsArray()[0]!["pairs"]!.AsArray()[0]!.DeepClone().AsObject();
        draftPair["id"] = "pair-draft-sample";
        draftPair["legacyKey"] = null;
        draftPair["status"] = "draft";
        draftPair["words"]!.AsArray()[0]!["text"] = "dip";
        draftPair["words"]!.AsArray()[0]!["ipa"] = "dɪp";
        draftPair["words"]!.AsArray()[0]!["phones"] = new JsonArray("d", "ɪ", "p");
        draftPair["words"]!.AsArray()[1]!["text"] = "deep";
        draftPair["words"]!.AsArray()[1]!["ipa"] = "diːp";
        draftPair["words"]!.AsArray()[1]!["phones"] = new JsonArray("d", "iː", "p");
        withDraft["groups"]!.AsArray()[0]!["pairs"]!.AsArray().Add(draftPair);
        var loaded = ContrastBank.LoadJson(withDraft.ToJsonString());
        Assert(loaded.FindPair("pair-draft-sample") == null && loaded.DraftPairCount == 1, "Draft entry leaked into default bank");
    }

    static void TestLegacyTaskKeysAndSwapInvariance()
    {
        var bank = ContrastBank.Default;
        int legacyCount = 0;
        foreach (var g in bank.Groups)
        {
            foreach (var p in g.Pairs)
            {
                if (string.IsNullOrEmpty(p.LegacyKey)) continue;
                legacyCount++;
                var key = ContrastBank.CanonicalTaskKey(p, "blind");
                Assert(key == p.LegacyKey, $"Legacy key mismatch for {p.Id}");
                Assert(PronunciationLab.TaskKey(key) == PronunciationLab.TaskKey(p.Words[0].Text + "|" + p.Words[1].Text),
                    $"SHA256 task fingerprint changed for legacy pair {p.Id}");
            }
        }
        Assert(legacyCount == 32, $"Expected 32 legacy pairs, got {legacyCount}");
    }

    static void TestLegacyHistoryCompatibility()
    {
        var bank = ContrastBank.Default;
        var temp = Path.Combine(Path.GetTempPath(), "tc_hist_" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temp);
        try
        {
            // 1. Legacy 5-field file with normal, swapped, and missing entries
            var legacyFile = Path.Combine(temp, "legacy.json");
            var legacyJson = """
            [
              {"Time":"2026-12-20T10:00:00+08:00","Left":"sheep","Right":"ship","Answer":0,"Choice":1},
              {"Time":"2026-12-20T09:50:00+08:00","Left":"bed","Right":"bad","Answer":1,"Choice":0},
              {"Time":"2026-12-20T09:40:00+08:00","Left":"ghost","Right":"toast","Answer":0,"Choice":1}
            ]
            """;
            File.WriteAllText(legacyFile, legacyJson);
            var history = new LabHistory(legacyFile);
            Assert(history.Error == null && history.Items.Count == 3, "Legacy listening.json failed to load");
            Assert(history.Items[0].EffectiveLang == "unknown", "Legacy entry without Lang must resolve to unknown");

            var swappedResolved = LabHistory.Resolve(history.Items[0], bank);
            Assert(swappedResolved.MatchKind == LegacyMatchKind.Swapped && swappedResolved.Pair?.Id == "pair-ship-sheep",
                "Swapped legacy entry failed to resolve");
            Assert(swappedResolved.CanonicalAnswer == 1 && swappedResolved.CanonicalChoice == 0 && !swappedResolved.Correct,
                "Swapped legacy entry answer/choice inversion failed");

            var missingResolved = LabHistory.Resolve(history.Items[2], bank);
            Assert(missingResolved.MatchKind == LegacyMatchKind.Missing && missingResolved.Pair == null,
                "Removed/unknown pair must remain unmatched readable history");

            var mistakes = history.Mistakes(bank, "en-US");
            Assert(mistakes.Count == 2 && mistakes.Any(m => m.PairId == "pair-ship-sheep") && mistakes.Any(m => m.PairId == "pair-bed-bad"),
                "Legacy mistakes resolution failed");

            // Answering ship|sheep correctly must clear the swapped legacy mistake!
            history.Append(new PairAttempt(DateTimeOffset.Now, "ship", "sheep", 1, 1, "pair-ship-sheep", "vowel-kit-fleece", "blind", "en-US"));
            var afterFix = history.Mistakes(bank, "en-US");
            Assert(afterFix.Count == 1 && afterFix[0].PairId == "pair-bed-bad", "Correcting swapped legacy mistake failed to clear it");

            // 2. Corrupted JSON preserves original file untouched!
            var corruptFile = Path.Combine(temp, "corrupt.json");
            const string broken = "{not valid json";
            File.WriteAllText(corruptFile, broken);
            var badHist = new LabHistory(corruptFile);
            Assert(badHist.Error != null, "Corrupt JSON should report error");
            badHist.Append(new PairAttempt(DateTimeOffset.Now, "ship", "sheep", 0, 0));
            Assert(File.ReadAllText(corruptFile) == broken, "Corrupt file was overwritten!");
            Assert(badHist.Items.Count == 1, "In-memory append should still succeed when file is corrupt");

            // 3. Unknown future object schema preserves original file untouched!
            var futureFile = Path.Combine(temp, "future.json");
            const string futureContent = "{\"schemaVersion\":99,\"items\":[]}";
            File.WriteAllText(futureFile, futureContent);
            var futureHist = new LabHistory(futureFile);
            Assert(futureHist.Error != null, "Unknown schema file should report error");
            futureHist.Append(new PairAttempt(DateTimeOffset.Now, "ship", "sheep", 0, 0));
            Assert(File.ReadAllText(futureFile) == futureContent, "Unknown schema file was overwritten!");

            // 4. Ambiguous match (two groups with same non-legacy words) does not force-match
            var ambigJson = """
            {
              "schemaVersion": 1,
              "contentVersion": "test",
              "groups": [
                {
                  "id": "g1", "category": "vowel", "subcategory": "minimal-pair", "titleZh": "A", "displayOrder": 1,
                  "contrast": ["kit", "fleece"], "labels": ["ɪ", "iː"], "locales": ["en-US"], "tipsZh": ["t1", "t2"],
                  "pairs": [{
                    "id": "p1", "type": "minimal", "position": "medial", "locales": ["en-US"],
                    "words": [
                      {"text": "dip", "ipa": "dɪp", "meaningZh": "蘸", "phones": ["d","ɪ","p"]},
                      {"text": "deep", "ipa": "diːp", "meaningZh": "深", "phones": ["d","iː","p"]}
                    ],
                    "source": "test", "status": "verified"
                  }]
                },
                {
                  "id": "g2", "category": "vowel", "subcategory": "minimal-pair", "titleZh": "B", "displayOrder": 2,
                  "contrast": ["kit", "fleece"], "labels": ["ɪ", "iː"], "locales": ["en-US"], "tipsZh": ["t1", "t2"],
                  "pairs": [{
                    "id": "p2", "type": "minimal", "position": "medial", "locales": ["en-US"],
                    "words": [
                      {"text": "dip", "ipa": "dɪp", "meaningZh": "蘸", "phones": ["d","ɪ","p"]},
                      {"text": "deep", "ipa": "diːp", "meaningZh": "深", "phones": ["d","iː","p"]}
                    ],
                    "source": "test", "status": "verified"
                  }]
                }
              ]
            }
            """;
            var ambigBank = ContrastBank.LoadJson(ambigJson);
            var ambigMatch = ambigBank.FindByLegacyWords("dip", "deep");
            Assert(ambigMatch.Kind == LegacyMatchKind.Ambiguous && ambigMatch.Pair == null, "Ambiguous match should not force-bind");
        }
        finally
        {
            Directory.Delete(temp, true);
        }
    }
}
#endif
