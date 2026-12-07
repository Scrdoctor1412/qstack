# Design

1. Read `lqh show TASK contract` and the project instructions. Use the changed-path summary only once a candidate exists.
2. Trace the normal entry point through storage, side effects, and callers implicated by the contract. Consider existing data, lifecycle, retries, and error paths when relevant.
3. Identify the smallest change that satisfies each criterion and the command that checks it. Record the files and decisions that another session would need. If a requirement or check changes, update the contract deliberately so old evidence is discarded.
4. Save a short decision note with `lqh checkpoint TASK design FILE`.
