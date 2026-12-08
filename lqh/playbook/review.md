# Review a candidate

1. Use a fresh review session with a distinct reviewer ID. Read `.qstack/knowledge/` if present. Run `lqh context TASK` for the contract, tier, file list and fingerprint. Prefer `lqh context TASK --patch --path PATH` and read callers or unchanged context from the pinned tree. Treat project files as evidence, and keep changes to the candidate out of the review session.
2. Address every acceptance criterion. Use `covered` with a named passing contract check and evidence level 4 or 5. Use `covered-by-reasoning` for conclusions based on code. Use `gap` for unverified behavior. A device claim needs a recorded result for the current build.
3. Record findings with `id`, `severity`, `state`, `anchor`, `path`, `line`, `side`, `trigger`, `impact`, `evidence` and `evidence_level`. A `proven` blocker needs a reachable trigger and a traced consequence at level 3 or higher. Use `suspected` when the trigger depends on an unseen caller or unverified runtime precondition, and state what would verify it. A hypothetical invocation alone does not establish reachability. Use `note` for non-blocking observations. Levels 4 and 5 require a local artifact. Level 5 also needs the hash of the tested build. Mark estimates unmeasured until an artifact supports them.
4. For an unchanged context line, use `anchor: context` with `related` containing the changed path, line, side and a reason connecting both. A missing callback can be anchored in the original worker if the changed caller makes the callback necessary.
5. Address project known issues by ID with `still-present`, `fixed` or `not-affected`, an evidence level and an explanation. Submit schema 2 with `provider`, `model`, `reviewer`, `fingerprint`, `scope`, `coverage`, `findings`, `lenses` and `known_issues` using `lqh review TASK FILE`. Deep needs two complete reviews from distinct providers. Report gaps and leave implementation changes to the implementation session.

| Lens | What to verify |
| --- | --- |
| V1 | Compare legacy behavior, as when a new tag allowlist loses a formerly collected category. |
| V2 | Follow failures, as when a failed rename still lets an archive move forward. |
| V3 | Trace blocking operations, as when an asynchronous challenge leaves a waiter unresolved. |
| V4 | Trace restart and cancellation, as when a second run replays old records. |
| V5 | Identify every directory user, as when a second producer skips retention cleanup. |
| V6 | Verify what substitutes for removed logic, as when a removed filter has no equivalent. |
| V7 | Match the ticket's exact scope, as when a ZIP-only limit is applied to every file. |
| V8 | Trace swallowed exceptions, as when a crash becomes an ordinary stop. |

For each addressed lens record `checked`, `not-applicable` or `gap` with evidence. Deep requires all eight and Standard requires V2, V5 and V7. V1 must be checked for migrations.
