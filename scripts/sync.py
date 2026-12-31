"""Copy core.md to every agent and mirror the setup into a backup repo, if there is one. --check only reports drift."""
import argparse
import hashlib
import json
import pathlib
import shutil
import sys

HOME = pathlib.Path.home()
CORE = ".agents/instructions/core.md"
AGENT_COPIES = {
    ".codex/AGENTS.md": "codex/AGENTS.md",
    ".gemini/GEMINI.md": "antigravity/GEMINI.md",
    ".copilot/copilot-instructions.md": "copilot/copilot-instructions.md",
}
BACKUP = "agent-setup"
CONFIG = ".agents/improve-setup/config.json"
STATE = ".agents/improve-setup/synced.json"
MIRRORED = {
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


def backup_repo(home):
    config = home / CONFIG
    try:
        chosen = json.loads(config.read_text("utf-8-sig")).get("backup") if config.exists() else None
    except json.JSONDecodeError as error:
        sys.exit(f"{config} is not valid JSON ({error}). Write paths with forward slashes.")
    repo = home / (chosen or BACKUP)
    if (repo / ".git").exists():
        return repo
    if chosen:
        sys.exit(f"The backup in {config} is not a Git repo: {repo}")
    return None


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def files_in(folder):
    for path in folder.iterdir() if folder.exists() else ():
        is_env_file = path.name.startswith(".env") and path.name != ".env.example"
        if path.name in SKIPPED or is_env_file or path.is_junction() or path.is_symlink():
            continue
        if path.is_dir():
            yield from files_in(path)
        else:
            yield path


def differs(source, target):
    return not target.exists() or digest(source) != digest(target)


def last_synced(home):
    state = home / STATE
    return json.loads(state.read_text("utf-8")) if state.exists() else {}


def name_of(home, path):
    return path.relative_to(home).as_posix() if path.is_relative_to(home) else path.as_posix()


def targets(home):
    core = home / CORE
    found = {home / copy: core for copy in AGENT_COPIES}
    backup = backup_repo(home)
    if backup:
        found |= {backup / mirror: core for mirror in AGENT_COPIES.values()}
        found |= {backup / mirror: home / source for source, mirror in MIRRORED.items() if (home / source).exists()}
        for folder, mirror in MIRRORED_FOLDERS.items():
            found |= {backup / mirror / path.relative_to(home / folder): path for path in files_in(home / folder)}
    return found


def removed_from_setup(home):
    backup = backup_repo(home)
    current = {name_of(home, path) for path in targets(home)}
    return [
        name
        for name in last_synced(home)
        if backup and name not in current and (home / name).is_relative_to(backup) and (home / name).exists()
    ]


def imports_core(home):
    claude = home / ".claude/CLAUDE.md"
    return claude.exists() and (home / CORE).as_posix() in claude.read_text("utf-8")


def drift(home):
    found = [f"out of date: {path}" for path, source in targets(home).items() if differs(source, path)]
    if not imports_core(home):
        found.append(".claude/CLAUDE.md does not import core.md")
    found += [f"no longer in the setup, delete it by hand: {name}" for name in removed_from_setup(home)]
    return found


def hand_edited(home):
    last = last_synced(home)
    return [
        name_of(home, path)
        for path, source in targets(home).items()
        if path.exists() and differs(source, path) and digest(path) != last.get(name_of(home, path))
    ]


def copy_file(source, target):
    if differs(source, target):
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        print(f"updated {target}")


def sync(home):
    edited = hand_edited(home)
    if edited:
        sys.exit(
            "Nothing was copied, because these files were not written by the last sync. "
            "Merge anything worth keeping into the source, delete the file and run again:\n" + "\n".join(edited)
        )
    leftovers = {name: last_synced(home)[name] for name in removed_from_setup(home)}
    for path, source in targets(home).items():
        copy_file(source, path)
    synced = {name_of(home, path): digest(path) for path in targets(home)}
    (home / STATE).parent.mkdir(parents=True, exist_ok=True)
    (home / STATE).write_text(json.dumps({**leftovers, **synced}, indent=1), "utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--home", type=pathlib.Path, default=HOME)
    args = parser.parse_args()
    if not (args.home / CORE).exists():
        sys.exit(f"Write your shared instructions in {args.home / CORE} first")
    if not args.check:
        sync(args.home)
    found = drift(args.home)
    print("\n".join(found) or "in sync")
    sys.exit(bool(found))


if __name__ == "__main__":
    main()
