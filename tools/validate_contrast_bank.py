"""Offline validator for desktop/Data/phoneme-aliases.json and contrast-bank.json."""
from __future__ import annotations

import json
from pathlib import Path
import sys

from translatecraft.pronunciation import _dictionary

ROOT = Path(__file__).resolve().parent.parent
ALIASES_PATH = ROOT / "desktop" / "Data" / "phoneme-aliases.json"
BANK_PATH = ROOT / "desktop" / "Data" / "contrast-bank.json"

ALLOWED_CATEGORIES = {"vowel", "consonant", "special"}
ALLOWED_TYPES = {"minimal", "near-minimal", "epenthesis", "word-stress", "inflection", "contextual"}
ALLOWED_LOCALES = {"en-US", "en-GB"}

_ARPABET_TO_CANON = {
    "IH": "kit", "IY": "fleece", "EH": "dress", "AE": "trap",
    "UH": "foot", "UW": "goose", "AA": "palm", "AO": "thought",
    "AH1": "strut", "AH2": "strut", "AH0": "schwa",
    "ER1": "nurse_r", "ER2": "nurse_r", "ER0": "schwa_r",
    "EY": "face", "AY": "price", "OY": "choice", "OW": "goat_us", "AW": "mouth",
    "P": "p", "B": "b", "T": "t", "D": "d", "K": "k", "G": "g",
    "F": "f", "V": "v", "TH": "theta", "DH": "eth",
    "S": "s", "Z": "z", "SH": "esh", "ZH": "ezh", "HH": "h",
    "CH": "ch", "JH": "jh", "M": "m", "N": "n", "NG": "ng",
    "L": "l", "R": "r", "Y": "j", "W": "w",
}


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def build_alias_lookup(aliases_data: dict) -> tuple[dict[str, dict], dict[str, dict[str, str]]]:
    by_id: dict[str, dict] = {}
    by_locale: dict[str, dict[str, str]] = {}
    for entry in aliases_data.get("phonemes", []):
        pid = entry["id"]
        by_id[pid] = entry
        for scope, values in entry.get("aliases", {}).items():
            table = by_locale.setdefault(scope, {})
            for sym in values:
                table.setdefault(sym, pid)
        by_locale.setdefault("all", {}).setdefault(entry["teachingIpa"], pid)
    return by_id, by_locale


def canonical_phone(symbol: str, locale: str, by_locale: dict[str, dict[str, str]]) -> str:
    clean = symbol.strip().strip("/[]")
    if clean in by_locale.get(locale, {}):
        return by_locale[locale][clean]
    if clean in by_locale.get("all", {}):
        return by_locale["all"][clean]
    return clean


def arpabet_to_canonical(cmu_reading: str) -> tuple[list[str], list[int]]:
    phones: list[str] = []
    stress: list[int] = []
    for tok in cmu_reading.split():
        if tok[-1].isdigit():
            stress.append(int(tok[-1]))
            base = tok[:-1]
            canon = _ARPABET_TO_CANON.get(tok) or _ARPABET_TO_CANON.get(base, base)
        else:
            canon = _ARPABET_TO_CANON.get(tok, tok)
        phones.append(canon)
    return phones, stress


def validate_bank(aliases_data: dict, bank_data: dict, *, check_cmu: bool = True) -> tuple[list[str], dict]:
    errors: list[str] = []
    if aliases_data.get("schemaVersion") != 1:
        errors.append(f"Unsupported phoneme-aliases schemaVersion: {aliases_data.get('schemaVersion')}")
    if bank_data.get("schemaVersion") != 1:
        errors.append(f"Unsupported contrast-bank schemaVersion: {bank_data.get('schemaVersion')}")
    if not bank_data.get("contentVersion"):
        errors.append("Missing contentVersion in contrast-bank.json")

    by_id, by_locale = build_alias_lookup(aliases_data)
    cmudict = _dictionary() if check_cmu else {}

    group_ids: set[str] = set()
    pair_ids: set[str] = set()
    frame_ids: set[str] = set()
    legacy_keys: set[str] = set()

    stats = {
        "contentVersion": bank_data.get("contentVersion"),
        "groups": 0,
        "verified_pairs": 0,
        "draft_pairs": 0,
        "frames": 0,
        "by_category": {},
        "group_summary": [],
    }

    for group in bank_data.get("groups", []):
        gid = group.get("id", "")
        if not gid:
            errors.append("Group missing id")
        elif gid in group_ids:
            errors.append(f"Duplicate group id: {gid}")
        group_ids.add(gid)

        cat = group.get("category")
        if cat not in ALLOWED_CATEGORIES:
            errors.append(f"{gid}: invalid category {cat!r}")
        contrast = group.get("contrast", [])
        if not isinstance(contrast, list) or len(contrast) != 2:
            errors.append(f"{gid}: contrast must have 2 items")
        elif cat != "special":
            for cid in contrast:
                if cid not in by_id:
                    errors.append(f"{gid}: unknown phoneme id {cid!r}")

        labels = group.get("labels", [])
        tips = group.get("tipsZh", [])
        locales = group.get("locales", [])
        if len(labels) != 2 or any(not str(x).strip() for x in labels):
            errors.append(f"{gid}: labels must contain 2 non-empty items")
        if len(tips) != 2 or any(not str(x).strip() for x in tips):
            errors.append(f"{gid}: tipsZh must contain 2 non-empty items")
        if not locales or any(loc not in ALLOWED_LOCALES for loc in locales):
            errors.append(f"{gid}: invalid locales {locales!r}")

        seen_word_pairs: set[tuple[str, str]] = set()
        g_verified = 0
        g_draft = 0
        g_frames = 0

        for pair in group.get("pairs", []):
            pid = pair.get("id", "")
            if not pid:
                errors.append(f"{gid}: pair missing id")
            elif pid in pair_ids:
                errors.append(f"Duplicate pair id: {pid}")
            pair_ids.add(pid)

            lkey = pair.get("legacyKey")
            if lkey:
                if lkey in legacy_keys:
                    errors.append(f"Duplicate legacyKey: {lkey}")
                legacy_keys.add(lkey)

            ptype = pair.get("type")
            if ptype not in ALLOWED_TYPES:
                errors.append(f"{pid}: invalid type {ptype!r}")
            status = pair.get("status")
            if status not in ("verified", "draft"):
                errors.append(f"{pid}: invalid status {status!r}")
            elif status == "verified":
                g_verified += 1
            else:
                g_draft += 1

            plocales = pair.get("locales", [])
            if not plocales or any(loc not in ALLOWED_LOCALES for loc in plocales):
                errors.append(f"{pid}: invalid locales {plocales!r}")
            disabled = pair.get("disabledLocales") or []
            if any(loc not in ALLOWED_LOCALES for loc in disabled):
                errors.append(f"{pid}: invalid disabledLocales {disabled!r}")

            words = pair.get("words", [])
            if len(words) != 2:
                errors.append(f"{pid}: must have exactly 2 words")
                continue

            w0, w1 = words[0], words[1]
            t0, t1 = w0.get("text", "").strip(), w1.get("text", "").strip()
            if not t0 or not t1:
                errors.append(f"{pid}: empty word text")
            elif ptype != "word-stress" and t0.lower() == t1.lower():
                errors.append(f"{pid}: identical spelling on both sides: {t0}")

            unordered = tuple(sorted((t0.lower(), t1.lower())))
            if unordered in seen_word_pairs:
                errors.append(f"{gid}/{pid}: duplicate or reverse-duplicate pair ({t0}/{t1})")
            seen_word_pairs.add(unordered)

            primary_locale = plocales[0] if plocales else "en-US"
            canon_seqs: list[list[str]] = []
            for side_idx, w in enumerate(words):
                if not w.get("ipa") or not w.get("meaningZh") or not w.get("phones"):
                    errors.append(f"{pid}[{side_idx}]: missing ipa, meaningZh, or phones")
                phones = [canonical_phone(p, primary_locale, by_locale) for p in w.get("phones", [])]
                canon_seqs.append(phones)

                cmu = w.get("cmu")
                if check_cmu and cmu:
                    cmu_word = (w.get("cmuWord") or w["text"]).strip().lower()
                    raw_entry = cmudict.get(cmu_word)
                    if raw_entry is None:
                        errors.append(f"{pid}[{side_idx}]: word {cmu_word!r} not found in offline CMUdict")
                    else:
                        valid_readings = raw_entry.split("\t")
                        if cmu not in valid_readings:
                            errors.append(
                                f"{pid}[{side_idx}]: cmu {cmu!r} for {cmu_word!r} not in CMUdict readings {valid_readings}"
                            )
                        else:
                            cmu_canon, cmu_stress = arpabet_to_canonical(cmu)
                            if cmu_canon != phones:
                                errors.append(
                                    f"{pid}[{side_idx}]: phones {phones} disagree with CMUdict {cmu_canon} for {cmu_word!r}"
                                )
                            declared_stress = w.get("stress")
                            if declared_stress is not None and declared_stress != cmu_stress:
                                errors.append(
                                    f"{pid}[{side_idx}]: stress {declared_stress} disagrees with CMUdict {cmu_stress} for {cmu_word!r}"
                                )

            if ptype == "minimal" and cat != "special" and len(contrast) == 2:
                s0, s1 = canon_seqs
                if len(s0) != len(s1):
                    errors.append(f"{pid}: minimal pair phone length mismatch ({len(s0)} vs {len(s1)})")
                else:
                    diffs = [i for i, (a, b) in enumerate(zip(s0, s1)) if a != b]
                    if len(diffs) != 1:
                        errors.append(f"{pid}: minimal pair must differ at exactly 1 phoneme, found {len(diffs)}: {s0} vs {s1}")
                    else:
                        idx = diffs[0]
                        if (s0[idx], s1[idx]) != (contrast[0], contrast[1]):
                            errors.append(
                                f"{pid}: differing phonemes ({s0[idx]}, {s1[idx]}) != group contrast ({contrast[0]}, {contrast[1]})"
                            )
                st0, st1 = w0.get("stress"), w1.get("stress")
                if st0 and st1 and st0 != st1:
                    errors.append(f"{pid}: minimal pair stress mismatch ({st0} vs {st1})")

            for frame in pair.get("frames") or []:
                fid = frame.get("id", "")
                if not fid:
                    errors.append(f"{pid}: frame missing id")
                elif fid in frame_ids:
                    errors.append(f"Duplicate frame id: {fid}")
                frame_ids.add(fid)
                sent = frame.get("sentence", "")
                if sent.count("___") != 1:
                    errors.append(f"{pid}/{fid}: sentence must contain exactly one '___' slot")
                zh = frame.get("meaningZh", [])
                if not isinstance(zh, list) or len(zh) != 2 or any(not str(x).strip() for x in zh):
                    errors.append(f"{pid}/{fid}: frame meaningZh must have 2 non-empty strings")
                g_frames += 1

        stats["groups"] += 1
        stats["verified_pairs"] += g_verified
        stats["draft_pairs"] += g_draft
        stats["frames"] += g_frames
        stats["by_category"][cat] = stats["by_category"].get(cat, 0) + 1
        stats["group_summary"].append({
            "id": gid,
            "category": cat,
            "labels": "/".join(labels),
            "verified": g_verified,
            "draft": g_draft,
            "frames": g_frames,
            "locales": locales,
        })

    return errors, stats


def main() -> int:
    aliases_data = load_json(ALIASES_PATH)
    bank_data = load_json(BANK_PATH)
    errors, stats = validate_bank(aliases_data, bank_data, check_cmu=True)
    if errors:
        print(f"VALIDATION FAILED ({len(errors)} errors):", file=sys.stderr)
        for err in errors[:30]:
            print("  -", err, file=sys.stderr)
        return 1
    print(
        f"OK · contentVersion={stats['contentVersion']} · groups={stats['groups']} "
        f"· verified_pairs={stats['verified_pairs']} · draft_pairs={stats['draft_pairs']} "
        f"· frames={stats['frames']}"
    )
    for row in stats["group_summary"]:
        print(
            f"  {row['id']:28} {row['category']:10} /{row['labels']}/  "
            f"verified={row['verified']:2}  draft={row['draft']:2}  frames={row['frames']:2}  "
            f"locales={','.join(row['locales'])}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
