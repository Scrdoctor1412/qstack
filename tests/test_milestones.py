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

    def test_scoring_one_variant_uses_its_own_gate_and_measurements(self):
        cases = review_benchmark.corpus()
        row = {"case": "QS14", "variant": "full", "provider": "fixture", "model": "test",
               "profile": "same", "matched_labels": [], "false_positives": 0, "gate": "PASS", "tokens": 200}
        self.assertEqual(review_benchmark.score(cases, [row])["paired_cases"], [])
        result = review_benchmark.score(cases, [row], single_variant="full")
        self.assertEqual(result["scored_cases"], ["QS14"])
        self.assertEqual(set(result["variants"]), {"full"})
        full = result["variants"]["full"]
        self.assertEqual(full["false_green"]["cases"], ["QS14"])
        self.assertEqual(full["measurements"]["tokens"]["median"], 200)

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

    def binary(self, prelude="", *, response=REPORT, verification=False, triage=False):
        fixture = f"""#!{sys.executable}
import json, os, sys, time
from pathlib import Path
assert "LQH_REDMINE_API_KEY" not in os.environ
assert "LQH_CI_SIGNING_KEY" not in os.environ
prompt = sys.stdin.read()
assert "service.py" in prompt
if {verification!r}:
    inputs = json.loads(prompt.split("Review input:\\n", 1)[1].split("\\n", 1)[0])
    assert inputs["finding"]["id"] == "F1"
    assert set(inputs["check_observations"]) == {{"check"}}
    assert "An unrelated issue" not in prompt
elif {triage!r}:
    inputs = json.loads(prompt.split("Review input:\\n", 1)[1].split("\\n", 1)[0])
    assert [f["id"] for f in inputs["findings"]] == ["F1", "F2"]
    assert "deployment unknowns separately" in prompt
    assert "distinguish the stated requirement and explicitly supplied trigger from extra assumptions" in prompt
    assert "If the triggering unchanged caller is absent, use needs-evidence and identify it." in prompt
    assert "keep only the single strongest representative and mark the duplicates out-of-scope" in prompt
    assert "pre-existing behavior identical before the diff that do not violate a stated criterion" in prompt
else:
    shape = json.loads(prompt.split("Response shape:\\n", 1)[1].split("\\n", 1)[0])
    assert isinstance(shape["scope"], str)
    assert set(shape["coverage"]) == {{"AC1"}}
    assert shape["coverage"]["AC1"]["status"] == "gap"
    assert "check" not in shape["coverage"]["AC1"]
    assert "A passing check name or exit status alone does not establish coverage." in prompt
    assert set(shape["lenses"]) == {{f"V{{n}}" for n in range(1, 9)}}
    assert shape["known_issues"] == {{}}
    assert shape["findings"] == []
    assert 'side "before" or "after"' in prompt
    assert "severity note with state note" in prompt
    assert "A hypothetical call alone does not establish reachability." in prompt
    assert "Consolidate consequences that share the same root cause" in prompt
    assert "Report a blocker only for defects introduced by the diff" in prompt
count = Path({str(self.output)!r})
n = int(count.read_text()) + 1 if count.exists() else 1
count.write_text(str(n))
{prelude}
print(json.dumps({{"type":"thread.started", "thread_id":"test"}}))
print(json.dumps({{"type":"item.completed","item":{{"type":"agent_message","text":{json.dumps(response)!r}}}}}))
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

    def test_agent_can_expand_diff_context_without_expanding_changed_scope(self):
        tail = "\n" * 7 + "NEARBY_CONTEXT_SENTINEL = True\n"
        self.source.write_text("def total():\n    return 1\n" + tail)
        self.git("add", "service.py")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "Baseline with nearby context")
        self.cli("run", "W", "--ticket", self.root / "ticket.md", "--author", "author")
        self.cli("contract", "W", self.root / "contract.json")
        self.source.write_text("def total():\n    return 2\n" + tail)
        self.cli("check", "W", "check", "--", *self.check)

        def run(run_id, *options, expected=0):
            return self.cli("run-agent", "W", *self.args(run_id, *options)[2:], expected=expected)

        self.binary("assert 'NEARBY_CONTEXT_SENTINEL' not in prompt and 'trace the affected behavior' not in prompt")
        run("normal")
        self.binary(r"""
assert '\n NEARBY_CONTEXT_SENTINEL = True' in prompt
assert 'trace the affected behavior' in prompt
""")
        self.assertTrue(run("expanded", "--context-lines", "12", "--trace-failures")["review_recorded"])
        self.assertIn("--context-lines must be non-negative", run("bad", "--context-lines", "-1", expected=1))

    def test_verify_finding_preserves_the_rest_of_the_review(self):
        finding = {"id": "F1", "severity": "blocker", "state": "suspected", "evidence_level": 2,
                   "path": "service.py", "line": 2, "trigger": "Fixture calls total",
                   "impact": "Fixture observes a changed value", "evidence": "Caller needs confirmation"}
        other = {**finding, "id": "F2", "state": "note", "severity": "note",
                 "evidence_level": 1, "evidence": "An unrelated issue"}
        self.binary(response={**REPORT, "findings": [finding, other]})
        first = self.cli(*self.args("initial"))["review"]
        self.assertEqual(self.cli("gate", "T", expected=2)["status"], "PENDING")
        options = ("--verify-finding", "F1", "--check-output", "check")

        self.binary(response={"state": "suspected", "evidence": "Still need caller"}, verification=True)
        uncertain = self.cli(*self.args("uncertain", *options))
        self.assertFalse(uncertain["review_recorded"])
        self.assertEqual(uncertain["review"], first)

        self.binary(response={"state": "proven", "evidence": "Fixture check reached the caller",
                              "line": 8}, verification=True)
        rejected = self.cli(*self.args("bad-anchor", *options), expected=1)
        self.assertEqual(rejected["status"], "review-rejected")

        self.binary(response={"state": "proven", "evidence": "The check calls total and sees the changed value"},
                    verification=True)
        upgraded = self.cli(*self.args("confirmed", *options))
        self.assertTrue(upgraded["review_recorded"])
        self.assertEqual(upgraded["review"]["findings"][0],
                         {**first["findings"][0], "state": "proven", "evidence_level": 3,
                          "evidence": "The check calls total and sees the changed value"})
        self.assertEqual(upgraded["review"]["findings"][1], first["findings"][1])
        self.assertEqual(upgraded["review"]["coverage"], first["coverage"])
        self.assertEqual(self.cli("gate", "T", expected=2)["status"], "BLOCKED")
        self.assertEqual(self.cli(*self.args("confirmed", *options)), upgraded)

    def test_review_triage_is_advisory_and_cannot_change_gate_findings(self):
        observation = self.root / "observed.txt"
        observation.write_text("initial output")
        contract = self.root / "contract.json"
        data = json.loads(contract.read_text())
        diagnostic = [sys.executable, "-c",
                      f"from pathlib import Path; print(Path({str(observation)!r}).read_text())"]
        data["checks"]["diagnostic"] = diagnostic
        contract.write_text(json.dumps(data))
        self.cli("contract", "T", contract)
        self.cli("check", "T", "check", "--", *self.check)
        self.cli("check", "T", "diagnostic", "--", *diagnostic)
        finding = {"id": "F1", "severity": "blocker", "state": "proven", "evidence_level": 3,
                   "path": "service.py", "line": 2, "trigger": "Fixture calls total",
                   "impact": "Fixture observes a changed value", "evidence": "Fixture called total"}
        other = {**finding, "id": "F2", "state": "suspected", "evidence_level": 2,
                 "evidence": "Caller needs confirmation"}
        self.binary(response={**REPORT, "findings": [finding, other]})
        original = self.cli(*self.args("initial"))["review"]
        gate = self.cli("gate", "T", expected=2)
        self.assertEqual(gate["status"], "BLOCKED")

        decisions = {"F1": {"disposition": "out-of-scope", "reason": "Needs human review of scope"},
                     "F2": {"disposition": "needs-evidence", "reason": "No caller was shown"}}
        self.binary(response={"decisions": {"F1": decisions["F1"]}}, triage=True)
        rejected = self.cli(*self.args("incomplete-triage", "--triage-review"), expected=1)
        self.assertEqual(rejected["status"], "review-rejected")
        self.assertIn("every original finding ID", rejected["error"])

        self.binary(response={"decisions": decisions}, triage=True)
        result = self.cli(*self.args("triage", "--triage-review"))
        self.assertFalse(result["review_recorded"])
        self.assertEqual(result["triage"], decisions)
        self.assertEqual(result["review"], original)
        self.assertEqual(self.cli("gate", "T", expected=2), gate)
        self.assertEqual(self.cli("agent-status", "T", "triage"), result)

        rerun_check = self.cli_args("check", "T", "diagnostic", "--", *diagnostic)
        self.binary(f"import subprocess\n"
                    f"Path({str(observation)!r}).write_text('revised output')\n"
                    f"subprocess.check_output({rerun_check!r}, cwd={str(self.repo)!r})",
                    response={"decisions": decisions}, triage=True)
        outdated = self.cli(*self.args("outdated-evidence", "--triage-review", "--check-output", "diagnostic"),
                            expected=1)
        self.assertEqual(outdated["status"], "review-rejected")
        self.assertIn("Triage input changed during the agent run", outdated["error"])
        self.assertNotIn("triage", outdated)
        self.assertEqual(self.cli("gate", "T", expected=2)["blockers"], gate["blockers"])

        self.source.write_text("def total():\n    return 3\n")
        error = self.cli(*self.args("stale-triage", "--triage-review"), expected=1)
        self.assertIn("Triage needs a recorded schema-2 review on this candidate", error)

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

    def test_duplicate_blocker_anchors_reported_without_changing_gate_status(self):
        base = {"severity": "blocker", "state": "proven", "evidence_level": 3,
                "path": "service.py", "line": 2, "side": "after",
                "trigger": "Fixture calls total", "impact": "Wrong value", "evidence": "Observed"}
        self.binary(response={**REPORT, "findings": [{**base, "id": "F1"}, {**base, "id": "F2"}]})
        self.cli(*self.args("dup-anchor"))
        gate = self.cli("gate", "T", expected=2)
        self.assertEqual(gate["status"], "BLOCKED")
        self.assertEqual(gate["duplicate_anchors"], [
            {"reviewer": "reviewer", "path": "service.py", "line": 2, "side": "after", "finding_ids": ["F1", "F2"]}
        ])
