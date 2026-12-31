# improve-setup

An agent skill that improves your shared Claude Code, Codex and Antigravity setup using evidence from your recent [T3 Code](https://github.com/pingdotgg/t3code) sessions.

- **Finds friction.** It reads your own messages, your pop-up answers and tool failures, then looks for corrections and repeated requests.
- **Proposes at most three changes per run.** Each one has evidence, an exact diff, a trial and a sign that would show it failed.
- **Changes nothing without your approval.** It can't propose loosening your approval rules.
- **Checks its own work.** Later runs test whether accepted changes held, and record what the skill itself got wrong so you can approve a fix.

## Requirements

- T3 Code, with its database at `~/.t3/userdata/statev2.sqlite`. The format is undocumented, so a T3 Code update can break the collector.
- Python 3.12 or later. There is nothing else to install.
- Your shared instructions in `~/.agents/instructions/core.md`, and a line in `~/.claude/CLAUDE.md` that imports the file by its full path, such as `@C:/Users/you/.agents/instructions/core.md`.

It is developed and tested on Windows only.

## Install

```bash
git clone https://github.com/Jeyep18/improve-setup ~/.agents/skills/improve-setup
```

Then link that folder into `~/.claude/skills` and `~/.codex/skills`. On Windows, use a junction in PowerShell:

```powershell
New-Item -ItemType Junction -Path "$HOME\.claude\skills\improve-setup" -Target "$HOME\.agents\skills\improve-setup"
```

Run it with `/improve-setup`.

## Sync and backup

`scripts/sync.py` copies `core.md` to `~/.codex/AGENTS.md`, `~/.gemini/GEMINI.md` and `~/.copilot/copilot-instructions.md`. It stops if any of them has text it didn't write: merge what you want to keep into `core.md`, delete that file and run it again. `--check` only reports differences.

If you have a backup repo, it also mirrors your instructions, skills and decision ledger there, leaving out `.env` files. It uses `~/agent-setup`, or the path in `~/.agents/improve-setup/config.json`:

```json
{ "backup": "C:/path/to/agent-setup" }
```

It never commits or pushes. Keep that repo private.

## Privacy

The collector opens the database read-only and sends nothing anywhere itself. Your agent does read what it extracts (your messages, the end of the agent reply before each one, thread titles and tool error text), so that reaches its model provider. Common credential formats are redacted, but not every secret can be recognised.

## Test

```bash
cd scripts && python -B -m unittest
```
