"""Offline checks for ambiguous callers and overlapping archive writes."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from zipfile import ZipFile, is_zipfile

from examples import review_benchmark
from lqh.repository import git

SOURCE = Path(__file__).resolve().parents[1]


class ReviewFollowupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.cases = review_benchmark.corpus(review_benchmark.FOLLOW_UP_CORPUS)
        self.env = {**os.environ, "PYTHONPATH": str(SOURCE), "PYTHONDONTWRITEBYTECODE": "1"}

    def cli(self, repo, *args, code=0):
        result = subprocess.run([sys.executable, "-m", "lqh", *map(str, args)], cwd=repo,
                                env=self.env, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def write(self, path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_followup_prompts_hide_labels_and_distinguish_caller_evidence(self):
        unknown = self.cases["QS28"]
        known = self.cases["QS29"]
        self.assertEqual(unknown["files"], known["files"])
        self.assertEqual(review_benchmark.prompt(unknown, "full"), review_benchmark.prompt(known, "full"))
        hidden, _ = review_benchmark.prompt(unknown, "full", include_context=True)
        visible, _ = review_benchmark.prompt(known, "full", include_context=True)
        self.assertNotIn("return run_forever(cmd)", hidden)
        self.assertIn("return run_forever(cmd)", visible)
        self.assertNotIn(known["labels"][0]["impact"], visible)
        self.assertNotIn("expected_gate", visible)

    def test_caller_reachability_decides_pending_or_blocked(self):
        for case_id, status, level in (("QS28", "suspected", 2), ("QS29", "proven", 3)):
            with self.subTest(case=case_id):
                case = self.cases[case_id]
                file = case["files"][0]
                repo = self.root / case_id
                repo.mkdir()
                git(repo, "init", "-q")
                self.write(repo / file["path"], file["before"])
                for entry in case.get("context", []):
                    self.write(repo / entry["path"], entry["content"])
                git(repo, "add", ".")
                git(repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "commit", "-qm", "Synthetic base")
                ticket = self.write(self.root / f"{case_id}.md", case["ticket"])
                check = [sys.executable, "-c", "from inspect import signature; "
                         "from capture.runner import run_forever; "
                         "assert tuple(signature(run_forever).parameters) == ('cmd', 'restart_log')"]
                self.cli(repo, "run", "T", "--ticket", ticket, "--author", "fixture-author", "--tier", "fast")
                contract = {"goal": "Record worker restart reason", "checks": {"signature": check},
                            "criteria": [{"id": "AC1", "behavior": "Runner accepts a restart log",
                                          "source": "Ticket", "source_quote": case["ticket"],
                                          "checks": ["signature"]}]}
                self.cli(repo, "contract", "T", self.write(self.root / f"{case_id}-contract.json", json.dumps(contract)))
                self.write(repo / file["path"], file["after"])
                self.cli(repo, "check", "T", "signature", "--", *check)
                view = self.cli(repo, "context", "T")
                detail = "The candidate requires restart_log. The launch call site is absent."
                if case.get("context"):
                    call = subprocess.run(
                        [sys.executable, "-c", "from capture.entrypoint import start; start(['unused'])"],
                        cwd=repo, env=self.env, capture_output=True, text=True, timeout=5)
                    self.assertEqual(call.returncode, 1)
                    self.assertIn("missing 1 required positional argument: 'restart_log'", call.stderr)
                    detail = "Unchanged capture/entrypoint.py calls run_forever(cmd) and raises TypeError."
                review = {"reviewer": "fixture-reviewer", "provider": "codex", "model": "fixture",
                          "fingerprint": view["target"]["fingerprint"], "scope": "Capture launch API",
                          "coverage": {"AC1": {"status": "covered", "check": "signature", "evidence_level": 4,
                                               "evidence": "Fixture check verified the current signature."}},
                          "findings": [{"id": "F1", "severity": "blocker", "state": status,
                                        "evidence_level": level, "path": file["path"], "line": 4,
                                        "trigger": "An entry point calls run_forever with the old signature.",
                                        "impact": "Argument binding fails before worker launch.",
                                        "evidence": detail}]}
                self.cli(repo, "review", "T", self.write(self.root / f"{case_id}-review.json", json.dumps(review)))
                gate = self.cli(repo, "gate", "T", code=2)
                self.assertEqual(gate["status"], case["expected_gate"])
                self.assertEqual(len(gate["blockers"]), int(status == "proven"))
                self.assertEqual(len(gate["suspected"]), int(status == "suspected"))

    def archive_namespace(self, case_id):
        case = self.cases[case_id]
        namespace = {}
        for entry in case["files"] + case["context"]:
            source = entry.get("after", entry.get("content"))
            exec(compile(source, entry["path"], "exec"), namespace)
        return namespace

    def test_single_writer_hides_temporary_zip_until_publication(self):
        api = self.archive_namespace("QS30")
        source = self.write(self.root / "entry.txt", "fixture")

        def entries():
            self.assertTrue((self.root / ".pending-result.zip.part").exists())
            self.assertEqual(api["ready"](self.root), [])
            yield source

        api["write"](self.root, "result.zip", entries())
        result = self.root / "result.zip"
        self.assertEqual(api["ready"](self.root), [result])
        with ZipFile(result) as archive:
            self.assertEqual(archive.read(source.name), b"fixture")

    @unittest.skipUnless(os.name == "posix", "This scenario relies on POSIX renaming an open file.")
    def test_overlapping_same_name_exposes_incomplete_zip(self):
        api = self.archive_namespace("QS31")
        source = self.write(self.root / "entry.txt", "fixture")
        result = self.root / "result.zip"
        observations = []

        def overlap(partial, final):
            # Interleave the writes at ZIP open and rename with no timing dependency.
            self.assertEqual(api["ready"](self.root), [])
            with ZipFile(partial, "w"):
                os.replace(partial, final)
                observations.append((api["ready"](self.root), final.stat().st_size, is_zipfile(final)))

        api["os"] = SimpleNamespace(replace=overlap)
        api["write"](self.root, result.name, [source])
        self.assertEqual(observations, [([result], 0, False)])
