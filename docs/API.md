# HTTP API quick reference
Interactive OpenAPI available at /docs. Session cookie `fd_session` issued by auth; authenticated mutations require `X-CSRF-Token` from GET /v1/session. All repo operations require workspace and live GitHub admin entitlement. Demo endpoints return 404 in live mode.

| Method | Path | Purpose |
|---|---|---|
| GET | /health | Health and environment |
| GET | /auth/github/start | GitHub sign-in redirect |
| GET | /auth/github/callback | Verify OAuth state and create session |
| POST | /auth/demo | Local simulated session only |
| POST | /auth/logout | Revoke session |
| POST | /webhooks/github | Raw HMAC-signed GitHub events |
| GET | /v1/session | Workspace, CSRF and capabilities |
| GET | /v1/overview | Metrics, capped sample |
| GET | /v1/available-repositories | User-granted admin repositories |
| GET/POST | /v1/repositories | List/import repo |
| PATCH | /v1/repositories/{id} | Settings and optimistic version |
| POST | /v1/repositories/{id}/reindex | Queue durable index |
| GET | /v1/drafts | Scoped summaries |
| GET | /v1/drafts/{id} | Evidence, patch, SHA, revision |
| POST | /v1/drafts/{id}/propose | Queue bot PR, not merge |
| POST | /v1/drafts/{id}/reject | Reject READY only |
| GET | /v1/jobs | Job history |
| POST | /v1/jobs/{id}/retry | Failed job retry |
| GET | /v1/audit | Scoped audit |
| POST | /v1/demo/event | Simulated source PR |
| POST | /v1/demo/drafts/{id}/review | Simulated human review/merge only |

Repository settings payload: {"state":"ENABLED","include":["README.md","docs/*"],"exclude":[],"max_lines":200,"version":1}. Repository import: {"installation_id":"123","provider_id":"456"}. Demo event: {"kind":"api"} or {"kind":"noop"}. Demo review: {"action":"approve"}, then {"action":"merge"} or {"action":"close"}. Jobs and drafts are persisted. No external merge endpoint exists. Request errors use FastAPI JSON detail, HTTP 401/403/404/409/412/422/503 as appropriate.

## v0.2 additions
- List drafts/jobs/audit: `?limit=100&offset=0` (drafts/jobs support `status`).
- PATCH repo additionally accepts optional `branch`, `reviewers` array and `retention_days` (1–90).
- GET/POST `/v1/drafts/{id}/feedback`: POST {rating: ACCURATE | INCORRECT | NOT_NEEDED, reason, consent: true}.
- POST `/v1/drafts/{id}/regenerate`: superseded/rejected/abstained only; open stale GitHub PR must be closed and reconciled.
- GET `/v1/workspace/export`: current entitlement-scoped JSON, max 10,000 per collection.
- DELETE `/v1/workspace`: owner, {confirmation:"DELETE WORKSPACE"}, all repos paused/revoked and no active jobs or unresolved nonrevoked PR. Does not delete external artifacts or backups.
- CLI: `python -m freshdocs.livecheck --repo OWNER/REPO --model-test`, `python -m freshdocs.postgres_rls`, `python -m freshdocs.retention`, `python -m freshdocs.evaluate`.
