# Verify

1. Run `lqh resume TASK`. Run each missing or failed check against the current candidate using the exact command from the contract. Include the captured exit status and any unverified behavior in the handoff.
2. Run `lqh gate TASK`. A pending gate shows the missing checks or reviews. A blocked gate lists findings that need a new candidate. Stop for human review if the reviewer reports a material coverage gap.
3. Hand back gate status, checks, blocking issues and remaining scope. A gate pass is local evidence on the pinned snapshot. The eventual merge decision belongs to the team.

Read `.qstack/knowledge/` if present. For a regression check run the same declared argv against the base with `--on base` and against the candidate. Report why the base failed. For a device check use the verify-app playbook and bind the artifact to the tested build.
