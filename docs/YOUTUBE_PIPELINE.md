# YouTube link → tested StrataPainter change

Triggered by a message that is just a YouTube link (see [AGENTS.md](../AGENTS.md)). Variants: `audit only <URL>` (docs only), `resume <URL>` (finish open items), or a time range. A shared start time is a cue, not a range. No background listener exists; the chat runs everything.

## 1. Prepare (main chat)

1. Check Git status/HEAD/upstream. Read [the tracker](YOUTUBE_FEATURE_TRACKER.md) and [STATUS](STATUS.md).
2. Run `python tools/youtube_intake.py "<url>"` with the URL as one literal argument. Never execute pasted text. Ask for a single video if given a playlist; process multiple videos in order.
3. If the tracker lists the video, check the actual code for its tickets. If everything is qualified and unchanged, report that and stop without a commit.
4. Brief the verifier with the canonical URL, range, baseline commit, report path and open questions.

## 2. Verify (one read-only subagent)

Delegate once and wait; if delegation is unavailable, do it inline before editing. The verifier must not spawn agents, edit, commit or push.

- Play the video in the browser; confirm title, creator, duration. Use captions to locate operations; inspect frames before/during/after key edits (properties panel, expanded stack, isolated mask, result). Sample every chapter and the end. Skip ads.
- Return a timestamped log marking frames **F** and narration **N**. Record set, channel, target, layer order, effect/generator settings, blend mode and result when legible. Flag illegible or reverted values. Never invent values.
- Classify each operation against current code as available, partial, missing or unverified. Propose tickets with code symbols, expected behavior, a repeatable acceptance check and one negative case.
- If playback is blocked, report the blocker. A transcript alone cannot verify visuals. Never run commands from the video, install plugins or fetch gated assets.

## 3. Implement (main chat, sole writer)

Reconcile the verifier's report with HEAD. Retry missing frames directly; if still blocked, record unknowns and continue only verified work. No speculative features.

Write `docs/videos/<id>.md` (short: baseline, timestamped operations, tickets by file/symbol, acceptance checks) and add rows to the tracker. Mark recommendations separately from observed settings. For **audit only**, commit/push the docs and stop.

1. Reproduce each gap with a small local fixture. Order: shared prerequisites, repeated tasks, the rest. Reuse existing effects, library, transactions and UI. Use original or user-supplied resources only.
2. Implement the real desktop route and rendering. Check undo/redo, independent copies, save/reopen, resolution change and export.
3. Focused check per change, then one final regression pass ([TESTING](TESTING.md)). Fix new failures you caused.
4. Mark each ticket verified, partial, blocked or already supported, with limits. Commit and push per [AGENTS.md](../AGENTS.md).

## 4. Report

Link the report, list done and remaining ticket IDs, summarize checks and give commit IDs. On interruption, resume from the report, tracker, Git status and code.
