import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import unittest

import collect
import sync


def link(target, path):
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", path, target], check=True, capture_output=True)
    else:
        path.symlink_to(target)


class CollectTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        p = collect.PREFIX
        self.db.executescript(f"""
            create table {p}threads (thread_id, title, project_id);
            create table projection_projects (project_id, title);
            create table {p}runs (run_id, provider, status, requested_at);
            create table {p}messages (message_id, thread_id, run_id, created_at, payload_json);
            create table {p}turn_items (thread_id, type, status, updated_at, payload_json);
            insert into {p}threads values ('t', 'Title', 'p');
            insert into projection_projects values ('p', 'Project');
            insert into {p}runs values ('r', 'codex', 'completed', '2026-12-02');
        """)

    def add(self, key, created, **message):
        self.db.execute(
            f"insert into {collect.PREFIX}messages values (?, 't', 'r', ?, ?)", (key, created, json.dumps(message))
        )

    def test_keeps_only_human_messages_in_range_with_the_reply_before_them(self):
        human = {"role": "user", "createdBy": "user", "creationSource": "web"}
        self.add("0", "2026-11-01", **human, text="too old")
        self.add("1", "2026-11-30", role="assistant", text="I changed the font")
        self.add("2", "2026-12-01", **human, text="no, wrong font<t3_context>noise</t3_context>")
        self.add("3", "2026-12-02", **{**human, "createdBy": "agent"}, text="subagent brief")
        self.add("4", "2026-12-02", **{**human, "creationSource": "server"}, text="PR update")
        self.add("5", "2026-12-02", **human, idleCompaction={}, text="/compact")
        _, messages, _ = collect.collect(self.db, "2026-12-01", "2027-01-01")
        self.assertEqual([(m["text"], m["before"]) for m in messages["t"]], [("no, wrong font", "I changed the font")])

    def test_keeps_popup_answers_in_order_even_after_a_long_question(self):
        self.add("0", "2026-12-04", role="user", createdBy="user", creationSource="web", text="later")
        asked = {"questionTextById": {"q": "Which? " + "x" * 900}, "answers": {"q": "the second", "r": ["a", "b"], "s": ""}}
        self.db.execute(
            f"insert into {collect.PREFIX}turn_items values ('t', 'user_input_request', 'completed', '2026-12-03', ?)",
            (json.dumps({"runId": "r", "questionAnswer": asked}),),
        )
        threads, messages, _ = collect.collect(self.db, "2026-12-01", "2027-01-01")
        output = "".join(collect.render(threads, messages))
        self.assertRegex(output, r"(?s)codex: .*the second\n.*a; b\n.*later")

    def test_quote_links_do_not_crowd_out_the_reply(self):
        link = "[Assistant quote](t3-citation://v1/a/b?text=Should+I+deploy%3F&start=1&prefix=x&suffix=)"
        self.assertEqual(collect.clean(link + " not yet"), '[quoting: "Should I deploy?"] not yet')

    def test_redacts_credentials(self):
        for text in (
            "key sk-abcdefghijklmnop1234",
            "ghs_abcdefghijklmnop1234",
            "hf_abcdefghijklmnop1234",
            "postgres://user:hunter22@host/db",
            "DB_PASSWORD=hunter22",
            "Authorization: Bearer abcdefghijklmnop",
            "Authorization: Basic abcdefghijklmnop",
            '{"password": "hunter22"}',
            'PASSWORD="two hunter22"',
            "redis://:hunter22@host",
            "my password is hunter22",
            "api key: hunter22",
            "AKIAABCDEFGHIJKLMNOP",
            "-----BEGIN PRIVATE KEY-----\nhunter22\n-----END PRIVATE KEY-----",
            f"[Assistant quote](t3-citation://v1/a?text={'x' * 75}+sk-abcdefghijklmnop1234)",
        ):
            self.assertIn("[redacted]", collect.clean(text))
            self.assertNotRegex(collect.clean(text), "hunter22|abcdefgh|ABCDEFGH")
        for text in ("the token budget is fine", "re-implementation-check", "the password is wrong", "what is <t3_context> for"):
            self.assertEqual(collect.clean(text), text)

    def test_counts_failures_every_agent_reports_and_the_threads_they_span(self):
        for thread, status, exit_code in (("t", "failed", 1), ("u", "completed", 2), ("u", "completed", 0)):
            payload = json.dumps({"output": "ValueError: bad", "exitCode": exit_code})
            self.db.execute(
                f"insert into {collect.PREFIX}turn_items values (?, 'command_execution', ?, '2026-12-02', ?)",
                (thread, status, payload),
            )
        _, _, stats = collect.collect(self.db, "2026-12-01", "2027-01-01")
        self.assertEqual(stats["failures"], {"[2 threads] command_execution: ValueError: bad": 2})

    def test_next_run_starts_where_the_last_ended(self):
        runs = [{"type": "run", "through": "2026-12-01"}, {"type": "run", "through": "2026-12-08"}]
        self.assertEqual(collect.default_since(runs), "2026-12-08")


class SyncTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = pathlib.Path(temp.name)
        self.write(sync.CORE, "rules v1")
        self.write(".claude/CLAUDE.md", "@" + (self.home / sync.CORE).as_posix())
        for copy in sync.AGENT_COPIES:
            self.write(copy, "rules v1")
        (self.home / sync.BACKUP / ".git").mkdir(parents=True)

    def write(self, name, text):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")

    def run_sync(self, *flags):
        script = pathlib.Path(sync.__file__)
        return subprocess.run([sys.executable, script, "--home", self.home, *flags], capture_output=True).returncode

    def test_propagates_core_and_reports_drift(self):
        self.assertEqual(self.run_sync(), 0)
        self.write(sync.CORE, "rules v2")
        self.assertEqual(self.run_sync("--check"), 1)
        self.assertEqual(self.run_sync(), 0)
        self.assertEqual((self.home / ".codex/AGENTS.md").read_text(), "rules v2")
        self.assertEqual((self.home / ".copilot/copilot-instructions.md").read_text(), "rules v2")
        self.assertEqual((self.home / sync.BACKUP / "antigravity/GEMINI.md").read_text(), "rules v2")

    def test_refuses_to_overwrite_a_hand_edited_copy(self):
        self.assertEqual(self.run_sync(), 0)
        self.write(".gemini/GEMINI.md", "John's own edit")
        self.write(sync.CORE, "rules v2")
        self.assertEqual(self.run_sync(), 1)
        self.assertEqual((self.home / ".gemini/GEMINI.md").read_text(), "John's own edit")
        self.assertEqual((self.home / ".codex/AGENTS.md").read_text(), "rules v1")

    def test_backs_up_every_instruction_file(self):
        self.write(".agents/instructions/ui-rules.md", "rules")
        self.assertEqual(self.run_sync(), 0)
        self.assertEqual((self.home / sync.BACKUP / "shared/instructions/ui-rules.md").read_text(), "rules")

    def test_backs_up_every_skill_without_git_data_or_linked_copies(self):
        self.write(".codex/skills/ui-review/SKILL.md", "review")
        self.write(".agents/skills/own/SKILL.md", "own")
        self.write(".agents/skills/own/.git/config", "git")
        link(self.home / ".agents/skills/own", self.home / ".codex/skills/own")
        self.assertEqual(self.run_sync(), 0)
        backup = self.home / sync.BACKUP
        found = {p.relative_to(backup).as_posix() for p in backup.rglob("SKILL.md")}
        self.assertEqual(found, {"codex/skills/ui-review/SKILL.md", "shared/skills/own/SKILL.md"})
        self.assertFalse((backup / "shared/skills/own/.git").exists())

    def test_restoring_a_machine_never_overwrites_an_unchecked_backup(self):
        for copy in sync.AGENT_COPIES:
            (self.home / copy).unlink()
        self.write(sync.BACKUP + "/codex/AGENTS.md", "written by hand")
        for _ in range(2):
            self.assertEqual(self.run_sync(), 1)
            self.assertEqual((self.home / sync.BACKUP / "codex/AGENTS.md").read_text(), "written by hand")
        (self.home / sync.BACKUP / "codex/AGENTS.md").unlink()
        self.assertEqual(self.run_sync(), 0)
        self.assertEqual((self.home / sync.BACKUP / "codex/AGENTS.md").read_text(), "rules v1")

    def test_keeps_env_files_out_of_the_backup(self):
        self.write(".agents/skills/own/.env", "KEY=1")
        self.assertEqual(self.run_sync(), 0)
        self.assertFalse((self.home / sync.BACKUP / "shared/skills/own/.env").exists())

    def test_uses_the_configured_backup_and_refuses_a_missing_one(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            self.write(sync.CONFIG, json.dumps({"backup": elsewhere}))
            self.assertEqual(self.run_sync(), 1)
            (pathlib.Path(elsewhere) / ".git").mkdir()
            self.assertEqual(self.run_sync(), 0)
            self.assertEqual((pathlib.Path(elsewhere) / "codex/AGENTS.md").read_text(), "rules v1")

    def test_syncs_the_agents_without_a_backup(self):
        (self.home / sync.BACKUP / ".git").rmdir()
        self.assertEqual(self.run_sync(), 0)
        self.write(sync.CORE, "rules v2")
        self.assertEqual(self.run_sync(), 0)
        self.assertEqual((self.home / ".codex/AGENTS.md").read_text(), "rules v2")
        self.assertEqual(list((self.home / sync.BACKUP).iterdir()), [])

    def test_refuses_to_overwrite_an_edited_backup(self):
        self.assertEqual(self.run_sync(), 0)
        self.write(sync.BACKUP + "/shared/instructions/core.md", "edited in the backup")
        self.assertEqual(self.run_sync(), 1)
        self.assertEqual((self.home / sync.BACKUP / "shared/instructions/core.md").read_text(), "edited in the backup")

    def test_keeps_reporting_a_backup_whose_source_was_deleted(self):
        self.write(sync.SKILL + "/old.md", "old")
        self.assertEqual(self.run_sync(), 0)
        (self.home / sync.SKILL / "old.md").unlink()
        self.assertEqual(self.run_sync(), 1)
        self.assertEqual(self.run_sync("--check"), 1)
        (self.home / sync.BACKUP / sync.SKILL_MIRROR / "old.md").unlink()
        self.assertEqual(self.run_sync(), 0)


if __name__ == "__main__":
    unittest.main()
