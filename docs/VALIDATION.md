# Validation report — 0.2.0 release candidate

## Executed in the workspace
- Python compilation, JavaScript syntax check.
- 37 tests discovered: **36 passed, 1 skipped** (real PostgreSQL/RLS requires TEST_POSTGRES_URL).
- 6/6 deterministic synthetic evaluation scenarios pass. These are fixtures, not a measurement of LLM quality.
- Tested local HTTP API, persisted demo, human-review simulation, provider REST sequence mocks, webhook signature and redelivery/duplicate job semantics, tenant-scoped access, secret-shaped input, unsafe patch, revision hash tamper rejection, lease recovery, feedback consent, budget cap, pagination, regeneration, retention, and revocation.
- Source code includes live read-only preflight and independent model verifier. No real GitHub App registration, installation, OAuth login, API calls using app credentials, real model generation, or human merge was executed. The connected user's GitHub connector cannot act as the FreshDocs App. User confirmed dedicated sandbox/App/key not yet created.
- No PostgreSQL, Docker, or executable Chromium browser binary is installed in this workspace. PostgreSQL/RLS test and CI configuration added but not executed here. Browser syntax/HTTP asset checks passed; visual/keyboard testing not executed.

## Additional release gates
1. Actual sandbox credentials and OAuth, webhook, model provider call and protected human merge; see LIVE-SETUP.md. No customer code until approval.
2. Real PostgreSQL migration/rollback, RLS negative tests, row locks, restore and job crash/replay. CI is included, not run here.
3. Representative labeled dataset of at least 50 code changes, measure precision/recall, support, draft acceptance, cost and latency. Synthetic fixture suite is not evidence of target achievement.
4. External review: dependency/secret scan, SBOM, TLS and key management, backup encryption/expiry and tested restore, rate limiting and alerting, non-superuser service role, cross-tenant security and deletion/exports, browser and accessibility tests. Multi-member RBAC and operator tooling are still incomplete.
5. Provider policy cannot be guaranteed by application checks alone. A supported protected sandbox with human review and no bypass is required; never merge programmatically.

Status: release candidate for restricted synthetic sandbox testing, **not a production-ready deployment or all PRD acceptance tests satisfied**.
