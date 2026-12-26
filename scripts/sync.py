"""Copy core.md to every agent and mirror the setup into the backup repo. --check only reports drift."""
import argparse
import hashlib
import json
import pathlib
import shutil
import sys

HOME = pathlib.Path.home()
CORE = ".agents/instructions/core.md"
AGENT_COPIES = [".codex/AGENTS.md", ".gemini/GEMINI.md"]
BACKUP = "Documents/02 Development/Software Development/agent-setup"
STATE = ".agents/improve-setup/synced.json"
MIRRORED = {
    ".codex/AGENTS.md": "codex/AGENTS.md",
    ".gemini/GEMINI.md": "antigravity/GEMINI.md",
    ".claude/CLAUDE.md": "claude/CLAUDE.md",
    ".agents/improve-setup/ledger.jsonl": "shared/improve-setup/ledger.jsonl",
}
MIRRORED_FOLDERS = {
    ".agents/instructions": "shared/instructions",
    ".agents/skills": "shared/skills",
    ".codex/skills": "codex/skills",
}
SKIPPED = {".git", "__pycache__", "node_modules"}
SKILL = ".agents/skills/improve-setup"
SKILL_MIRROR = "shared/skills/improve-setup"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def files_in(folder):
    for path in folder.iterdir() if folder.exists() else ():
        if path.name in SKIPPED or path.is_junction() or path.is_symlink():
            continue
        if path.is_dir():
            yield from files_in(path)
        else:
            yield path


def mirrored_files(home):
    pairs = {home / source: home / BACKUP / target for source, target in MIRRORED.items()}
    for folder, mirror in MIRRORED_FOLDERS.items():
        for path in files_in(home / folder):
            pairs[path] = home / BACKUP / mirror / path.relative_to(home / folder)
    return {source: target for source, target in pairs.items() if source.exists()}


def differs(source, target):
    return not target.exists() or digest(source) != digest(target)


def last_synced(home):
    state = home / STATE
    return json.loads(state.read_text("utf-8")) if state.exists() else {}


def targets(home):
    return {**{home / copy: home / CORE for copy in AGENT_COPIES}, **{t: s for s, t in mirrored_files(home).items()}}


def removed_from_setup(home):
    current = {path.relative_to(home).as_posix() for path in targets(home)}
    return [name for name in last_synced(home) if name not in current and (home / name).exists()]


def imports_core(home):
    claude = home / ".claude/CLAUDE.md"
    return claude.exists() and (home / CORE).as_posix() in claude.read_text("utf-8")


def drift(home):
    core = home / CORE
    found = [f"{copy} differs from core.md" for copy in AGENT_COPIES if differs(core, home / copy)]
    if not imports_core(home):
        found.append(".claude/CLAUDE.md does not import core.md")
    found += [f"backup is behind: {t.relative_to(home / BACKUP)}" for s, t in mirrored_files(home).items() if differs(s, t)]
    found += [f"no longer in the setup, delete it by hand: {name}" for name in removed_from_setup(home)]
    return found


def hand_edited(home):
    last = last_synced(home)
    return [
        path.relative_to(home).as_posix()
        for path, source in targets(home).items()
        if path.exists() and differs(source, path) and digest(path) != last.get(path.relative_to(home).as_posix())
    ]


def copy_file(source, target):
    if differs(source, target):
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        print(f"updated {target}")


def sync(home):
    edited = hand_edited(home)
    if edited:
        sys.exit("Edited since the last sync, so nothing was copied. Merge these into their source first: " + ", ".join(edited))
    if not (home / BACKUP / ".git").exists():
        sys.exit(f"Backup repo not found: {home / BACKUP}")
    leftovers = {name: last_synced(home)[name] for name in removed_from_setup(home)}
    for path, source in targets(home).items():
        copy_file(source, path)
    synced = {path.relative_to(home).as_posix(): digest(path) for path in targets(home)}
    (home / STATE).parent.mkdir(parents=True, exist_ok=True)
    (home / STATE).write_text(json.dumps({**leftovers, **synced}, indent=1), "utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--home", type=pathlib.Path, default=HOME)
    args = parser.parse_args()
    if not args.check:
        sync(args.home)
    found = drift(args.home)
    print("\n".join(found) or "in sync")
    sys.exit(bool(found))


if __name__ == "__main__":
    main()
