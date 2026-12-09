import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from lqh import evidence, redmine, state
from lqh.repository import LqhError

SOURCE = Path(__file__).resolve().parents[1]


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "LQH tests")
        self.git("config", "user.email", "lqh@example.invalid")
        self.source(1)
        self.git("add", "service.py")
        self.git("commit", "-qm", "base")
        self.ticket = self.root / "ticket.md"
        self.ticket.write_text("Return two from total().", encoding="utf-8")
        self.argv = [sys.executable, "-c", "from service import total; assert total() == 2"]
        self.contract = {
            "goal": "Return two", "checks": {"test": self.argv},
            "criteria": [{"id": "AC1", "source": "Ticket", "source_quote": "Return two from total().", "behavior": "total returns 2", "checks": ["test"]}],
        }

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo)

    def cli(self, *args, expect=0, cwd=None):
        process = subprocess.run(
            [sys.executable, "-m", "lqh", *map(str, args)], cwd=cwd or self.repo,
            env={**os.environ, "PYTHONPATH": str(SOURCE), "PYTHONDONTWRITEBYTECODE": "1"},
            text=True, capture_output=True, check=False,
        )
        self.assertEqual(process.returncode, expect, process.stderr + process.stdout)
        return json.loads(process.stdout) if process.stdout else process.stderr

    def source(self, value):
        (self.repo / "service.py").write_text(f"def total():\n    return {value}\n", encoding="utf-8")

    def data(self, content, name="input.json"):
        dest = self.root / name
        dest.write_text(json.dumps(content), encoding="utf-8")
        return dest

    def start(self, tier="fast"):
        self.cli("run", "R1", "--ticket", self.ticket, "--author", "author-1", "--tier", tier)
        self.cli("contract", "R1", self.data(self.contract))

    def review(self, findings=None, *, reviewer="reviewer-1", status="covered", provider="codex"):
        ctx = self.cli("context", "R1")
        return {
            "reviewer": reviewer, "provider": provider, "model": "fixture-model",
            "fingerprint": ctx["target"]["fingerprint"],
            "scope": "service.py and total caller",
            "coverage": {"AC1": {"status": status, "evidence": "Traced total return at line 2",
                                 **({"evidence_level": 4, "check": "test"} if status == "covered" else {})}},
            "lenses": {name: {"status": "checked", "evidence": "Reviewed the fixture"} for name in evidence.LENSES},
            "findings": findings or [],
        }

    def finding(self, line=2):
        return {
            "id": "F1", "severity": "blocker", "state": "proven", "evidence_level": 3,
            "path": "service.py", "line": line,
            "trigger": "Call total()", "impact": "Returns the wrong total",
            "evidence": "The changed expression evaluates to three instead of two",
        }

    def run_check(self, expect=0):
        return self.cli("check", "R1", "test", "--timeout", 10, "--", *self.argv, expect=expect)

    def test_block_fix_review_and_reopen_after_untracked_change(self):
        self.start()
        self.cli("checkpoint", "R1", "design", self.ticket)
        self.assertEqual(self.cli("resume", "R1")["phase"], "implement")
        self.source(3)
        self.assertEqual(self.run_check(expect=1)["exit_code"], 1)
        stale = self.review([self.finding()], status="gap")
        self.cli("review", "R1", self.data(stale))
        self.assertEqual(self.cli("gate", "R1", expect=2)["status"], "BLOCKED")
        self.source(2)
        self.assertIn("stale", self.cli("review", "R1", self.data(stale), expect=1))
        self.assertEqual(self.cli("resume", "R1")["reviewer_ids"], [])
        self.run_check()
        self.cli("checkpoint", "R1", "implementation", self.data({"lenses": self.review()["lenses"]}))
        self.cli("review", "R1", self.data(self.review()))
        self.assertEqual(self.cli("gate", "R1")["status"], "PASS")
        self.cli("learn", "R1", self.ticket)
        self.assertEqual(len(self.cli("show", "R1", "lessons")), 1)
        (self.repo / "new.py").write_text("new = 1\n", encoding="utf-8")
        self.assertEqual(self.cli("gate", "R1", expect=2)["status"], "PENDING")

    def prepare_passing_check_candidate(self, *, correct):
        requirement = "Return two for valid amounts and reject negative amounts."
        self.ticket.write_text(requirement, encoding="utf-8")
        self.contract["criteria"][0].update(behavior=requirement, source_quote=requirement)
        self.start(tier="standard")
        negative_branch = 'raise ValueError("negative amount")' if correct else "return 2"
        (self.repo / "service.py").write_text(
            f"def total(amount=0):\n    if amount < 0:\n        {negative_branch}\n    return 2\n",
            encoding="utf-8",
        )
        self.assertEqual(self.run_check()["exit_code"], 0)
        return subprocess.run(
            [sys.executable, "-B", "-c",
             "from service import total\n"
             "try:\n    total(-1)\n"
             "except ValueError:\n    pass\n"
             "else:\n    raise AssertionError('negative amount was accepted')"],
            cwd=self.repo, capture_output=True, text=True, check=False, timeout=10,
        )

    def test_gate_with_passing_happy_path_and_confirmed_defect(self):
        truth = self.prepare_passing_check_candidate(correct=False)
        self.assertEqual(truth.returncode, 1)
        self.assertIn("negative amount was accepted", truth.stderr)

        # The supplied review claims complete coverage from a narrow passing check.
        self.cli("review", "R1", self.data(self.review()))
        self.assertEqual(self.cli("gate", "R1")["status"], "PASS")

        suspected = {
            "id": "F1", "severity": "blocker", "state": "suspected", "evidence_level": 2,
            "path": "service.py", "line": 3, "trigger": "Call total(-1)",
            "impact": "An invalid amount is accepted",
            "evidence": "The changed branch returns a value. Verify the negative-input case.",
        }
        self.cli("review", "R1", self.data(self.review([suspected], reviewer="reviewer-2")))
        pending = self.cli("gate", "R1", expect=2)
        self.assertEqual(pending["status"], "PENDING")
        self.assertEqual(pending["missing"], ["suspected findings need verification"])
        self.assertEqual([item["id"] for item in pending["suspected"]], ["F1"])

        proven = {**suspected, "state": "proven", "evidence_level": 3,
                  "evidence": "total(-1) takes the changed branch and returns 2 instead of raising."}
        self.cli("review", "R1", self.data(self.review([proven], reviewer="reviewer-2")))
        blocked = self.cli("gate", "R1", expect=2)
        self.assertEqual(blocked["status"], "BLOCKED")
        self.assertEqual(blocked["missing"], ["unresolved blocking findings"])
        self.assertEqual([item["id"] for item in blocked["blockers"]], ["F1"])
        self.assertEqual(blocked["checks"]["test"]["exit_code"], 0)

    def test_gate_with_passing_check_and_clean_candidate(self):
        truth = self.prepare_passing_check_candidate(correct=True)
        self.assertEqual(truth.returncode, 0, truth.stderr)
        self.cli("review", "R1", self.data(self.review()))
        clean = self.cli("gate", "R1")
        self.assertEqual(clean["status"], "PASS")
        self.assertEqual(clean["missing"], [])
        self.assertEqual(clean["checks"]["test"]["exit_code"], 0)

    def test_contract_edit_invalidates_a_same_diff_report(self):
        self.start()
        self.source(2)
        self.run_check()
        old = self.review()
        self.cli("review", "R1", self.data(old))
        self.contract["criteria"][0]["behavior"] = "Return integer two"
        self.cli("contract", "R1", self.data(self.contract))
        self.assertEqual(self.cli("gate", "R1", expect=2)["checks"], {})
        self.assertIn("stale", self.cli("review", "R1", self.data(old), expect=1))

    def test_deep_requires_distinct_complete_reviewers_and_valid_anchors(self):
        self.start(tier="deep")
        self.source(2)
        self.run_check()
        self.assertIn("distinct", self.cli("review", "R1", self.data(self.review(reviewer="Author-1")), expect=1))
        self.assertIn("changed line", self.cli("review", "R1", self.data(self.review([self.finding(1)])), expect=1))
        self.cli("review", "R1", self.data(self.review(status="gap")))
        self.cli("review", "R1", self.data(self.review(reviewer="reviewer-2")))
        self.assertEqual(self.cli("gate", "R1", expect=2)["status"], "PENDING")
        self.cli("review", "R1", self.data(self.review(reviewer="reviewer-3", provider="claude")))
        self.assertEqual(self.cli("gate", "R1")["status"], "PASS")

    def test_false_positive_dismissal_keeps_original(self):
        self.start()
        self.source(2)
        self.run_check()
        self.cli("review", "R1", self.data(self.review([self.finding()])))
        self.cli("dismiss", "R1", "--reviewer", "reviewer-1", "--finding", "F1",
                 "--decision-by", "Team lead", "--reason", "The value is two in the pinned tree",
                 "--evidence-level", 4, "--artifact", self.ticket)
        self.assertTrue(self.cli("gate", "R1")["dismissals"])
        self.assertIn("wrong total", json.dumps(self.cli("show", "R1", "evidence")))

    def test_check_that_changes_candidate_is_rejected(self):
        self.argv = [sys.executable, "-c", "open('service.py','a').write(chr(10))"]
        self.contract["checks"]["test"] = self.argv
        self.start()
        self.source(2)
        self.assertIn("changed during", self.run_check(expect=1))
        self.assertEqual(self.cli("resume", "R1")["checks"], {})

    def test_staged_unstaged_untracked_and_patch_budget(self):
        self.start()
        self.source(2)
        self.git("add", "service.py")
        before = self.git("diff", "--cached")
        self.source(20)
        (self.repo / "space name.py").write_text("more = 1\n", encoding="utf-8")
        ctx = self.cli("context", "R1", "--patch", "--path", "service.py")
        self.assertIn("+    return 20", ctx["patch"])
        self.assertEqual(self.git("diff", "--cached"), before)
        limited = self.cli("context", "R1", "--patch", "--max-bytes", 3)
        self.assertIsNone(limited["patch"])
        self.assertEqual(limited["file_count"], 2)

    def test_same_size_edit_with_preserved_mtime_is_captured(self):
        self.start()
        file = self.repo / "service.py"
        original = file.stat()
        self.source(2)
        os.utime(file, ns=(original.st_atime_ns, original.st_mtime_ns))
        for _ in range(3):
            ctx = self.cli("context", "R1", "--patch")
            self.assertIn("+    return 2", ctx["patch"])

    def test_monorepo_resume_and_path_filter_use_repository_root(self):
        mobile = self.repo / "apps" / "mobile"
        backend = self.repo / "services" / "http api"
        mobile.mkdir(parents=True)
        backend.mkdir(parents=True)
        app = mobile / "app.py"
        api = backend / "api.py"
        app.write_text("mobile = 1\n", encoding="utf-8")
        api.write_text("server = 1\n", encoding="utf-8")
        self.git("add", "apps", "services")
        self.git("commit", "-qm", "Monorepo baseline")
        self.start()
        app.write_text("mobile = 2\n", encoding="utf-8")
        api.write_text("server = 2\n", encoding="utf-8")
        root_context = self.cli("context", "R1")
        nested = self.cli("context", "R1", "--patch", "--path", "services/http api/api.py", cwd=mobile)
        self.assertEqual(nested["target"], root_context["target"])
        self.assertEqual(nested["file_count"], 2)
        self.assertIn("+server = 2", nested["patch"])
        self.assertNotIn("mobile = 2", nested["patch"])
        self.assertEqual(self.cli("resume", "R1", cwd=backend)["target"], root_context["target"])

    def test_split_index_and_linked_worktree_keep_staged_state(self):
        linked = self.root / "linked"
        self.git("worktree", "add", "--detach", str(linked), "HEAD")
        self.addCleanup(self.git, "worktree", "remove", "--force", str(linked))
        subprocess.check_call(["git", "config", "core.splitIndex", "true"], cwd=linked)
        self.cli("run", "LINK", "--ticket", self.ticket, "--author", "linked-author", cwd=linked)
        source = linked / "service.py"
        source.write_text("def total():\n    return 2\n", encoding="utf-8")
        subprocess.check_call(["git", "add", "service.py"], cwd=linked)
        before = subprocess.check_output(["git", "diff", "--cached"], cwd=linked)
        source.write_text("def total():\n    return 3\n", encoding="utf-8")
        patched = self.cli("context", "LINK", "--patch", cwd=linked)
        self.assertIn("+    return 3", patched["patch"])
        self.assertEqual(subprocess.check_output(["git", "diff", "--cached"], cwd=linked), before)
        self.assertEqual(self.git("status", "--short"), b"")

    def test_submodule_link_update_and_dirty_contents(self):
        source = self.root / "submodule-source"
        source.mkdir()
        subprocess.check_call(["git", "init", "-q"], cwd=source)
        (source / "component.txt").write_text("first\n", encoding="utf-8")
        subprocess.check_call(["git", "add", "component.txt"], cwd=source)
        identity = ["git", "-c", "user.name=LQH tests", "-c", "user.email=lqh@example.invalid"]
        subprocess.check_call([*identity, "commit", "-qm", "Submodule base"], cwd=source)
        self.git("-c", "protocol.file.allow=always", "submodule", "add", str(source), "modules/component")
        self.git("commit", "-qm", "Track submodule")
        self.start()
        module = self.repo / "modules" / "component"
        content = module / "component.txt"
        content.write_text("second\n", encoding="utf-8")
        self.assertIn("changes inside the submodule", self.cli("context", "R1", expect=1))
        subprocess.check_call([*identity, "commit", "-qam", "Update submodule"], cwd=module)
        context = self.cli("context", "R1", "--patch", "--path", "modules/component")
        self.assertEqual([entry["path"] for entry in context["files"]], ["modules/component"])
        self.assertIn("Subproject commit", context["patch"])
        self.assertEqual(self.git("diff", "--cached"), b"")

    def test_check_argv_and_usage_deduplication(self):
        self.start()
        self.source(2)
        self.assertIn("exact contract", self.cli("check", "R1", "test", "--", "git", expect=1))
        for _ in range(2):
            usage = self.cli("usage", "R1", "session-1", "--provider", "codex", "--tokens", 8000)
        self.assertEqual(usage["reported_tokens"], 8000)
        self.assertTrue(self.cli("resume", "R1")["budget_target_reached"])

    def test_installer_idempotent_and_preserves_conflicting_file(self):
        first = self.cli("install")
        self.assertEqual(len(first["installed"]), 21)
        self.assertEqual(first, self.cli("install"))
        entry = self.repo / ".claude/skills/lqh-review/SKILL.md"
        entry.write_text("keep this", encoding="utf-8")
        self.assertIn("different content", self.cli("install", expect=1))
        self.assertEqual(entry.read_text(encoding="utf-8"), "keep this")

    def test_review_context_suspected_and_promotion(self):
        origin = self.repo / "unchanged.py"
        origin.write_text("def callback():\n    pass\n", encoding="utf-8")
        self.git("add", "unchanged.py")
        self.git("commit", "-qm", "add a callback")
        self.start()
        self.source(2)
        self.run_check()
        finding = {**self.finding(), "state": "suspected", "evidence_level": 2,
                   "anchor": "context", "path": "unchanged.py", "line": 2}
        self.assertIn("related", self.cli("review", "R1", self.data(self.review([finding])), expect=1))
        finding["related"] = {"path": "service.py", "line": 2, "reason": "Changed return relies on callback"}
        self.cli("review", "R1", self.data(self.review([finding])))
        self.assertEqual(self.cli("gate", "R1", expect=2)["status"], "PENDING")
        finding.update(state="proven")
        self.assertIn("integer from 3", self.cli("review", "R1", self.data(self.review([finding])), expect=1))
        finding["evidence_level"] = 3
        self.cli("review", "R1", self.data(self.review([finding])))
        outcome = self.cli("gate", "R1", expect=2)
        self.assertEqual(outcome["status"], "BLOCKED")
        history = self.cli("show", "R1", "evidence")
        self.assertEqual(next(iter(history.values()))["review_history"][0]["findings"][0]["state"], "suspected")

    def test_dismiss_requires_artifact_and_checks_historical_content(self):
        self.start()
        self.source(2)
        self.run_check()
        self.cli("review", "R1", self.data(self.review([self.finding()])))
        dismissal = ("dismiss", "R1", "--reviewer", "reviewer-1", "--finding", "F1",
                     "--decision-by", "Lead", "--reason", "Fixture result", "--evidence-level", "4")
        self.assertIn("--artifact", self.cli(*dismissal, expect=2))
        self.assertIn("differs", self.cli(*dismissal, "--artifact", self.ticket, "--kind",
                                         "pre-existing", "--old-commit", "HEAD", expect=1))
        outcome = self.cli(*dismissal, "--artifact", self.ticket)
        self.assertEqual(outcome["artifact"]["sha256"], evidence.digest(self.ticket))
        self.assertEqual(self.cli("gate", "R1")["status"], "PASS")
        self.ticket.write_text("Changed artifact", encoding="utf-8")
        self.assertEqual(self.cli("gate", "R1", expect=2)["status"], "BLOCKED")

    def test_generated_patch_project_hash_and_lockfile(self):
        self.cli("init-knowledge")
        config = self.repo / ".qstack/config.json"
        config.write_text(json.dumps({"generated_paths": ["**/*.g.dart"],
                                      "high_risk_paths": ["src/**/*.policy"],
                                      "check_timeouts": {"test": 1}}), encoding="utf-8")
        self.git("add", ".qstack")
        self.git("commit", "-qm", "configure policy")
        self.start()
        self.source(2)
        for i in range(14):
            (self.repo / f"file{i}.g.dart").write_text("generated\n" * 40, encoding="utf-8")
        result = self.cli("context", "R1", "--patch")
        self.assertEqual(result["tier"], "fast")
        self.assertEqual(len(result["generated_paths"]), 14)
        self.assertNotIn("generated\n", result["patch"])
        (self.repo / "pubspec.lock").write_text("lock\n", encoding="utf-8")
        previous = self.cli("context", "R1")
        self.assertEqual(previous["tier"], "deep")
        (self.repo / ".qstack/knowledge/rules.md").write_text("A shared rule\n", encoding="utf-8")
        updated = self.cli("context", "R1")
        self.assertNotEqual(previous["target"]["knowledge_hash"], updated["target"]["knowledge_hash"])
        self.assertNotEqual(previous["target"]["fingerprint"], updated["target"]["fingerprint"])

    def test_deep_needs_providers_verified_coverage_and_known_issues(self):
        self.cli("init-knowledge")
        notes = self.repo / ".qstack/knowledge/known-issues.md"
        notes.write_text("# Known issues\n\n- LIMIT: Existing edge condition\n", encoding="utf-8")
        self.git("add", ".qstack")
        self.git("commit", "-qm", "record known issue")
        self.start(tier="deep")
        self.source(2)
        self.assertIn("passing declared check", self.cli("review", "R1", self.data(self.review()), expect=1))
        self.run_check()
        known = {"LIMIT": {"status": "not-affected", "evidence_level": 3, "evidence": "Traced fixture"}}
        first = self.review()
        first["known_issues"] = known
        self.cli("review", "R1", self.data(first))
        second = self.review(reviewer="same-provider")
        second["known_issues"] = known
        self.cli("review", "R1", self.data(second))
        reasoning = self.review(reviewer="reasoning", status="covered-by-reasoning", provider="claude")
        reasoning["known_issues"] = known
        self.cli("review", "R1", self.data(reasoning))
        self.cli("review", "R1", self.data(self.review(reviewer="without-issues", provider="claude")))
        self.assertEqual(self.cli("gate", "R1", expect=2)["status"], "PENDING")
        complete = self.review(reviewer="verified", provider="claude")
        complete["known_issues"] = known
        self.cli("review", "R1", self.data(complete))
        self.assertEqual(self.cli("gate", "R1")["providers"], ["claude", "codex"])

    def test_bug_runs_candidate_overlay_on_base(self):
        test_script = self.repo / "check.py"
        self.argv = [sys.executable, "check.py"]
        self.contract.update(kind="bug", checks={"test": {"kind": "regression", "argv": self.argv,
                                                        "regression_paths": ["check.py"]}})
        self.start()
        test_script.write_text("from service import total\nassert total() == 2\n", encoding="utf-8")
        self.source(2)
        self.run_check()
        self.cli("review", "R1", self.data(self.review()))
        self.assertIn("regression check failing on base", " ".join(self.cli("gate", "R1", expect=2)["missing"]))
        result = self.cli("check", "R1", "test", "--on", "base", "--", *self.argv, expect=1)
        self.assertEqual(result["outcome"], "exited")
        self.assertIn("AssertionError", result["output_tail"])
        self.assertEqual(self.cli("gate", "R1")["status"], "PASS")
        self.assertEqual(self.git("worktree", "list", "--porcelain").count(b"worktree "), 1)

    def test_device_result_tracks_build_and_hashes(self):
        self.contract["device-checks"] = {
            "device": {"skill": "verify-app", "steps": "Run fixture", "expect": "Two", "uploads": "blocked"}
        }
        self.contract["criteria"][0]["checks"] = ["device"]
        self.start()
        self.source(2)
        self.run_check()
        logs = self.root / "logs"
        logs.mkdir()
        report = logs / "device.log"
        report.write_text("Observed result: two\n", encoding="utf-8")
        build = "a" * 64
        record = ("device-result", "R1", "device", "--artifact", logs, "--build-hash", build)
        self.assertIn("Confirm cleanup", self.cli(*record, expect=1))
        self.cli(*record, "--cleanup-confirmed")
        review = self.review()
        review["coverage"]["AC1"]["check"] = "device"
        self.cli("review", "R1", self.data(review))
        self.assertEqual(self.cli("gate", "R1", "--build-hash", build)["status"], "PASS")
        self.assertEqual(self.cli("gate", "R1", "--build-hash", "b" * 64, expect=2)["status"], "PENDING")
        report.write_text("Log changed\n", encoding="utf-8")
        self.assertEqual(self.cli("gate", "R1", expect=2)["status"], "PENDING")

    def test_quote_lenses_and_scope(self):
        self.contract.update(kind="migration", allowed_paths=["service.py"])
        self.start(tier="deep")
        invalid = {**self.contract, "criteria": [{**self.contract["criteria"][0], "source_quote": "Made up"}]}
        self.assertIn("absent", self.cli("contract", "R1", self.data(invalid), expect=1))
        self.source(2)
        (self.repo / "unrelated.py").write_text("pass\n", encoding="utf-8")
        self.run_check()
        review = self.review()
        review["lenses"]["V1"]["status"] = "not-applicable"
        self.assertIn("applies to migrations", self.cli("review", "R1", self.data(review), expect=1))
        review["lenses"]["V1"]["status"] = "checked"
        self.cli("review", "R1", self.data(review))
        self.cli("review", "R1", self.data(self.review(reviewer="second", provider="claude")))
        status = self.cli("gate", "R1", expect=2)
        self.assertEqual(status["out_of_scope"], ["unrelated.py"])
        self.cli("accept-scope", "R1", "--decision-by", "Owner", "--reason", "Fixture expansion")
        self.assertEqual(self.cli("gate", "R1")["status"], "PASS")
        self.source(3)
        self.assertIsNone(self.cli("gate", "R1", expect=2)["scope_acceptance"])

    def test_lesson_before_pass_and_idempotent_promotion(self):
        self.start()
        note = self.root / "lesson.md"
        note.write_text("Check the restart path with a synthetic fixture.", encoding="utf-8")
        result = self.cli("learn", "R1", note, "--source", "review-miss", "--route", "knowledge")
        promote = ("learn", "R1", "--promote", result["lesson"]["id"])
        self.assertIn("+Check the restart path", self.cli(*promote)["diff"])
        self.assertEqual(self.cli(*promote)["status"], "already-promoted")
        follow_up = self.cli("learn", "R1", note, "--source", "wasted-work", "--route", "check")
        self.assertEqual(self.cli("learn", "R1", "--promote", follow_up["lesson"]["id"])["status"],
                         "action-needed")

    def test_legacy_reviews_remain_readable_as_reasoning(self):
        self.start()
        self.source(2)
        self.run_check()
        fingerprint = self.cli("context", "R1")["target"]["fingerprint"]
        with state.database(self.repo, write=True) as db:
            task = state.load(db, "R1")
            task["evidence"][fingerprint]["reviews"]["legacy"] = {
                "reviewer": "legacy", "scope": "fixture", "fingerprint": fingerprint,
                "coverage": {"AC1": {"status": "covered", "evidence": "Old reasoning"}},
                "findings": [],
            }
            state.save(db, task)
        self.assertEqual(self.cli("gate", "R1")["coverage_by_reasoning"], {"legacy": ["AC1"]})
        self.assertEqual(self.cli("show", "R1", "evidence")[fingerprint]["reviews"]["legacy"]["coverage"]
                         ["AC1"]["status"], "covered")

    def test_redmine_offline_input(self):
        issue = {"issue": {"id": 42, "subject": "Queue bug", "description": "D",
                           "journals": [{"id": 77, "notes": "Expected behavior"}],
                           "attachments": [{"filename": "screen.png", "content_url": "https://example.invalid"}]}}
        self.cli("run", "R42", "--redmine", 42, "--issue-json", self.data(issue), "--author", "A")
        ticket = self.cli("show", "R42", "ticket")
        self.assertEqual(ticket["notes"][0]["id"], 77)
        self.assertEqual(ticket["attachment_names"], ["screen.png"])
        self.assertNotIn("content_url", str(ticket))

    def test_snapshot_accepts_ignored_workspace_and_keeps_nested_changes(self):
        (self.repo / ".gitignore").write_text("/.lqh/\n", encoding="utf-8")
        nested = self.repo / "module" / ".lqh"
        nested.mkdir(parents=True)
        config = nested / "config.txt"
        config.write_text("tracked baseline\n", encoding="utf-8")
        self.git("add", ".gitignore", "module/.lqh/config.txt")
        self.git("commit", "-qm", "Ignore root QStack state and track module config")
        self.start()
        config.write_text("tracked edit\n", encoding="utf-8")
        (nested / "new.txt").write_text("untracked edit\n", encoding="utf-8")
        context = self.cli("context", "R1")
        self.assertEqual([entry["path"] for entry in context["files"]],
                         ["module/.lqh/config.txt", "module/.lqh/new.txt"])


class RedmineTests(unittest.TestCase):
    @patch.dict(os.environ, {"LQH_REDMINE_URL": "https://redmine.example.invalid/work", "LQH_REDMINE_API_KEY": "fake"})
    @patch("lqh.redmine.build_opener")
    def test_api_get_header_and_journals(self, opener):
        call = opener.return_value.open
        call.return_value.__enter__.return_value.read.return_value = b'{"issue":{"id":42,"subject":"Bug"}}'
        self.assertEqual(redmine.fetch(42)["title"], "Bug")
        request = call.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(request.get_header("X-redmine-api-key"), "fake")
        self.assertIn("/work/issues/42.json?include=journals,attachments", request.full_url)
        self.assertIsNone(redmine.NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.invalid"))

    @patch.dict(os.environ, {"LQH_REDMINE_URL": "http://redmine.example.invalid", "LQH_REDMINE_API_KEY": "fake"})
    def test_api_rejects_insecure_base(self):
        with self.assertRaises(LqhError):
            redmine.fetch(42)
