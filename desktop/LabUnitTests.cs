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
        Run("QuizStateMachineAndLateCallbackGuard", TestQuizStateMachine);
        Run("AbxContextKeysAndMultiModeMistakes", TestAbxContextAndMistakes);
        Run("GroupFilterSearchAndMultiGroupSoundLinks", TestGroupFilterAndSoundLinks);
        Run("FullBatchCCoverageAndSpecialDrills", TestBatchCCoverageAndSpecialDrills);
        Run("LongTextSegmentationPreservesOffsets", TestLongTextSegmentation);
        Run("CoachListeningThresholdAndConfusionDirection", TestCoachListeningDiagnosis);
        Run("CoachSpeakingThresholdNoZeroFillAndOffline", TestCoachSpeakingDiagnosis);
        Run("CoachDeferSkipAndMaterialSyncCheck", TestCoachDeferAndMaterialSync);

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
        draftPair["frames"] = new JsonArray();
        draftPair["status"] = "draft";
        draftPair["words"]!.AsArray()[0]!["text"] = "pip";
        draftPair["words"]!.AsArray()[0]!["ipa"] = "pɪp";
        draftPair["words"]!.AsArray()[0]!["phones"] = new JsonArray("p", "ɪ", "p");
        draftPair["words"]!.AsArray()[1]!["text"] = "peep";
        draftPair["words"]!.AsArray()[1]!["ipa"] = "piːp";
        draftPair["words"]!.AsArray()[1]!["phones"] = new JsonArray("p", "iː", "p");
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

    static void TestQuizStateMachine()
    {
        var q = new PairQuizState();
        // Start blind question with left/right swapped; answer in UI slot 1 -> canonical side 0
        q.StartQuestion(PairMode.Blind, swap: true, answerSlot: 1);
        Assert(q.Phase == QuizPhase.Idle, "Initial quiz phase should be Idle");
        Assert(!q.TryGrade(1, out _, out _, out _), "Grading before playback must be rejected");

        int s1 = q.BeginPlayback();
        Assert(q.Phase == QuizPhase.Playing, "Phase should be Playing");
        Assert(!q.TryGrade(1, out _, out _, out _), "Grading during playback must be rejected");

        // Switching/canceling invalidates old session; late callback must be ignored!
        q.InvalidateSession();
        Assert(q.Phase == QuizPhase.Canceled, "Invalidated playback should be Canceled");
        Assert(!q.MarkHeard(s1), "Stale playback callback must not mark heard");

        int s2 = q.BeginPlayback();
        Assert(q.MarkHeard(s2) && q.Phase == QuizPhase.Ready, "Current playback should mark Ready");
        Assert(q.TryGrade(1, out int canonAns, out int canonChoice, out bool ok), "First grade should succeed");
        Assert(ok && canonAns == 0 && canonChoice == 0 && q.Attempts == 1 && q.Correct == 1, "Swapped canonical grading failed");
        Assert(!q.TryGrade(1, out _, out _, out _), "Double grading must be rejected");
        Assert(!q.TryGrade(0, out _, out _, out _), "Second grading with other choice must be rejected");
        Assert(q.Attempts == 1 && q.Correct == 1, "Attempts changed after rejected double grade");

        // Replay after answering must not unlock grading
        int s3 = q.BeginPlayback();
        Assert(!q.MarkHeard(s3) && q.Phase == QuizPhase.Answered, "Replay after answer must remain Answered");
    }

    static void TestAbxContextAndMistakes()
    {
        var bank = ContrastBank.Default;
        Assert(bank.Groups.Count >= 12 && bank.VerifiedPairCount >= 48, "Batch B minimum 12 groups / 48 pairs not met");
        foreach (var gid in new[] { "cons-theta-f", "cons-eth-d", "cons-v-f", "cons-n-l" })
        {
            var g = bank.FindGroup(gid) ?? throw new Exception("Missing group " + gid);
            Assert(g.Pairs.Length >= 4, $"{gid} must have >= 4 pairs");
            Assert(g.Pairs.Any(p => (p.Frames?.Length ?? 0) > 0), $"{gid} must have sentence frames");
        }

        var pair = bank.FindPair("pair-three-free")!.Value.Pair;
        var frame = PairQuizState.PickFrame(pair, "en-US")!;
        var keyBlind = ContrastBank.CanonicalTaskKey(pair, "blind");
        var keyAbx = ContrastBank.CanonicalTaskKey(pair, "abx");
        var keyCtx = ContrastBank.CanonicalTaskKey(pair, "context", frame.Id);
        Assert(keyBlind != keyAbx && keyAbx != keyCtx && keyCtx.Contains(frame.Id), "Mode/frame task keys must be distinct and stable");
        Assert(PairQuizState.FillSentence(frame, "three") == "We still have three tickets for tonight.", "Context sentence fill failed");

        var temp = Path.Combine(Path.GetTempPath(), "tc_b_hist_" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temp);
        try
        {
            var file = Path.Combine(temp, "listening.json");
            var hist = new LabHistory(file);
            hist.Append(new PairAttempt(DateTimeOffset.Now, "three", "free", 0, 1, pair.Id, "cons-theta-f", "abx", "en-US", AudioBasis: "same-tts-basic"));
            hist.Append(new PairAttempt(DateTimeOffset.Now, "three", "free", 1, 0, pair.Id, "cons-theta-f", "context", "en-US", FrameId: frame.Id));
            // Reload from disk to verify restart durability
            var reloaded = new LabHistory(file);
            Assert(reloaded.Error == null && reloaded.Items.Count == 2, "Multi-mode reload failed");
            Assert(reloaded.Items.Any(i => i.EffectiveMode == "abx" && i.AudioBasis == "same-tts-basic"), "ABX audioBasis lost on reload");
            Assert(reloaded.Items.Any(i => i.EffectiveMode == "context" && i.FrameId == frame.Id), "Context frameId lost on reload");
            var mistakes = reloaded.Mistakes(bank, "en-US");
            Assert(mistakes.Count == 2, $"Expected 2 distinct mode mistakes, got {mistakes.Count}");
            // Fixing ABX must leave Context mistake intact
            reloaded.Append(new PairAttempt(DateTimeOffset.Now, "three", "free", 0, 0, pair.Id, "cons-theta-f", "abx", "en-US", AudioBasis: "same-tts-basic"));
            var rem = reloaded.Mistakes(bank, "en-US");
            Assert(rem.Count == 1 && rem[0].Mode == "context" && rem[0].FrameId == frame.Id, "Mode-scoped mistake clearing failed");
        }
        finally
        {
            Directory.Delete(temp, true);
        }
    }

    static void TestGroupFilterAndSoundLinks()
    {
        var bank = ContrastBank.Default;
        var vowels = PairQuizState.FilterGroups(bank, "vowel", "");
        var consonants = PairQuizState.FilterGroups(bank, "consonant", "");
        Assert(vowels.All(g => g.Category == "vowel") && vowels.Count >= 3, "Vowel filter failed");
        Assert(consonants.All(g => g.Category == "consonant") && consonants.Count >= 9, "Consonant filter failed");
        var byWord = PairQuizState.FilterGroups(bank, "all", "lather");
        Assert(byWord.Count == 1 && byWord[0].Id == "cons-eth-d", "Word search filter failed");
        // /f/ now participates in BOTH /θ-f/ and /v-f/!
        var fLinks = bank.GroupsForSound("f");
        Assert(fLinks.Count >= 2 && fLinks.Any(l => l.Group.Id == "cons-theta-f") && fLinks.Any(l => l.Group.Id == "cons-v-f"),
            "Multi-group sound mapping for /f/ failed");
    }

    static void TestBatchCCoverageAndSpecialDrills()
    {
        var bank = ContrastBank.Default;
        Assert(bank.Groups.Count is >= 30 and <= 40, $"Expected 30-40 groups, got {bank.Groups.Count}");
        Assert(bank.VerifiedPairCount is >= 400 and <= 600, $"Expected 400-600 verified pairs, got {bank.VerifiedPairCount}");
        Assert(bank.DraftPairCount == 0, "Default bank must contain 0 unverified draft pairs");
        foreach (var gid in new[] {
            "special-final-consonant", "special-clusters", "special-dark-l",
            "special-epenthesis", "special-ed-ending", "special-s-ending", "special-word-stress" })
        {
            var g = bank.FindGroup(gid) ?? throw new Exception("Missing special drill: " + gid);
            Assert(g.Category == "special" && g.Pairs.Length >= 10, $"Special drill {gid} incomplete");
        }
        var stressGroup = bank.FindGroup("special-word-stress")!;
        Assert(stressGroup.Pairs.All(p => p.Type == "word-stress" && !string.IsNullOrWhiteSpace(p.Words[0].SpokenText) && p.Words[0].AudioText != p.Words[1].AudioText),
            "Word-stress drill must supply distinct spokenText carriers");

        var specialOnly = PairQuizState.FilterGroups(bank, "special", "");
        Assert(specialOnly.Count == 7, $"Expected 7 special groups, got {specialOnly.Count}");
    }

    static void TestLongTextSegmentation()
    {
        // Long multi-clause text (> 45 words) must split cleanly without silent truncation and preserve offsets
        string longText = "When the distributed service restarts under heavy traffic, every client waits briefly before retrying, "
            + "because immediate retries can overload the gateway, and careful backoff keeps latency predictable across all regions. "
            + "Finally, operators inspect the metrics carefully before promoting the release.";
        var segs = PronunciationLab.SegmentLongText(longText, "译文");
        Assert(segs.Count >= 2, $"Expected >= 2 segments, got {segs.Count}");
        foreach (var seg in segs)
        {
            Assert(seg.Text.Length <= 540, "Segment exceeded char limit");
            Assert(seg.Text.Split(' ', StringSplitOptions.RemoveEmptyEntries).Length <= 32, "Segment exceeded word limit");
            Assert(longText.Substring(seg.SourceOffset, seg.SourceLength) == seg.Text,
                $"Segment offset mismatch: '{longText.Substring(seg.SourceOffset, seg.SourceLength)}' != '{seg.Text}'");
        }
        // Ensure final word "release." was NOT silently truncated!
        Assert(segs[^1].Text.Contains("release."), "Tail of long text was silently truncated");
    }

    static void TestCoachListeningDiagnosis()
    {
        var bank = ContrastBank.Default;
        var now = DateTimeOffset.Now;
        var coach = new LabCoach("", new CoachConfig());
        var g = bank.FindGroup("vowel-kit-fleece")!;
        var p = g.Pairs;

        // 5 items (< 6 threshold) -> MUST report insufficient sample, 0 recommendations!
        var five = new List<PairAttempt>();
        for (int i = 0; i < 5; i++)
            five.Add(new PairAttempt(now.AddDays(-1).AddMinutes(i), p[i].Words[0].Text, p[i].Words[1].Text, 1, 0, p[i].Id, g.Id, "blind", "en-US"));
        var diag5 = coach.AnalyzeListening(five, bank, "en-US", now);
        Assert(diag5.Recommendations.Count == 0 && diag5.StatusNoteZh.Contains("样本不足"), "5 items must not output diagnosis");

        // 6 distinct items, 4 wrong on first attempt (all heard side 1 /iː/, chose side 0 /ɪ/), PLUS retries that succeed later!
        var six = new List<PairAttempt>(five);
        six.Add(new PairAttempt(now.AddDays(-1).AddMinutes(10), p[5].Words[0].Text, p[5].Words[1].Text, 0, 0, p[5].Id, g.Id, "blind", "en-US"));
        // Later retries on same items must NOT erase first-attempt errors!
        for (int i = 0; i < 5; i++)
            six.Add(new PairAttempt(now.AddHours(-2).AddMinutes(i), p[i].Words[0].Text, p[i].Words[1].Text, 1, 1, p[i].Id, g.Id, "blind", "en-US"));
        // Add 1 legacy unknown-lang entry and 1 en-GB entry and 1 stale 20-day-old entry — all isolated!
        six.Add(new PairAttempt(now.AddDays(-2), p[0].Words[0].Text, p[0].Words[1].Text, 0, 1));
        six.Add(new PairAttempt(now.AddDays(-2), p[0].Words[0].Text, p[0].Words[1].Text, 0, 1, p[0].Id, g.Id, "blind", "en-GB"));
        six.Add(new PairAttempt(now.AddDays(-20), p[6].Words[0].Text, p[6].Words[1].Text, 0, 1, p[6].Id, g.Id, "blind", "en-US"));

        var diag6 = coach.AnalyzeListening(six, bank, "en-US", now);
        Assert(diag6.Recommendations.Count == 1, $"Expected 1 recommendation, got {diag6.Recommendations.Count}");
        Assert(diag6.LegacyUnknownAccentCount == 1, "Legacy unknown-lang entry should be counted separately");
        var rec = diag6.Recommendations[0];
        Assert(rec.DistinctItems == 6 && rec.FirstAttemptErrors == 5 && rec.Side1As0Errors == 5 && rec.Side0As1Errors == 0,
            "First-attempt confusion counts incorrect");
        Assert(rec.DirectionZh.Contains("/iː/") && rec.DirectionZh.Contains("/ɪ/"), "Confusion direction missing");

        // en-GB must NOT inherit en-US diagnosis
        var diagGb = coach.AnalyzeListening(six, bank, "en-GB", now);
        Assert(diagGb.Recommendations.Count == 0, "en-GB leaked en-US listening recommendation");
    }

    static void TestCoachSpeakingDiagnosis()
    {
        var bank = ContrastBank.Default;
        var now = DateTimeOffset.Now;
        var coach = new LabCoach("", new CoachConfig());

        // Offline user with 0 cloud scores -> clean offline status, no diagnosis
        var emptyDiag = coach.AnalyzeSpeaking([], bank, "en-US", now);
        Assert(!emptyDiag.HasAnyCloudScores && emptyDiag.Recommendations.Count == 0 && emptyDiag.StatusNoteZh.Contains("离线"),
            "Empty speaking profile should show offline mode");

        // 3 recordings on ONLY 1 word ("leave") -> < 2 distinct words -> insufficient sample!
        var singleWord = new List<Take>
        {
            new(now.AddDays(-3), "I need to leave early.", "en-US", 72, 70, 80, 100, [new("leave", "i", 62)]),
            new(now.AddDays(-2), "leave", "en-US", 70, 68, 80, 100, [new("leave", "i", 64)]),
            new(now.AddDays(-1), "leave", "en-US", 74, 72, 80, 100, [new("leave", "i", 66)]),
        };
        var diag1Word = coach.AnalyzeSpeaking(singleWord, bank, "en-US", now);
        Assert(diag1Word.Recommendations.Count == 0 && diag1Word.StatusNoteZh.Contains("样本不足"),
            "Single-word takes must not trigger speaking diagnosis");

        // Add 2nd distinct word ("meet") AND a NaN missing-score entry (must NEVER be counted as 0!)
        var multiWord = new List<Take>(singleWord)
        {
            new(now.AddDays(-1), "I can meet you.", "en-US", 75, 74, 85, 100, [new("meet", "i", 68), new("can", "k", double.NaN)])
        };
        var diagMulti = coach.AnalyzeSpeaking(multiWord, bank, "en-US", now);
        Assert(diagMulti.Recommendations.Count == 1, $"Expected 1 speaking rec, got {diagMulti.Recommendations.Count}");
        var srec = diagMulti.Recommendations[0];
        Assert(srec.SoundId == "fleece" && srec.TeachingIpa == "iː" && srec.ValidRecordingCount == 4 && srec.DistinctWords.Length == 2,
            "Speaking recommendation metrics mismatch");
        Assert(srec.EvidenceZh.Contains("无法单独断定具体混淆对象"), "Must include non-overclaiming boundary");
        Assert(srec.ContextSentence != null && srec.ContextSentence.Contains(' '), "Missing context sentence for return loop");

        // Verify NaN/missing score did NOT produce a fake 0-score recommendation for /k/
        Assert(!diagMulti.Recommendations.Any(r => r.SoundId == "k"), "Missing score was treated as zero!");
    }

    static void TestCoachDeferAndMaterialSync()
    {
        var temp = Path.Combine(Path.GetTempPath(), "tc_coach_" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temp);
        try
        {
            var path = Path.Combine(temp, "coach.json");
            var now = DateTimeOffset.Now;
            var coach = new LabCoach(path);
            coach.Defer("coach:listen:en-US:vowel-kit-fleece:blind", now, hours: 24);
            var reloaded = new LabCoach(path);
            Assert(reloaded.IsDeferred("coach:listen:en-US:vowel-kit-fleece:blind", now.AddHours(1)), "Defer did not persist");
            Assert(!reloaded.IsDeferred("coach:listen:en-US:vowel-kit-fleece:blind", now.AddHours(25)), "Defer did not expire");

            var origin = new OriginSession("I need to leave early.", "", "en-US", MaterialId: 42, MaterialKind: "sentence", MaterialVersion: 2);
            var okNode = JsonNode.Parse("{\"id\":42,\"current_version\":2,\"source_text\":\"I need to leave early.\",\"direction\":\"en2zh\",\"versions\":[{\"content\":\"我得早点走\"}]}")!;
            Assert(LabCoach.CheckMaterialStatus(origin, okNode).Status == MaterialSyncStatus.Ok, "Material ok check failed");

            var updatedNode = JsonNode.Parse("{\"id\":42,\"current_version\":3,\"source_text\":\"I need to leave very early.\",\"direction\":\"en2zh\",\"versions\":[{\"content\":\"我得非常早走\"}]}")!;
            var upd = LabCoach.CheckMaterialStatus(origin, updatedNode);
            Assert(upd.Status == MaterialSyncStatus.Updated && upd.MessageZh!.Contains("第 3 版"), "Material update detection failed");

            var del = LabCoach.CheckMaterialStatus(origin, null);
            Assert(del.Status == MaterialSyncStatus.Deleted && del.MessageZh!.Contains("已被删除"), "Material deletion detection failed");
        }
        finally
        {
            Directory.Delete(temp, true);
        }
    }
}
#endif
