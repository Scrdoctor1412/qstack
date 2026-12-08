# Design the change

Read `.qstack/knowledge/` if present. Confirm the acceptance contract, quote the requirement and plan checks for existing behavior and failure paths. Identify callers and affected state before changing code. Record trade-offs and verification as a design checkpoint.

- V1 checks old behavior such as a loose tag filter before replacing it.
- V2 follows failures such as a rename that returns false.
- V3 puts a bound on waits such as a worker waiting for a missing callback.
- V4 follows restarts such as a log reader reopening at the beginning.
- V5 lists the producers and consumers of shared directories, including each source of ZIPs.
- V6 identifies what replaces skipped or removed validation.
- V7 reads the quoted ticket verbatim, including constraints such as ZIP-only retention.
- V8 follows exceptions as far as the caller or diagnostic log, including return codes.
