# FreshDocs — GitHub-first MVP (0.2.0 release candidate)

FreshDocs watches merged GitHub pull requests, finds relevant Markdown, creates grounded documentation proposals and routes them to a **human-reviewed GitHub pull request**. It never merges a pull request or writes the default branch. This is runnable MVP source, not a hosted or production-certified service.

## Quick start (local simulated demonstration)

Requires Python 3.12+. From the extracted FreshDocs folder:

```bash
python -m venv .venv
# macOS/Linux:
source .venv/bin/activate
# Windows PowerShell instead: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Run `./run-demo.sh` (macOS/Linux) or `run-demo.bat` (Windows).
Open **http://127.0.0.1:8000**. Click Explore local demo. Demo mode is deliberately local; do not expose it to the internet.

1. Click **Simulate code change**. A fixture models a merged PR adding a currency field. A persistent worker indexes a Markdown fixture, ranks context and creates a patch with supporting evidence. 
2. Open the resulting draft, inspect its diff and validation checks.
3. Click **Create review PR**. The demo worker simulates a PR. Simulate human approval; notice that the published count remains zero until simulated human merge.
4. Simulate human merge. The dashboard, job ledger and audit record update.
5. Run the no-impact example, reject another draft, pause/re-enable the repository and reindex. Demo data persists in `freshdocs-demo.db`.

The demo never calls GitHub or OpenAI. Fixture decisions are deterministic, **not an AI quality measurement**. The live adapter uses an actual GitHub App token, REST API and a configurable OpenAI model.

## New in 0.2.0
Versioned schema upgrades; one-use OAuth state; renewable/reclaimable worker leases; revision hashes and audit correlation; incremental metadata index; bounded merged-source anchors and independent model claim review; per-workspace token reservations; periodic PR reconciliation; branch, retention and reviewer settings; pagination, metrics, feedback, scoped export/deletion; optional PostgreSQL RLS provisioning and CI. Thirty-six local tests passed, one PostgreSQL test skipped, six synthetic fixture outcomes passed. No live external verification yet.
 
## Live GitHub and AI configuration

Read the new exact [live sandbox setup guide](docs/LIVE-SETUP.md). Start with read-only analysis (`ENABLE_GITHUB_PROPOSALS=0`). Review model provider data terms and explicitly enable source-transfer opt-in before sending private code. Use a disposable sandbox repository first. Verify required protections and provider permissions before enabling proposal publishing.

For a local instance use the same application with `FRESHDOCS_DEMO=0`, a temporary SQLite database and an HTTPS webhook endpoint routed to the application. For deployment, copy `.env.example` to `.env`, set the values, put the app PEM in `secrets/github.pem`, and use `docker compose up --build`. PostgreSQL and the separate worker use the same database; the application port binds to localhost for reverse-proxy TLS. Never expose raw development services. Change the example DB password in both `POSTGRES_PASSWORD` and `DATABASE_URL`.

## Architecture

```
GitHub signed webhook -> FastAPI ingress -> durable jobs/dedup (PostgreSQL)
                                              |
                              isolated worker (one per deployment initially)
                                              |
                       GitHub immutable snapshot + Markdown index
                                              |
                lexical retrieval -> strict JSON model -> deterministic validation
                                              |
                                    READY documentation revision
                                              |
                verified repository protection -> bot branch -> reviewable GitHub PR
                                              |
                            provider review / human merge webhook
                                              |
                               reconciliation -> published / unverified / stale
```

- FastAPI serves REST API, OpenAPI at `/docs`, and a responsive static HTML/CSS/JS dashboard (no Node build required).
- SQLite is for the local demo; PostgreSQL support via psycopg and Docker Compose is provided but was not exercised in the available environment. Application-level workspace scoping and composite FKs are active. Optional HTTP tenant RLS role provisioning is provided; PostgreSQL isolation remains unverified in this environment.
- Persistent SQL queue with deduplication, state transitions, retry delays, a lease, and worker restart recovery replaces Redis/Celery in this implementation. One worker recommended until concurrency/load tests are completed.
- Basic lexical ranking rather than pgvector embeddings. Document context is retrieved at immutable branch SHA and model output is bounded; evidence is PR diff based. No arbitrary model tool calls or repository code execution.
- Workspace ownership is provisioned on GitHub sign-in; repository access is rechecked using the user's GitHub App token and requires repository admin. Sessions use opaque random IDs and encrypted GitHub user tokens; CSRF checks guard authenticated mutations. GitHub App installation tokens are short-lived and repository-scoped.
- Publication is actual human merge in GitHub, not a FreshDocs dashboard approval bypass. Open an approved proposal via its GitHub link; use GitHub's review and merge controls.

## Project tree

```
freshdocs/
  app.py          REST endpoints, OAuth, webhooks, scope checks
  config.py       Environment configuration
  db.py           SQL schema, connections, audit and durable jobs
  github.py       GitHub App REST adapter, conservative branch protection gate
  engine.py       Evidence, retrieval, structured LLM call, patch checks
  worker.py       Index, analyze, propose and reconcile jobs
  static/         Responsive dashboard (no external frontend dependencies)
  demo.py         Clearly marked fixture provider
  retention.py    Explicit maintenance command
tests/             Automated demo, safety, webhook and adapter simulation tests
docs/              Setup, API, PRD traceability and release gaps
```

## Tests

```bash
python -m unittest discover -s tests -v
node --check freshdocs/static/app.js  # optional, if Node is installed
```

Tests use a temporary local SQLite database and fixture/mock providers. They cover real HTTP API state transitions through FastAPI TestClient, persistence, duplicate deliveries/business keys, signature verification, protection gate, stale/unverified publication, revocation, CSRF, scoped reads, unsafe paths, prompt injection and secret-shaped inputs. No live provider tokens or paid model calls are needed. See [validation report](docs/VALIDATION.md).

## Important limits / release gate

This is an initial end-to-end implementation of core MVP workflows, **not full PRD acceptance**. Before a customer deployment: verify GitHub OAuth and installation permissions with an actual protected private test repo, paid LLM responses and quality on a labeled dataset, test PostgreSQL/Docker and worker recovery, verify versioned migrations/RLS, add broader membership management and backup/deletion lifecycle controls, independent security review, load testing and browser accessibility testing. See [PRD coverage](docs/PRD-COVERAGE.md). The documented design targets have not been achieved or measured. AI confidence and evidence references do not guarantee truth; a human must inspect every proposed change.

The reference implementation includes no Slack, Teams, Jira, Linear, Notion or Confluence connectors, in alignment with the original MVP.
