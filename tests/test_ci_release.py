from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from lqh.repository import git_environment

SOURCE = Path(__file__).resolve().parents[1]
TEST_KEY = "0123456789abcdef0123456789abcdef"


class CIGateAndRecoveryTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.directory = Path(fixture.name)
        self.repo = self.directory / "repo"
        self.repo.mkdir()
        self.env = {**os.environ, "PYTHONPATH": str(SOURCE), "PYTHONDONTWRITEBYTECODE": "1",
                    "LQH_CI_SIGNING_KEY": TEST_KEY}
        self.git("init", "-q")
        self.git("config", "user.name", "CI fixture")
        self.git("config", "user.email", "ci@example.invalid")
        self.module = self.repo / "service.py"
        self.module.write_text("def total():\n    return 1\n", encoding="utf-8")
        self.git("add", "service.py")
        self.git("commit", "-qm", "baseline")
        self.base = self.git("rev-parse", "HEAD")
        ticket = self.directory / "ticket.md"
        ticket.write_text("Return two.", encoding="utf-8")
        self.cli("run", "T", "--ticket", ticket, "--author", "author")
        self.check = [sys.executable, "-c",
                      "import os; from service import total; "
                      "assert total() == 2; assert 'LQH_CI_SIGNING_KEY' not in os.environ; print('private test log')"]
        contract = self.write("contract.json", {"goal":"Return 2", "checks":{"test":self.check}, "criteria":[
            {"id":"AC1","source":"fixture","source_quote":"Return two.","behavior":"Return 2","checks":["test"]}]})
        self.cli("contract", "T", contract)
        self.contract_hash = self.cli("context", "T")["target"]["contract_hash"]
        self.module.write_text("def total():\n    return 2\n", encoding="utf-8")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, text=True).strip()

    def write(self, name, value):
        path = self.directory / name
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def cli(self, *args, expect=0, env=None, cwd=None):
        result = subprocess.run([sys.executable, "-m", "lqh", *map(str, args)], cwd=cwd or self.repo,
                                env=env if env is not None else self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode, expect, result.stdout + result.stderr)
        return json.loads(result.stdout) if result.stdout else result.stderr

    def commit_candidate(self):
        self.git("add", "service.py")
        self.git("commit", "-qm", "candidate")
        return self.git("rev-parse", "HEAD")

    def record_pass(self):
        context = self.cli("context", "T")
        self.cli("check", "T", "test", "--", *self.check)
        self.cli("review", "T", self.write("review.json", {
            "fingerprint": context["target"]["fingerprint"], "reviewer": "reviewer",
            "scope": "service.py", "findings": [], "provider": "codex", "model": "fixture",
            "lenses": {lens: {"status": "checked", "evidence": "Reviewed fixture"}
                       for lens in ("V2", "V5", "V7")}, "coverage": {
                "AC1": {"status": "covered", "evidence": "Fixture check passed",
                        "evidence_level": 4, "check": "test"}}}))
        return context["target"]["contract_hash"]

    def export_args(self, path):
        return ("ci-export", "T", path, "--repository", "owner/repo", "--issuer", "trusted-review")

    def gate(self, path, commit, *, mode="enforce", issuer="trusted-review", repo="owner/repo",
             contract_hash=None, base=None, tier="standard", expect=0, env=None):
        digest = self.contract_hash if contract_hash is None else contract_hash
        args = ("--contract-hash", digest) if digest else ()
        expected_base = self.base if base is None else base
        if expected_base:
            args += ("--base", expected_base)
        if tier:
            args += ("--min-tier", tier)
        return self.cli("ci-gate", path, "--repository", repo, "--commit", commit, "--issuer", issuer,
                        "--mode", mode, *args, expect=expect, env=env, cwd=self.directory)

    def test_ci_does_not_reuse_worktree_or_old_commit_evidence(self):
        path = self.directory / "evidence.json"
        self.record_pass()
        self.assertIn("Commit the candidate", self.cli(*self.export_args(path), expect=1))
        self.commit_candidate()
        self.assertIn("Rerun after committing", self.cli(*self.export_args(path), expect=1))
        self.record_pass()
        result = self.cli(*self.export_args(path))
        self.assertTrue(result["signed"])
        self.assertNotIn("private test log", path.read_text(encoding="utf-8"))
        self.assertNotIn(TEST_KEY, path.read_text(encoding="utf-8"))
        self.assertFalse(self.gate(path, self.base, expect=2)["accepted"])

    def test_ci_enforces_binding_and_signature_with_report_fallback(self):
        commit = self.commit_candidate()
        contract_hash = self.record_pass()
        path = self.directory / "signed.json"
        self.cli(*self.export_args(path))
        self.assertTrue(self.gate(path, commit, contract_hash=contract_hash)["accepted"])
        self.assertIn("Issuer does not match", self.gate(path, commit, issuer="other", expect=2)["problems"])
        self.assertIn("Review base does not match", self.gate(path, commit, base=commit, expect=2)["problems"])
        self.assertIn("Evidence tier is below the expected minimum",
                      self.gate(path, commit, tier="deep", expect=2)["problems"])
        missing_policy = self.gate(path, commit, base="", tier="", expect=2)
        self.assertIn("An expected review base is required for acceptance", missing_policy["problems"])
        self.assertIn("An expected minimum tier is required for acceptance", missing_policy["problems"])
        self.assertIn("Repository does not match", self.gate(path, commit, repo="other/repo", expect=2)["problems"])
        self.assertIn("Contract hash does not match", self.gate(path, commit, contract_hash="0" * 64, expect=2)["problems"])
        self.assertIn("An expected contract hash is required for acceptance",
                      self.gate(path, commit, contract_hash="", expect=2)["problems"])
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw["evidence"]["tier"] = "deep"
        tampered = self.write("tampered.json", raw)
        self.assertFalse(self.gate(tampered, commit, expect=2)["signature_valid"])
        no_key = {key:value for key,value in self.env.items() if key != "LQH_CI_SIGNING_KEY"}
        unsigned = self.directory / "unsigned.json"
        self.cli(*self.export_args(unsigned), env=no_key)
        self.assertFalse(self.gate(unsigned, commit, mode="report", env=no_key)["accepted"])
        self.assertFalse(self.gate(unsigned, commit, expect=2, env=no_key)["accepted"])
        self.assertFalse(self.gate(path, commit, mode="report", env=no_key)["accepted"])
        github_env = {**self.env, "GITHUB_REPOSITORY": "owner/repo", "GITHUB_SHA": commit,
                      "LQH_CI_CONTRACT_HASH": contract_hash, "LQH_CI_BASE": self.base,
                      "LQH_CI_MIN_TIER": "standard"}
        self.assertTrue(self.cli("ci-gate", path, "--issuer", "trusted-review", "--mode", "enforce",
                                 env=github_env, cwd=self.directory)["accepted"])

    def test_signed_failing_gate_still_blocks(self):
        commit = self.commit_candidate()
        self.cli("check", "T", "test", "--", *self.check)
        path = self.directory / "pending.json"
        self.cli(*self.export_args(path))
        result = self.gate(path, commit, expect=2)
        self.assertTrue(result["signature_valid"])
        self.assertEqual(result["recorded_status"], "PENDING")

    def test_legacy_snapshot_backup_and_version_upgrade(self):
        self.record_pass()
        live = self.repo / ".lqh/tasks.sqlite3"
        with closing(sqlite3.connect(live)) as db, db:
            db.execute("PRAGMA user_version=0")
        before = self.cli("resume", "T")
        backup = self.directory / "legacy.sqlite3"
        self.assertEqual(self.cli("backup", backup)["schema"], 0)
        original_bytes = backup.read_bytes()
        self.assertIn("already exists", self.cli("backup", backup, expect=1))
        self.cli("init")
        self.assertEqual(self.cli("resume", "T"), before)
        with closing(sqlite3.connect(live)) as db, db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
        self.assertEqual(backup.read_bytes(), original_bytes)
        with closing(sqlite3.connect(backup)) as db, db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("SELECT id FROM tasks").fetchone()[0], "T")

    def test_future_schema_is_refused_without_downgrade(self):
        path = self.repo / ".lqh/tasks.sqlite3"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA user_version=99")
        self.assertIn("requires a newer QStack", self.cli("init", expect=1))
        self.assertIn("requires a newer QStack", self.cli("resume", "T", expect=1))
        with closing(sqlite3.connect(path)) as db, db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 99)

    def test_unrecognized_legacy_schema_is_not_marked_upgraded(self):
        path = self.repo / ".lqh/tasks.sqlite3"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA user_version=0")
            db.execute("ALTER TABLE tasks RENAME COLUMN body TO unexpected")
        self.assertIn("Unrecognized legacy task database schema", self.cli("init", expect=1))
        with closing(sqlite3.connect(path)) as db, db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT id FROM tasks").fetchone()[0], "T")

    def test_git_subprocess_environment_excludes_signing_key(self):
        explicit = {"LQH_CI_SIGNING_KEY": TEST_KEY, "LQH_REDMINE_API_KEY": "fixture", "GIT_INDEX_FILE": "index"}
        self.assertEqual(git_environment(explicit), {"GIT_INDEX_FILE": "index"})
