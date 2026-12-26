# improve-setup

An agent skill that improves my shared Claude Code, Codex and Antigravity setup from evidence in recent T3 Code sessions. It proposes at most three changes per run, and I approve each one. It also records what it got wrong, so later runs can fix the skill itself.

Run it with `/improve-setup`. [SKILL.md](SKILL.md) describes the loop.

- `scripts/collect.py` reads the T3 Code database without changing it, and redacts credentials.
- `scripts/sync.py` copies `core.md` to each agent and mirrors the setup into the `agent-setup` working copy. `--check` only reports differences.

Requirements: Windows and Python 3.12 or later. The scripts expect my folder layout, and T3 Code's database format is undocumented, so an update can break the collector.

Test with `python -B -m unittest` in `scripts`.

Session evidence and the decision ledger live outside this repo, in `~/.agents/improve-setup` and temporary folders.
