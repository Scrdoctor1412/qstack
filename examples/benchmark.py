"""Offline fixture for gate behavior and context size. Does not call a model."""
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

SOURCE = Path(__file__).resolve().parents[1]
BASE = """class ExportQueue:
    def __init__(self):
        self.jobs = []

    def submit(self, document):
        self.jobs.append(document)
"""
BUG = BASE.replace(
    "        self.jobs.append(document)",
    "        if not self.jobs or self.jobs[-1] != document:\n            self.jobs.append(document)",
)
FIXED = BASE.replace(
    "        self.jobs.append(document)",
    "        if document not in self.jobs:\n            self.jobs.append(document)",
)
TESTS = """import unittest
from export_queue import ExportQueue


class ExportTests(unittest.TestCase):
    def test_interleaved_repeat(self):
        queue = ExportQueue()
        for document in ("A", "B", "A"):
            queue.submit(document)
        self.assertEqual(queue.jobs, ["A", "B"])

    def test_distinct(self):
        queue = ExportQueue()
        queue.submit("A")
        queue.submit("B")
        self.assertEqual(queue.jobs, ["A", "B"])
"""


def benchmark(root):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root)

    def lqh(*args, expect=0):
        result = subprocess.run(
            [sys.executable, "-m", "lqh", *args], cwd=root,
            env={**os.environ, "PYTHONPATH": str(SOURCE), "PYTHONDONTWRITEBYTECODE": "1"},
            capture_output=True, text=True, check=False,
        )
        if result.returncode != expect:
            raise RuntimeError(result.stderr + result.stdout)
        return json.loads(result.stdout) if result.stdout else result.stderr.strip()

    def review(status="covered"):
        return {
            "reviewer": "benchmark-review-fixture", "provider": "codex", "model": "fixture",
            "lenses": {name: {"status": "checked", "evidence": "Reviewed fixture"}
                       for name in ("V2", "V5", "V6", "V7")},
            "fingerprint": lqh("context", "R1")["target"]["fingerprint"],
            "scope": "ExportQueue.submit and test_export_queue",
            "coverage": {
                "AC1": {"status": status, "evidence": "Trace A, B, A through submit", "evidence_level": 4, "check": "queue-tests"},
                "AC2": {"status": status, "evidence": "Trace A, B through submit", "evidence_level": 4, "check": "queue-tests"},
            },
            "findings": [],
        }

    git("init", "-q")
    git("config", "user.name", "LQH fixture")
    git("config", "user.email", "lqh@example.invalid")
    queue = root / "export_queue.py"
    queue.write_text(BASE, encoding="utf-8")
    (root / "test_export_queue.py").write_text(TESTS, encoding="utf-8")
    unrelated = root / "unrelated"
    unrelated.mkdir()
    for index in range(60):
        (unrelated / f"sample{index:02}.txt").write_text("unrelated baseline line\n" * 40, encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "baseline")
    ticket = SOURCE / "examples" / "ticket.md"
    lqh("run", "R1", "--ticket", str(ticket), "--author", "fixture-author", "--tier", "fast")
    contract = json.loads((SOURCE / "examples" / "contract.json").read_text(encoding="utf-8"))
    argv = [sys.executable, "-m", "unittest", "discover", "-v"]
    contract["checks"]["queue-tests"] = argv
    contract_file = root / ".lqh" / "contract.json"
    contract_file.write_text(json.dumps(contract), encoding="utf-8")
    lqh("contract", "R1", str(contract_file))
    queue.write_text(BUG, encoding="utf-8")
    fail = lqh("check", "R1", "queue-tests", "--", *argv, expect=1)
    assert "test_interleaved_repeat" in fail["output_tail"]
    first_review = review("gap")
    first_review["findings"] = [{
        "id": "F1", "severity": "blocker", "state": "proven", "evidence_level": 3,
        "path": "export_queue.py", "line": 6,
        "trigger": "Submit A, then B, then A again",
        "impact": "A receives two pending jobs",
        "evidence": "submit compares only the final entry; the second A is appended after B",
    }]
    report_file = root / ".lqh" / "review.json"
    report_file.write_text(json.dumps(first_review), encoding="utf-8")
    lqh("review", "R1", str(report_file))
    bad_gate = lqh("gate", "R1", expect=2)
    queue.write_text(FIXED, encoding="utf-8")
    stale = lqh("review", "R1", str(report_file), expect=1)
    passed = lqh("check", "R1", "queue-tests", "--", *argv)
    updated = review()
    checkpoint = root / ".lqh" / "implementation.json"
    checkpoint.write_text(json.dumps({"lenses": updated["lenses"]}), encoding="utf-8")
    lqh("checkpoint", "R1", "implementation", str(checkpoint))
    report_file.write_text(json.dumps(updated), encoding="utf-8")
    lqh("review", "R1", str(report_file))
    good_gate = lqh("gate", "R1")

    tracked_baseline_bytes = sum((root / os.fsdecode(name)).stat().st_size
                                 for name in git("ls-files", "-z").split(b"\0") if name)
    # Add a second changed path after measuring the gate. Both context sizes below
    # use the resulting candidate and the same patch formatting.
    extra = unrelated / "sample00.txt"
    with extra.open("a", encoding="utf-8") as stream:
        stream.write("New content outside the selected path.\n" * 8)
    full_context = lqh("context", "R1", "--patch")
    samples_ms = []
    for _ in range(7):
        started = time.perf_counter()
        context = lqh("context", "R1", "--patch", "--path", "export_queue.py")
        samples_ms.append((time.perf_counter() - started) * 1000)
    assert bad_gate["status"] == "BLOCKED" and good_gate["status"] == "PASS" and "stale" in stale
    assert full_context["target"]["fingerprint"] == context["target"]["fingerprint"]
    assert full_context["patch_bytes"] > context["patch_bytes"] > 0
    return {
        "fixture": "Interleaved duplicate export; scripted review evidence",
        "faulty_check_exit": fail["exit_code"], "faulty_gate": bad_gate["status"],
        "stale_review_rejected": "stale" in stale,
        "fixed_check_exit": passed["exit_code"], "fixed_gate": good_gate["status"],
        "tracked_baseline_bytes": tracked_baseline_bytes,
        "full_candidate_patch_bytes": full_context["patch_bytes"],
        "selected_patch_bytes": context["patch_bytes"],
        "median_context_cli_ms": round(statistics.median(samples_ms), 1),
        "context_samples": len(samples_ms), "model_calls": 0,
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="lqh-benchmark-") as folder:
        print(json.dumps(benchmark(Path(folder)), indent=2))
