"""Exercise CI report-only mode against an unsigned synthetic candidate."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parents[1]


def pilot(root):
    env = {**os.environ, "PYTHONPATH": str(SOURCE), "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("LQH_CI_SIGNING_KEY", None)
    env.pop("LQH_CI_CONTRACT_HASH", None)

    def execute(*args):
        return subprocess.check_output(args, cwd=root, env=env, text=True)

    def lqh(*args):
        return json.loads(execute(sys.executable, "-m", "lqh", *args))

    def commit(title):
        execute("git", "add", "total.py")
        execute("git", "-c", "user.name=QStack Pilot", "-c",
                "user.email=qstack@example.invalid", "commit", "-qm", title)

    execute("git", "init", "-q")
    module = root / "total.py"
    module.write_text("total = 1\n", encoding="utf-8")
    commit("Baseline")
    ticket = root / ".lqh" / "ticket.md"
    lqh("init")
    ticket.write_text("Return a total of two.\n", encoding="utf-8")
    lqh("run", "CI-PILOT", "--ticket", ticket, "--author", "fixture-author")
    check = [sys.executable, "-c", "import total; assert total.total == 2"]
    contract = root / ".lqh" / "contract.json"
    contract.write_text(json.dumps({
        "goal": "Return two", "checks": {"total": check},
        "criteria": [{"id": "AC1", "source": "fixture", "source_quote": "Return a total of two.", "behavior": "total is 2", "checks": ["total"]}],
    }), encoding="utf-8")
    lqh("contract", "CI-PILOT", contract)
    module.write_text("total = 2\n", encoding="utf-8")
    commit("Candidate")
    sha = execute("git", "rev-parse", "HEAD").strip()
    lqh("check", "CI-PILOT", "total", "--", *check)
    fingerprint = lqh("context", "CI-PILOT")["target"]["fingerprint"]
    review = root / ".lqh" / "review.json"
    review.write_text(json.dumps({
        "fingerprint": fingerprint, "reviewer": "fixture-reviewer", "scope": "total.py", "findings": [],
        "provider": "codex", "model": "fixture",
        "lenses": {name: {"status": "checked", "evidence": "Reviewed the fixture"}
                   for name in ("V2", "V5", "V7")},
        "coverage": {"AC1": {"status": "covered", "evidence": "Fixture check passed", "evidence_level": 4, "check": "total"}},
    }), encoding="utf-8")
    lqh("review", "CI-PILOT", review)
    evidence = root / ".lqh" / "evidence.json"
    lqh("ci-export", "CI-PILOT", evidence, "--repository", "fixture/qstack", "--issuer", "fixture")
    report = lqh("ci-gate", evidence, "--repository", "fixture/qstack", "--commit", sha,
                 "--issuer", "fixture", "--mode", "report")
    if report["recorded_status"] != "PASS" or report["accepted"] or report["signature_valid"]:
        raise RuntimeError(f"Unexpected report-only result: {report}")
    return report


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="qstack-ci-pilot-") as folder:
        result = pilot(Path(folder))
    print(json.dumps(result, indent=2))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as stream:
            stream.write("### QStack report-only pilot\n\n"
                         "Synthetic commit recorded PASS. Unsigned evidence was reported without acceptance.\n")
