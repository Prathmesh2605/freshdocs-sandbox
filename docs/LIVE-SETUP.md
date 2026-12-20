# FreshDocs live sandbox setup (v0.2.0 release candidate)

This is what the owner must do to unlock real integration testing. Do not send a PEM, client secret, API key, session secret, database password or webhook secret in chat or commit them to Git. The connected ChatGPT GitHub integration is not the FreshDocs application's identity.

## A. Prepare the sandbox

1. Create a new dedicated repo, e.g. `YOUR_USERNAME/freshdocs-sandbox`. Use strictly synthetic code. Copy the three files from `sandbox-fixture/` to the new repo on main before setting protection.
2. Private repositories with branch protection require a supported paid GitHub plan. On Free, use a **public disposable repo with only synthetic data** if acceptable; otherwise upgrade/use a supported private sandbox. Do not make an existing private repo public. Invite a trusted collaborator with write permission for the source PR review (the author cannot approve their own PR).
3. Settings → Branches → Add classic branch protection rule targeting `main`. Require PR before merging, require 1 approving review, dismiss stale reviews on new commits, enforce including administrators / do not allow bypass, disable force pushes, no bypass users/teams/apps. Disable auto-merge for the sandbox. The app deliberately refuses publishing if classic protection cannot be verified.
4. Note repo owner/name. Do not install on business repositories.

## B. Run an HTTPS sandbox endpoint

Install Docker Desktop on your computer (must be running). Extract the ZIP. Open a terminal in the FreshDocs directory. Copy `.env.example` to `.env` (Windows PowerShell: `Copy-Item .env.example .env`; macOS/Linux: `cp .env.example .env`). Start a **temporary HTTPS tunnel** to local port 8000 if you do not have a trusted staging host. Install cloudflared per its official docs and run in a separate terminal:

```sh
cloudflared tunnel --url http://127.0.0.1:8000
```

Copy the printed HTTPS URL (e.g. https://your-generated-host.trycloudflare.com). Keep the tunnel open. Quick tunnels are public, ephemeral, not production-grade and can expose requests to their provider. Only use synthetic data, never enable demo mode on this tunnel, and limit sign-in using ALLOWED_GITHUB_USERS. For production, use your own stable HTTPS domain and trusted proxy. Do not enable interactive tunnel access policies on the webhook path, or GitHub cannot deliver the webhook.

## C. Create a dedicated GitHub App

Go to https://github.com/settings/apps/new (or the organization app creation page if applicable). On the app registration:
- **Name:** FreshDocs Sandbox (unique name/slug may need suffix).
- **Homepage URL:** temporary HTTPS URL.
- **Callback URL:** HTTPS URL + `/auth/github/callback` (user identification/authorization).
- **Webhook Active:** enabled; webhook URL = HTTPS URL + `/webhooks/github`.
- **Webhook secret:** generate random 32+ characters locally and retain securely. Use same in FreshDocs .env.
- **Repository permissions:** Contents read/write; Pull requests read/write; Administration read; Metadata read (automatic). No permissions to write Actions/workflows or repository administration; don't add bypass permissions.
- **Events:** Pull request; Pull request review; installation and installation repositories where available (GitHub may deliver lifecycle events automatically).
- Install only on this account; click Create GitHub App.

In app settings record App ID, Client ID, app slug from the app URL and create a Client Secret. Generate a private key and download the .pem file. Create `secrets/` in extracted app root and save it as `secrets/github.pem`. Set read access for the container user; don't expose it through a web folder. Use Install App, choose the dedicated sandbox only. Note the installation ID from the installation settings URL if needed; preflight finds it automatically.

## D. Create an OpenAI API project

Go to https://platform.openai.com/ and create a separate project for FreshDocs. Set up API billing and a small budget/usage notifications (API billed separately from ChatGPT). Select a model supporting strict JSON schema (default `gpt-4.1-mini`, verify availability in the project). Generate a project API key with least required permissions for model calls; store only in local secret config. Review processor terms and approve code transfer **only for the synthetic fixture** during testing. The two model calls in preflight incur API usage.

## E. Configure local secrets

Generate the session secret and PostgreSQL password as separate random hex strings, e.g.:

```sh
python -c "import secrets; print(secrets.token_hex(32))"
```

Set all values in .env (replace placeholders, do not paste them into messages):
```dotenv
FRESHDOCS_DEMO=0
SESSION_SECRET=<random 64-character hex>
PUBLIC_URL=<your exact HTTPS URL; no trailing slash>
POSTGRES_PASSWORD=<separate random hex>
DATABASE_URL=postgresql://freshdocs:<same PostgreSQL password>@db:5432/freshdocs
EMBEDDED_WORKER=0
GITHUB_APP_ID=<numeric app id>
GITHUB_APP_SLUG=<app slug>
GITHUB_CLIENT_ID=<client id>
GITHUB_CLIENT_SECRET=<client secret>
GITHUB_PRIVATE_KEY_FILE=/run/secrets/github.pem
GITHUB_WEBHOOK_SECRET=<same webhook secret as GitHub>
ALLOWED_GITHUB_USERS=<your exact GitHub username>
OPENAI_API_KEY=<project key>
OPENAI_MODEL=gpt-4.1-mini
ALLOW_MODEL_CODE_TRANSFER=1
ENABLE_GITHUB_PROPOSALS=0
MAX_EVENTS_PER_DAY=30
MAX_MODEL_TOKENS_PER_WORKSPACE_DAY=500000
FRESHDOCS_RLS=0
```

Start the application (first build and migration):
```sh
docker compose up -d --build
docker compose ps
docker compose exec app python -m freshdocs.postgres_rls
```
The provisioning command needs local DB role-admin privileges (the disposable Compose database uses its bootstrap owner). For production, provision with a database administrator and separately scoped runtime roles. After successful provisioning, edit .env to `FRESHDOCS_RLS=1`, then recreate app/worker: `docker compose up -d --force-recreate app worker`. No public PostgreSQL port is exposed. Use the HTTPS URL in browser, not localhost; secure cookies require HTTPS.

## F. Run real read-only preflight

```sh
docker compose exec app python -m freshdocs.livecheck --repo YOUR_USERNAME/freshdocs-sandbox --model-test
```

Expected (not pre-verified): github PASS, classic_human_review_policy PASS, model PASS, human_merge NOT_TESTED. This checks signed App identity, scoped repository access, branch/tree read, verified protection, actual model generation and independent verifier on synthetic fixture only. It performs no GitHub writes. If FAIL_CLOSED, fix the classical protection settings / plan; do not bypass or weaken review. If provider error, report only safe status/reason, no credentials or raw logs.

## G. Exercise actual signed webhook → model → PR → human merge

1. In FreshDocs, sign in with GitHub and connect sandbox. Configure globs docs/* and README.md, reviewer if desired, enable. Allow indexing to complete.
2. Keep proposal publishing disabled initially. Create a feature branch on GitHub that adds `currency: string;` inside the PaymentRequest interface in src/payment.ts; do not edit docs. Open source PR; collaborator reviews and approves, human merges.
3. GitHub App → Advanced → Recent deliveries, confirm pull_request.closed delivery returns 202. In FreshDocs Activity and Drafts verify one ANALYZE job and grounded proposed diff. Redeliver the signed event from GitHub to test no duplicate. Record event ID and status.
4. Verify draft evidence IDs, source lines, exact base SHA, claim verifier and patch. It may abstain; treat abstention as failure for this positive fixture and investigate. Do not bypass checks.
5. With safe draft inspected and branch protection confirmed, set ENABLE_GITHUB_PROPOSALS=1 and recreate app/worker. Click Create review PR for ready draft. Confirm dedicated freshdocs/... ref and reviewable PR. No default branch writes or automated merges.
6. Approve on GitHub as an authorized human reviewer and verify FreshDocs review updates, but not PUBLISHED until a human merges. Merge manually on GitHub after protection requirements pass. Verify PUBLISHED, exact expected content, audit correlation. Try stale edit/changed head and revoked installation scenarios (on disposable sandbox), confirm no unverified output is counted as published.
7. Share only **repo owner/name, safe JSON preflight output, source PR number and resulting docs PR number, test outcomes**. I can inspect the linked sandbox PR through the connected GitHub connector after you specify the repo. Do not share private app credentials.

When finished, stop tunnel, pause repository, revoke test app installation if no longer needed, and rotate/remove test keys. Never leave temporary tunnel or publication enabled on real customer code.

## References
- GitHub App registration/webhooks and minimum permissions: https://docs.github.com/en/apps/creating-github-apps/writing-code-for-a-github-app/building-a-github-app-that-responds-to-webhook-events
- Protected branches: https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches
- Cloudflare quick tunnel (development only): https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/
- OpenAI API billing: https://help.openai.com/en/articles/9039756-managing-billing-for-chatgpt-and-the-api-platform
