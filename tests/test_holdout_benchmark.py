"""Tests for the synthetic holdout benchmark corpus, rollout metrics, and end-to-end CLI flow."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from examples import review_benchmark

SOURCE = Path(__file__).resolve().parents[1]
FORBIDDEN_BLIND_TERMS = re.compile(r"\b(?:bug|benchmark|label|expected_gate)\b", re.I)


def make_row(case_id, variant, matched, *, fp=0, gate="PENDING", provider="codex", model="m1", profile="std"):
    return {
        "case": case_id,
        "variant": variant,
        "matched_labels": list(matched),
        "false_positives": fp,
        "gate": gate,
        "provider": provider,
        "model": model,
        "profile": profile,
        "tokens": 1200,
        "seconds": 4.0,
    }


class HoldoutCorpusAndMetricsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.cases = review_benchmark.corpus(review_benchmark.HOLDOUT_CORPUS)
        self.env = {**os.environ, "PYTHONPATH": str(SOURCE), "PYTHONDONTWRITEBYTECODE": "1"}

    def test_holdout_corpus_structure_and_blind_prompts(self):
        self.assertEqual(len(self.cases), 10)
        self.assertEqual(sorted(self.cases), [f"QS{n}" for n in range(32, 42)])
        blocking = [cid for cid, case in self.cases.items() if case["labels"]]
        clean = [cid for cid, case in self.cases.items() if not case["labels"]]
        self.assertEqual(len(blocking), 8)
        self.assertEqual(len(clean), 2)

        for cid, case in self.cases.items():
            with self.subTest(case=cid):
                full_prompt, full_bytes = review_benchmark.prompt(case, "full", include_context=True)
                sel_prompt, sel_bytes = review_benchmark.prompt(case, "selected", include_context=True)
                self.assertGreater(full_bytes, 0)
                self.assertGreater(sel_bytes, 0)
                self.assertLessEqual(sel_bytes, full_bytes)
                self.assertIsNone(FORBIDDEN_BLIND_TERMS.search(full_prompt),
                                  f"Blind prompt leaked term in {cid}")
                for label in case["labels"]:
                    self.assertNotIn(label["impact"], full_prompt)

    def test_score_reports_false_blocker_and_single_variant(self):
        rows = []
        for cid, case in self.cases.items():
            if case["labels"]:
                rows.append(make_row(cid, "full", [label["id"] for label in case["labels"]], gate="BLOCKED"))
            else:
                gate = "BLOCKED" if cid == "QS40" else "PASS"
                rows.append(make_row(cid, "full", [], fp=int(cid == "QS40"), gate=gate))
        scored = review_benchmark.score(self.cases, rows, single_variant="full")
        full = scored["variants"]["full"]
        self.assertEqual(scored["scored_cases"], sorted(self.cases))
        self.assertEqual(full["blocking_recall"], 1.0)
        self.assertEqual(full["false_green"]["rate"], 0.0)
        self.assertEqual(full["false_blocker"]["observed_clean_cases"], 2)
        self.assertEqual(full["false_blocker"]["cases"], ["QS40"])
        self.assertEqual(full["false_blocker"]["rate"], 0.5)

    def test_agreement_reports_recall_delta_across_providers(self):
        first = [
            make_row("QS32", "full", ["F1"], provider="codex", model="m1"),
            make_row("QS33", "full", ["F1"], provider="codex", model="m1"),
            make_row("QS34", "full", ["F1"], provider="codex", model="m1"),
            make_row("QS35", "full", ["F1"], provider="codex", model="m1"),
        ]
        second = [
            make_row("QS32", "full", ["F1"], provider="claude", model="m2"),
            make_row("QS33", "full", ["F1"], provider="claude", model="m2"),
            make_row("QS34", "full", ["F1"], provider="claude", model="m2"),
            make_row("QS35", "full", [], provider="claude", model="m2"),
        ]
        compared = review_benchmark.agreement(self.cases, first, second)
        self.assertEqual(compared["compared_runs"], 4)
        self.assertEqual(compared["first_recall"], 1.0)
        self.assertEqual(compared["second_recall"], 0.75)
        self.assertEqual(compared["recall_delta_pp"], 25.0)
        self.assertEqual(compared["exact_match_rate"], 0.75)

    def test_cli_list_and_materialize_holdout_case(self):
        listed = subprocess.run(
            [sys.executable, str(SOURCE / "examples" / "review_benchmark.py"), "--corpus", "holdout", "list"],
            cwd=SOURCE, env=self.env, check=True, capture_output=True, text=True, timeout=15,
        )
        items = json.loads(listed.stdout)
        self.assertEqual(len(items), 10)
        self.assertEqual(items[0]["id"], "QS32")

        dest = self.root / "qs37-work"
        created = subprocess.run(
            [sys.executable, str(SOURCE / "examples" / "review_benchmark.py"),
             "--corpus", "holdout", "materialize", "QS37", str(dest), "--tier", "deep"],
            cwd=SOURCE, env=self.env, check=True, capture_output=True, text=True, timeout=20,
        )
        info = json.loads(created.stdout)
        self.assertEqual(info["case"], "QS37")
        self.assertEqual(info["task"], "QS37")
        self.assertEqual(info["context_paths"], ["jobs/scheduled_sync.py"])
        repo = Path(info["repo"])
        self.assertTrue((repo / "remote" / "client.py").is_file())
        self.assertTrue((repo / "jobs" / "scheduled_sync.py").is_file())
        context = subprocess.run(
            [sys.executable, "-m", "lqh", "context", "QS37"],
            cwd=repo, env=self.env, check=True, capture_output=True, text=True, timeout=15,
        )
        payload = json.loads(context.stdout)
        self.assertEqual(payload["tier"], "deep")
        self.assertEqual([item["path"] for item in payload["files"]], ["remote/client.py"])

    @unittest.skipIf(os.name == "nt", "The provider process fixture uses a POSIX executable script")
    def test_end_to_end_trace_triage_verify_and_second_provider_on_holdout(self):
        info = review_benchmark.materialize(self.cases["QS37"], self.root / "e2e-qs37", tier="deep")
        repo = Path(info["repo"])

        def lqh(*args, expected=0):
            res = subprocess.run(
                [sys.executable, "-m", "lqh", *map(str, args)],
                cwd=repo, env=self.env, text=True, capture_output=True, timeout=15,
            )
            self.assertEqual(res.returncode, expected, res.stdout + res.stderr)
            return json.loads(res.stdout) if res.stdout else res.stderr

        def make_provider_script(name, provider, response):
            script = self.root / name
            if provider == "codex":
                body = (
                    f"#!{sys.executable}\n"
                    "import json, sys\n"
                    "prompt = sys.stdin.read()\n"
                    "assert 'remote/client.py' in prompt\n"
                    "print(json.dumps({'type': 'thread.started', 'thread_id': 't-codex'}))\n"
                    f"print(json.dumps({{'type': 'item.completed', 'item': {{'type': 'agent_message', 'text': {json.dumps(response)!r}}}}}))\n"
                    "print(json.dumps({'type': 'turn.completed', 'model': 'codex-fixture', 'usage': {'input_tokens': 120, 'output_tokens': 40}}))\n"
                )
            else:
                body = (
                    f"#!{sys.executable}\n"
                    "import json, sys\n"
                    "prompt = sys.stdin.read()\n"
                    "assert 'remote/client.py' in prompt\n"
                    f"print(json.dumps({{'session_id': 's-claude', 'model': 'claude-fixture', 'structured_output': {response!r}, 'usage': {{'input_tokens': 110, 'output_tokens': 35}}}}))\n"
                )
            script.write_text(body, encoding="utf-8")
            script.chmod(0o700)
            return script

        lenses = {f"V{n}": {"status": "checked", "evidence": "Checked fixture"} for n in range(1, 9)}
        initial_report = {
            "scope": "Checked remote/client.py and unchanged caller jobs/scheduled_sync.py",
            "coverage": {"AC1": {"status": "covered", "check": "syntax", "evidence_level": 4,
                                 "evidence": "Syntax check passed; reviewed diff and caller signature."}},
            "lenses": lenses,
            "known_issues": {},
            "findings": [{
                "id": "F1",
                "severity": "blocker",
                "state": "suspected",
                "evidence_level": 2,
                "path": "remote/client.py",
                "line": 1,
                "trigger": "run_scheduled_sync calls fetch_batch(transport, cursor)",
                "impact": "Raises TypeError because timeout has no default",
                "evidence": "jobs/scheduled_sync.py passes two arguments",
            }],
        }
        codex_bin = make_provider_script("fake-codex", "codex", initial_report)
        first = lqh(
            "run-agent", "QS37", "codex-trace",
            "--provider", "codex", "--model", "codex-fixture", "--reviewer", "rev-codex",
            "--context-path", "jobs/scheduled_sync.py",
            "--context-lines", "12", "--trace-failures",
            "--executable", codex_bin,
        )
        self.assertTrue(first["review_recorded"])
        self.assertEqual(lqh("gate", "QS37", expected=2)["status"], "PENDING")

        triage_bin = make_provider_script("fake-codex-triage", "codex", {
            "decisions": {"F1": {"disposition": "needs-evidence", "reason": "Direct caller mismatch in unchanged file"}},
        })
        triaged = lqh(
            "run-agent", "QS37", "codex-triage",
            "--provider", "codex", "--model", "codex-fixture", "--reviewer", "rev-codex",
            "--triage-review", "--executable", triage_bin,
        )
        self.assertFalse(triaged["review_recorded"])
        self.assertEqual(lqh("gate", "QS37", expected=2)["status"], "PENDING")

        verify_bin = make_provider_script("fake-codex-verify", "codex", {
            "state": "proven",
            "evidence": "Unchanged jobs/scheduled_sync.py invokes fetch_batch(transport, cursor) with 2 args.",
        })
        verified = lqh(
            "run-agent", "QS37", "codex-verify",
            "--provider", "codex", "--model", "codex-fixture", "--reviewer", "rev-codex",
            "--context-path", "jobs/scheduled_sync.py",
            "--verify-finding", "F1", "--executable", verify_bin,
        )
        self.assertTrue(verified["review_recorded"])
        gate_after_verify = lqh("gate", "QS37", expected=2)
        self.assertEqual(gate_after_verify["status"], "BLOCKED")
        self.assertEqual(len(gate_after_verify["blockers"]), 1)

        claude_report = {
            **initial_report,
            "findings": [{**initial_report["findings"][0], "state": "proven", "evidence_level": 3}],
        }
        claude_bin = make_provider_script("fake-claude", "claude", claude_report)
        second = lqh(
            "run-agent", "QS37", "claude-trace",
            "--provider", "claude", "--model", "claude-fixture", "--reviewer", "rev-claude",
            "--context-path", "jobs/scheduled_sync.py",
            "--context-lines", "12", "--trace-failures",
            "--executable", claude_bin,
        )
        self.assertTrue(second["review_recorded"])
        gate_two_providers = lqh("gate", "QS37", expected=2)
        self.assertEqual(gate_two_providers["status"], "BLOCKED")
        self.assertEqual(sorted(gate_two_providers["reviewer_ids"]), ["rev-claude", "rev-codex"])


if __name__ == "__main__":
    unittest.main()
