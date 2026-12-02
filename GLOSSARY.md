# TranslateCraft

A desktop bilingual translation instrument for software developers, bridging rapid everyday reading comprehension and nuanced cross-language technical writing.

## Surfaces & Capture

**Ghost HUD**:
The transient floating overlay summoned at the cursor for immediate translation without leaving the active application.
_Avoid_: Popup window, mini window, tooltip

**Workbench**:
The dedicated parallel-sheet workspace for side-by-side drafting, full document review, **Term Lock** curation, and **Translation Record** management.
_Avoid_: Web page, dashboard, admin panel, studio

**Bilingual Overlay**:
In-page parallel translations injected beneath readable webpage paragraphs inside the browser while preserving surrounding layout, links, and code blocks.
_Avoid_: Page rewrite, DOM replacement

**Selection Capture**:
The act of acquiring highlighted text directly from the user's active window upon hotkey invocation without requiring a manual copy step or disturbing clipboard contents.
_Avoid_: Screen scraping, clipboard polling

## Translation Modes & Artifacts

**Gear 1**:
The default instant translation mode that produces a single faithful target text (plus **Identifier Suggestion** candidates for brief technical concepts).
_Avoid_: Fast mode, basic mode, draft mode

**Gear 2**:
The deliberate editorial mode that produces three distinct **Register Folio** variants alongside a **Wording Note** for high-stakes communication.
_Avoid_: Pro mode, polish mode, slow mode

**Register Folio**:
One of the three tone-specific translation variants produced in **Gear 2** (such as concise technical review, polite collaboration, or idiomatic native phrasing).
_Avoid_: Option, candidate card, alternative

**Wording Note**:
A brief bilingual commentary accompanying **Gear 2** output that explains lexical trade-offs and register nuances across the **Register Folio** set.
_Avoid_: Explanation, footnote, summary

**Identifier Suggestion**:
Code-ready naming candidates (`camelCase`, `snake_case`, `PascalCase`) offered in **Gear 1** when the source text is a concise Chinese technical concept rather than a full sentence.
_Avoid_: Variable translation, code hint

**Term Lock**:
The user-curated vocabulary ruleset of mandatory source-to-target mappings and protected proper nouns enforced across both **Gear 1** and **Gear 2**.
_Avoid_: Glossary (reserved for this domain document), dictionary, word list

**Code Fence Shield**:
The structural boundary guarantee that keeps fenced code blocks inside Markdown documents untouched while surrounding prose is translated.
_Avoid_: Code filter, syntax escaping

**Translation Record**:
A persisted past translation pairing source text, mode, direction, and output that can be searched, starred, or recalled into the **Ghost HUD** or **Workbench**.
_Avoid_: Log entry, cache item

## Engine Lifecycle

**Warm Worker**:
A pre-initialized background translation session primed with **Term Lock** rules so user requests bypass startup latency.
_Avoid_: Subprocess, daemon thread

**Silent Rotation**:
The background replacement of an aging **Warm Worker** with a freshly primed one after a fixed number of turns so accumulated context never degrades speed or accuracy.
_Avoid_: Restart, process recycle
