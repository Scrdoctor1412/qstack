# Implement

1. Read `lqh show TASK contract` and read the project instructions. Implement the acceptance criteria through the normal entry points.
2. Use existing project checks and write a focused regression test when the current checks do not exercise the changed behavior. For each check run `lqh check TASK NAME -- COMMAND ARGUMENTS` using the exact contract argv.
3. Save a short handoff with `lqh checkpoint TASK implementation FILE`. Run `lqh context TASK` and send the task ID, shared worktree path, and candidate fingerprint to a fresh review session. Give the reviewer the contract and relevant paths. Keep the implementation transcript outside its starting context.
4. Fix evidenced regressions, then refresh checks and review on the new candidate. Keep unrelated edits outside the candidate.
