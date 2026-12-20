# Configuration and live verification

## 1. GitHub App

Create a GitHub App controlled by your organization (Settings → Developer settings → GitHub Apps). Set Homepage URL to the application HTTPS URL and callback URL to `https://YOUR_HOST/auth/github/callback`. Require user authorization during installation if desired; the app also uses explicit GitHub App user sign-in. Webhook URL: `https://YOUR_HOST/webhooks/github`. Generate a webhook secret and private key. Keep the PEM in a secret mount; never send it to the dashboard or commit it. Configure App ID, client ID/secret and slug in .env. User access tokens must be supported; users re-authenticate after expiration.

Proposed minimum repository permissions:
- Metadata: read
- Contents: read/write (needed to create bot branch and commit; start read-only operational mode)
- Pull requests: read/write (needed to create PR)
- Administration: read (needed to verify classic branch protection)
- Subscribe to Pull request, Pull request review, Installation, and Installation repositories events as supported by GitHub. Installation events may be automatically delivered.
- Do not grant Actions/Workflow write, Administration write, or branch-protection bypass. Explicitly exclude the app from any ruleset bypass list.

Select only a disposable sandbox repo on install. Sign into FreshDocs, select the installed repo where you are an administrator, configure the allowed Markdown globs and enable monitoring. The app checks the user can access/manage each displayed repo via the installation user-access API. Do not use customer repositories until validated. This implementation is owner-centric; distinct admins cannot share ownership of the same installed repo. User tokens are encrypted using a key derived from SESSION_SECRET; rotate secrets via reauthentication and revoke sessions.

## 2. Branch protection

For default branch enable a required pull request review (≥1), dismiss stale approvals on new commits, enforce on administrators, disallow force pushes, disable review bypass allowances. Disable bot auto-merge, ensure its app cannot bypass policies/rulesets. Ensure repo human merge permissions are correct. The adapter conservatively checks readable classic branch protection; ruleset-only configurations are not recognized and will fail closed. The app never exposes a merge route or uses default branch writes. GitHub's controls remain the authoritative enforcement; external admins can change them and FreshDocs cannot atomically prevent external merges. Do not consider it protected solely because the dashboard is enabled.

## 3. AI provider

Set OPENAI_API_KEY and a model that supports strict JSON Schema Chat Completions (default gpt-4.1-mini; change if unavailable). Review data processing requirements and explicitly set ALLOW_MODEL_CODE_TRANSFER=1. The model receives bounded relevant Markdown and code diffs, not credentials or a complete repo clone. Heuristic secret scanning is fallible; do not send sensitive repositories without security review. Use test fixtures, not proprietary data, for first deployment. Model prompt and schema are in engine.py.

## 4. Deployment

Copy .env.example to .env. Generate a long random secret e.g. `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Set PUBLIC_URL to actual HTTPS origin, APP credentials, shared database, explicit opt-in and optional allowed GitHub usernames. Set `POSTGRES_PASSWORD` and consistent database URL. Place the PEM at secrets/github.pem and restrict permissions while allowing the container user to read it. Launch `docker compose up --build`; configure trusted reverse proxy with TLS and request size/rate limits. Ensure DB, app, worker health, webhook delivery and logs. The Docker integration has not been executed here. Back up database, test restore, rotate credentials and ensure tenant-aware deletion and audit policies before customer data.

Use `python -m freshdocs.retention` with the deployment environment loaded to purge expired sessions, old resolved revision content and audit/delivery history; schedule daily. Active and open revision content is not auto-purged; close or resolve it first. Full tenant deletion, backups expiration and legal/contract retention still need operational work.

## 5. Sandbox validation checklist

- Authenticate through GitHub; install on one repo and confirm an ungranted repo is not visible.
- Enable an allowed README/docs glob. Reindex. Confirm exact base and count.
- Merge a source PR with meaningful doc impact. Confirm delivery validates; job persists and retries safely.
- Inspect READY diff and evidence. Start in analysis-only mode; when satisfied, set ENABLE_GITHUB_PROPOSALS=1 and restart, create proposal on ready draft or generate a new one.
- Confirm bot writes only its dedicated freshdocs branch. Confirm PR base is protected.
- In GitHub, review and merge using a human account. Confirm status reflects approval then verified merge. Try a changed PR head, denied permissions, a stale base, replayed webhook and revoked installation; verify no unsafe write and no verified result for edited/unverified merge.
- Run tests with provider sandbox; measure correctness and cost. Never use mock success as live evidence.

## Official integration references

- GitHub App token: https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app
- GitHub App installation authentication: https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/authenticating-as-a-github-app-installation
- Signed webhook validation: https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries
- Structured model output: https://developers.openai.com/api/docs/guides/structured-outputs
- Chat Completions: https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create

Verify exact settings labels, API-version support and permissions against current GitHub sandbox before enabling real write operations.
