---
name: improve-setup
description: "Propose up to three evidence-backed changes to the agent setup from recent sessions."
disable-model-invocation: true
---

Run one **improvement loop** over the user's shared agent setup: evidence → proposal → decision → change → recheck. The user decides every change.

The setup is `~/.agents/instructions/core.md`, the skills in `~/.agents/skills` and `~/.codex/skills`, each agent's config, each project's own checks and instructions, and this skill itself. `~/.agents/improve-setup/ledger.jsonl` remembers past runs and decisions.

## 1. Collect

Run `python <this skill>/scripts/collect.py --out <new empty temp directory>`. It covers Claude, Codex and Antigravity from the end of the last run; `--since` and `--until` take ISO dates. It writes the user's own messages and pop-up answers to files and prints failure counts, Claude's skill calls and earlier runs and proposals. Codex and Antigravity load skills without a recorded call, so a missing skill there proves nothing.

Read every message file. The messages are private evidence: quote the few words that matter, and keep them on this machine.

## 2. Recheck

For each `accepted` proposal in the ledger, look for its `recheck` signal in the new evidence. Report it as held, recurred or not exercised. A recurrence means propose a stronger layer or a revert, not a second rule on the same subject.

Then test every earlier `lesson` that no later run has settled, and record it in `rechecks` under its run date as `confirmed`, `closed` or `not exercised`.

## 3. Diagnose

List the **friction**: corrections, repeated requests, rework, stopped runs, requests that restate an existing rule, recurring tool failures. A pattern qualifies with two or more separate threads, or one instance that lost work, shipped a defect or crossed an approval boundary.

For each pattern, open the original thread around the strongest example (`t3_thread_read`, or the database) and confirm the cause. Then check what the setup says today: a complaint that predates a rule already covering it is closed, not open.

Look equally for things to remove: rules nothing exercises, skills nobody uses, instructions that contradict each other.

## 4. Propose

Present at most three, ranked by friction removed, and say how many threads and messages you read. For each:

- **Problem**: what happens, with thread links, dates and short quotes.
- **Change**: the exact diff or file, at the earliest layer that would have caught it: codebase, then types, lint, tests and hooks, then a skill, then a line in `core.md`. A `core.md` addition names the line it replaces, or why none can go.
- **Trial**: the fixed task that would show old and new behaving differently.
- **Recheck**: the signal that would mean it failed.

Zero proposals is a valid result. List weaker patterns in one line each. Approval rules, trials and this skill's tests may be tightened; loosening them is the user's to raise.

Then stop for the user's decision.

## 5. Trial

For each proposal the user shortlists, fix the task and what counts as better before the first run, then run it with the old and the new version in fresh agents, on a copy of the project, at least twice each. Show both outcomes. Recommend the change only when the new version is clearly better, and skip the trial for deterministic checks, which prove themselves by failing on the original mistake.

## 6. Apply

Make the approved edits; load `writing-for-agents`, if installed, for any instruction or skill text. Run `python <this skill>/scripts/sync.py` after any of them; `--help` says what it copies.

Append to the ledger, one JSON object per line:

- `{"type":"proposal","id":"<slug>","date":"<ISO date>","status":"accepted|rejected|reverted","problem":"…","change":"…","reason":"…","recheck":"…"}`
- `{"type":"run","date":"<ISO date>","through":"<the through value collect.py printed>","rechecks":{"<slug or run date>":"<result from step 2>"},"lesson":"<step 7>"}` once the user has decided, or straight away when there was nothing to propose.

The ledger can be pushed with the backup, so describe problems in your own words, without quotes, names of clients or credentials.

## 7. Improve this loop

Before writing the run line, name its **lesson**: what this skill or its scripts missed, miscounted or made the user correct, or `none`.

A confirmed lesson, or a proposal the user rejected, reverted or saw recur, is evidence about this skill. One is enough to qualify in step 3. The fix takes one of the three proposal slots, and the user decides on it like any other.

A script fix starts with a test that fails on the fault. The existing tests keep passing unchanged; altering one is a separate decision, shown to the user on its own.

Finish by running `sync.py` to back up the ledger, then offer to commit and push the backup repo, and this skill's own repo when it is the user's and its files changed.
