# FreshDocs PRD traceability — 0.2.0 RC

| Requirement | Current implementation | Remaining acceptance evidence |
|---|---|---|
| FR-01 | GitHub App OAuth, one-time state, selected repositories | Real auth/permission/revocation; shared workspace membership not implemented |
| FR-02 | Versioned branch, globs, reviewer, per-repo retention and pause settings | Live reviewer requests and branch controls |
| FR-03 | HMAC raw payload, transactional dedup/jobs, retry with renewable fenced lease | Signed provider delivery, concurrency/fault/recovery in PostgreSQL |
| FR-04 | Merge/branch/bot filters, no-impact/abstention | Real events and larger labeled sample |
| FR-05 | Immutable snapshot, path/hash/headings/blob SHA; unchanged blob metadata reuse for manual index, removal/rename handled | Analysis still reads bounded allowed docs; no section-level/vector index |
| FR-06 | PR diffs and base/head/merge metadata, hunk anchors; added-line checks against merge snapshot for selected evidence | Real source/renamed/deleted fixtures, semantic retrieval benchmark; no AST graph |
| FR-07 | Lexical retrieval, structured model decision, independent model verifier, synthetic eval harness | Human-labeled accuracy, thresholds and confidence calibration not validated |
| FR-08 | Minimal edits, revision hash, schema validation, model token reservation/count | Real model API, review edits, representative performance |
| FR-09 | Path, patch/hash, size, evidence IDs, truncation, secret/injection heuristics, code fence, independent claim verifier | Real model, adversarial security test; heuristic scanning and second model are not formal proof |
| FR-10 | Scoped tokens, dedicated branch, PR reconciliation, no merge/default write, reviewer routing | Real App creation and classic protected repo |
| FR-11 | Review states, human merge+expected head/content checks, review pagination | Actual human review and merge; provider protection is authoritative |
| FR-12 | Dashboard, server pagination, filters, real aggregate metrics, controls | Browser visual and accessibility, live role/entitlement |
| FR-13 | Stale flags, periodic live PR reconciliation, explicit regeneration (stale open PR must be closed first) | No remote stale warning/required stale-check, no automatic PR overwrite or regenerate |
| FR-14 | Audit actor/action/object/time, job correlation and revision hash | External tamper-evident logging and production alerts |
| FR-15 | Exact per-workspace scoped aggregate counts, reported token usage, recent job latency p90 n | Cost pricing and representative SLO measurement, per-repo trends |
| FR-16 | Retention command, revoke redacts stored revisions/feedback, workspace export and guarded irreversible deletion; optional provisioned PostgreSQL RLS policies | Real RLS isolation, encrypted live volumes, managed key vault, external artifact/backup lifecycle and complete deletion, operational privacy signoff |
| FR-17 | Opt-in draft feedback scoped to actor, label/reason, no training | Labeled corpus and qualitative feedback |
| FR-18 | Dashboard overview, optional reviewer routing | More advanced digest/notification features optional |

Architecture remains FastAPI, responsive HTML/JS frontend (not Next.js), SQL durable queue (not Redis/Celery), PostgreSQL with SQLite fallback, lexical context ranking (not pgvector). These are implementation compromises, not an assertion that PRD stack requirements were met. Local SQLite is exercised; production-like database role/migrations are provided for verification. No third-party wiki/chat/ticket connectors, as MVP deferred. Security review, production infrastructure and actual provider credentials are mandatory release gates.
