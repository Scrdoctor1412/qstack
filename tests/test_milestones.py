import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from examples import review_benchmark
from lqh import agent, state
from lqh.repository import LqhError

SOURCE = Path(__file__).resolve().parents[1]
REPORT = {
    "scope": "service.py", "coverage": {"AC1": {"status": "covered", "evidence": "Fixture check passed",
                                               "evidence_level": 4, "check": "check"}},
    "findings": [], "lenses": {lens: {"status": "checked", "evidence": "Reviewed fixture"}
                              for lens in ("V2", "V5", "V7")},
}


class BenchmarkTests(unittest.TestCase):
    def test_blind_prompts_and_paired_scoring(self):
        cases = review_benchmark.corpus()
        self.assertEqual(len(cases), 27)
        for case in cases.values():
            all_prompt, all_bytes = review_benchmark.prompt(case, "full")
            selected, selected_bytes = review_benchmark.prompt(case, "selected")
            self.assertGreaterEqual(all_bytes, selected_bytes)
            self.assertNotIn("matched_labels", all_prompt)
            for label in case["labels"]:
                self.assertNotIn(label["impact"], selected)
            for context in case.get("context", []):
                self.assertNotIn(context["content"], all_prompt)
        common = {"provider": "fixture", "model": "fixture-model", "profile": "same",
                  "false_positives": 0, "seconds": 1.0}
        results = [
            {**common, "case": "QS14", "variant": "full", "matched_labels": ["F1"], "gate": "BLOCKED", "tokens": 200},
            {**common, "case": "QS14", "variant": "selected", "matched_labels": [], "gate": "PASS", "tokens": None},
        ]
        stats = review_benchmark.score(cases, results)
        self.assertEqual(stats["paired_cases"], ["QS14"])
        self.assertEqual(stats["variants"]["full"]["recall"], 1)
        self.assertEqual(stats["variants"]["selected"]["false_green"]["cases"], ["QS14"])
        self.assertEqual(stats["variants"]["full"]["measurements"]["tokens"]["samples"], 0)
        self.assertIsNone(stats["variants"]["selected"]["precision"])
        missing = [
            {**results[0], "case": "QS04", "gate": "PASS"},
            {**results[1], "case": "QS04", "gate": None},
        ]
        paired = review_benchmark.score(cases, results + missing)
        for name in ("full", "selected"):
            sample = paired["variants"][name]["false_green"]
            self.assertEqual(sample["observed_blocking_cases"], 1)
            self.assertEqual(sample["missing_gate_cases"], ["QS04"])
        with self.assertRaisesRegex(ValueError, "same provider"):
            review_benchmark.score(cases, [results[0], {**results[1], "model": "different"}])

    def test_provider_envelopes(self):
        report = json.dumps(REPORT)
        codex = "\n".join(map(json.dumps, [
            {"type": "thread.started", "thread_id": "codex-id"},
            {"type": "item.completed", "item": {"type": "agent_message", "text": report}},
            {"type": "turn.completed", "usage": {"input_tokens": 15, "cached_input_tokens": 5, "output_tokens": 2}},
        ]))
        report2, usage, session = agent.parse_output("codex", codex)
        self.assertEqual((report2, usage, session),
                         (REPORT, {"input_tokens": 15, "cached_input_tokens": 5, "output_tokens": 2}, "codex-id"))
        self.assertEqual(agent.parse_output("claude", json.dumps({"result": report, "session_id": "claude-id"})),
                         (REPORT, {}, "claude-id"))
        agy = {"event": "result", "result": {"status": "SUCCESS", "response": report, "conversation_id": "agy-id",
                                             "usage": {"total_tokens": 25}}}
        self.assertEqual(agent.parse_output("antigravity", json.dumps(agy)),
                         (REPORT, {"total_tokens": 25}, "agy-id"))
        _, line = agent.command("antigravity", "agy", None, "prompt")
        self.assertEqual(json.loads(line)["message"]["content"], "prompt")

    def test_reviewer_agreement_pairs_only_matching_cases_and_variants(self):
        case = review_benchmark.corpus()
        template = {"provider": "fixture", "model": "fixture-model", "profile": "same",
                    "false_positives": 0, "gate": None, "variant": "full", "matched_labels": []}
        first = [
            {**template, "case": "QS01"},
            {**template, "case": "QS04", "matched_labels": ["F1"]},
            {**template, "case": "QS05", "variant": "selected"},
        ]
        second = [{**template, "case": "QS04"}, {**template, "case": "QS01"}]
        result = review_benchmark.agreement(case, first, second)
        self.assertEqual(result["compared_runs"], 2)
        self.assertEqual(result["exact_match_rate"], .5)
        self.assertEqual(result["label_overlap"], 0)
        self.assertEqual(result["runs"][1]["first_only"], ["F1"])
        self.assertEqual(result["missing_peer"], [{"case": "QS05", "variant": "selected"}])
        self.assertEqual(len(result["missing_both"]), 51)
        self.assertIn({"case": "QS02", "variant": "full"}, result["missing_both"])
        self.assertIsNone(review_benchmark.agreement(case, first[:1], second[1:])["label_overlap"])

    def test_local_process_and_run_lock(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root)
            state.init(source)
            with agent.job_lock(source, "T", "one"):
                with self.assertRaisesRegex(LqhError, "already active"):
                    with agent.job_lock(source, "T", "one"):
                        self.fail("The active lock was acquired twice")
            with agent.job_lock(source, "T-a", "b"), agent.job_lock(source, "T", "a-b"):
                self.assertTrue(source.exists())
            with agent.job_lock(source, "T", "one"):
                echo = [sys.executable, "-c", "import sys; print(sys.stdin.read())"]
                status, code, output = agent.invoke(echo, "prompt", 5, lambda: False)
                self.assertEqual((status, code, output.strip()), ("completed", 0, "prompt"))
                hang = [sys.executable, "-c", "import time; time.sleep(5)"]
                self.assertEqual(agent.invoke(hang, "", .1, lambda: False)[0], "timed-out")

    def test_stop_cleans_up_spawned_process_tree(self):
        with tempfile.TemporaryDirectory() as sandbox:
            root = Path(sandbox)
            heartbeat = root / "heartbeat"
            stop_fixture = root / "stop-fixture"
            worker = """
import sys
import time
from pathlib import Path

heartbeat, stop = map(Path, sys.argv[1:])
while not stop.exists():
    with heartbeat.open("ab") as stream:
        stream.write(b"x")
    time.sleep(.03)
"""
            provider = "import subprocess, sys; subprocess.run([sys.executable, '-c', *sys.argv[1:]], check=True)"
            command = [sys.executable, "-c", provider, worker, str(heartbeat), str(stop_fixture)]

            def worker_started():
                return heartbeat.exists() and heartbeat.stat().st_size > 0

            try:
                status, _, _ = agent.invoke(command, "", 15, worker_started)
                self.assertEqual(status, "stopped")
                self.assertTrue(worker_started())
                count = heartbeat.stat().st_size
                time.sleep(.25)
                self.assertEqual(heartbeat.stat().st_size, count)
            finally:
                stop_fixture.touch()


@unittest.skipIf(os.name == "nt", "The provider process fixture uses a POSIX executable script")
class AgentLifecycleTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.output = self.root / "count"
        self.fixture = self.root / "codex-fixture"
        self.env = {**os.environ, "PYTHONPATH": str(SOURCE), "PYTHONDONTWRITEBYTECODE": "1",
                    "LQH_REDMINE_API_KEY": "fixture-key", "LQH_CI_SIGNING_KEY": "fixture-signing-key"}
        self.git("init", "-q")
        self.source = self.repo / "service.py"
        self.source.write_text("def total():\n    return 1\n")
        self.git("add", "service.py")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "baseline")
        ticket = self.root / "ticket.md"
        ticket.write_text("Return two.")
        contract = self.root / "contract.json"
        self.check = [sys.executable, "-c", "from service import total; assert total() == 2"]
        contract.write_text(json.dumps({"goal": "Return two", "criteria": [
            {"id":"AC1", "source":"ticket", "source_quote":"Return two.", "behavior":"returns two", "checks":["check"]}],
            "checks":{"check":self.check}}))
        self.cli("run", "T", "--ticket", str(ticket), "--author", "author")
        self.cli("contract", "T", str(contract))
        self.source.write_text("def total():\n    return 2\n")
        self.cli("check", "T", "check", "--", *self.check)

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo)

    def cli_args(self, *args):
        return [sys.executable, "-m", "lqh", *map(str, args)]

    def cli(self, *args, expected=0):
        completed = subprocess.run(self.cli_args(*args), cwd=self.repo, env=self.env,
                                   text=True, capture_output=True, timeout=10)
        self.assertEqual(completed.returncode, expected, completed.stdout + completed.stderr)
        return json.loads(completed.stdout) if completed.stdout else completed.stderr

    def binary(self, prelude=""):
        fixture = f"""#!{sys.executable}
import json, os, sys, time
from pathlib import Path
assert "LQH_REDMINE_API_KEY" not in os.environ
assert "LQH_CI_SIGNING_KEY" not in os.environ
prompt = sys.stdin.read()
assert "service.py" in prompt
shape = json.loads(prompt.split("Response shape:\\n", 1)[1].split("\\n", 1)[0])
assert isinstance(shape["scope"], str)
assert set(shape["coverage"]) == {{"AC1"}}
assert shape["coverage"]["AC1"]["check"] == "check"
assert shape["coverage"]["AC1"]["evidence_level"] == 4
assert set(shape["lenses"]) == {{f"V{{n}}" for n in range(1, 9)}}
assert shape["known_issues"] == {{}}
assert shape["findings"] == []
assert 'side "before" or "after"' in prompt
assert "severity note with state note" in prompt
assert "A hypothetical call alone does not establish reachability." in prompt
count = Path({str(self.output)!r})
n = int(count.read_text()) + 1 if count.exists() else 1
count.write_text(str(n))
{prelude}
print(json.dumps({{"type":"thread.started", "thread_id":"test"}}))
print(json.dumps({{"type":"item.completed","item":{{"type":"agent_message","text":{json.dumps(REPORT)!r}}}}}))
print(json.dumps({{"type":"turn.completed","usage":{{"input_tokens":10,"output_tokens":2}}}}))
"""
        self.fixture.write_text(fixture)
        self.fixture.chmod(0o700)

    def args(self, run_id, *extra):
        return ("run-agent", "T", run_id, "--provider", "codex", "--reviewer", "reviewer",
                "--executable", self.fixture, *extra)

    def test_retry_review_and_idempotence(self):
        self.binary("if n == 1: sys.exit(75)")
        result = self.cli(*self.args("trial", "--retries", 1))
        self.assertEqual([item["status"] for item in result["attempts"]], ["transient", "completed"])
        self.assertEqual(result["usage"], {"input_tokens": 10, "output_tokens": 2})
        self.assertEqual(self.cli("gate", "T")["status"], "PASS")
        self.assertEqual(self.cli(*self.args("trial")), result)
        self.assertEqual(self.output.read_text(), "2")

    def test_partial_patch_cannot_satisfy_full_review_coverage(self):
        (self.repo / "other.py").write_text("value = 2\n")
        self.cli("check", "T", "check", "--", *self.check)
        self.binary()
        preview = self.cli(*self.args("preview", "--path", "service.py"))
        self.assertFalse(preview["review_recorded"])
        self.assertEqual(self.cli("gate", "T", expected=2)["reviewer_ids"], [])
        complete = self.cli(*self.args("complete"))
        self.assertTrue(complete["review_recorded"])
        self.assertEqual(self.cli("gate", "T")["status"], "PASS")

    def test_agent_shares_only_requested_current_check_output(self):
        contract = self.root / "contract.json"
        data = json.loads(contract.read_text())
        diagnostic = [sys.executable, "-c", "print('x' * 5000); print(chr(122) * 5); raise SystemExit(1)"]
        data["checks"]["diagnostic"] = diagnostic
        contract.write_text(json.dumps(data))
        self.cli("contract", "T", contract)
        self.cli("check", "T", "check", "--", *self.check)
        self.cli("check", "T", "diagnostic", "--", *diagnostic, expected=1)

        self.binary("assert 'check_observations' not in prompt and 'zzzzz' not in prompt")
        self.cli(*self.args("without-output"))

        self.binary(r"""
inputs = json.loads(prompt.split("Review input:\n", 1)[1].split("\n", 1)[0])
assert set(inputs["check_observations"]) == {"diagnostic"}
result = inputs["check_observations"]["diagnostic"]
assert result["outcome"] == "exited" and result["exit_code"] == 1
assert result["truncated"] and result["output_tail"].endswith("zzzzz\n")
assert len(result["output_tail"]) == 4096
assert "diagnostic" not in inputs["passing_checks"]
""")
        self.cli(*self.args("with-output", "--check-output", "diagnostic", "--check-output", "diagnostic"))

        self.source.write_text("def total():\n    return 3\n")
        error = self.cli(*self.args("stale-output", "--check-output", "diagnostic"), expected=1)
        self.assertIn("No candidate check result for 'diagnostic'", error)

    def test_timeout_resume_and_authentication(self):
        self.binary("if n == 1: time.sleep(10)")
        failed = self.cli(*self.args("trial", "--timeout", 1), expected=1)
        self.assertEqual(failed["status"], "timed-out")
        self.assertEqual(self.cli(*self.args("trial", "--resume"))["status"], "completed")
        self.binary("print('Authentication required', file=sys.stderr); sys.exit(1)")
        result = self.cli(*self.args("auth", "--retries", 2), expected=1)
        self.assertEqual(result["status"], "login-required")
        self.assertEqual(len(result["attempts"]), 1)

    def test_stop_and_concurrent_resume(self):
        self.binary("time.sleep(10)")
        with subprocess.Popen(self.cli_args(*self.args("stoppable")), cwd=self.repo, env=self.env,
                              text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            try:
                deadline = time.monotonic() + 5
                while not self.output.exists() and time.monotonic() < deadline:
                    time.sleep(.05)
                self.assertTrue(self.output.exists())
                self.assertIn("already active", self.cli(*self.args("stoppable", "--resume"), expected=1))
                self.assertTrue(self.cli("stop-agent", "T", "stoppable")["stop_requested"])
                out, err = child.communicate(timeout=5)
                self.assertEqual(child.returncode, 1, err)
                self.assertEqual(json.loads(out)["status"], "stopped")
            finally:
                if child.poll() is None:
                    child.kill()
        self.assertEqual(self.cli("agent-status", "T", "stoppable")["status"], "stopped")

    def test_changed_candidate_rejects_review(self):
        self.binary(f"Path({str(self.source)!r}).write_text('def total():\\n    return 3\\n')")
        failed = self.cli(*self.args("stale"), expected=1)
        self.assertEqual(failed["status"], "review-rejected")
        self.assertIn("changed", failed["error"])
        self.assertEqual(self.cli("gate", "T", expected=2)["reviewer_ids"], [])
