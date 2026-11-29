# AI Request Router

**AI-assisted request triage, human review and explicitly activated approval policies.**

AIRR turns inbound API and signed-webhook requests into classified work, then records a human or policy decision and its delivery evidence. This public edition contains a complete working path: the React console, FastAPI service, PostgreSQL migrations, restricted database roles, classification and delivery workers, model profiles and shared AI budgets.

![AIRR operations console](.github/assets/core-overview.png)

## Run locally

Requires Git, Python 3.12+ and Docker Compose. Run from a fresh clone:

```sh
python product/scripts/bootstrap_local.py
docker compose --env-file .local/local.env -f docker-compose.yml -f compose.local.yml up --build -d
docker compose --env-file .local/local.env -f docker-compose.yml -f compose.local.yml run --rm --no-deps operator python -m airr.user_admin owner@example.invalid --role admin
```

Enter your own account passphrase privately when prompted, then open **http://127.0.0.1:8080/app**. There is no published account or default password. Local configuration is generated once under `.local/`, remains outside Git, and is preserved on repeated bootstrap runs. Do not share it or point this installation at another deployment's database or volumes.

The initial classifier uses deterministic rules and needs no provider account. To use real AI, open **Settings**, enter your own OpenAI-compatible endpoint, model ID and key, explicitly consent to processing, and configure a pricing/accounting reference, conservative reservation and daily budget. Then configure additional profiles under **AI providers & models**. See [AI setup](docs/AI_SETUP.md).

## Explore the workflow

1. Create a source in **Sources**, save the one-time credential privately, and use **Developer hub** to submit a synthetic request.
2. Inspect its category, priority, model/rules mode, explanation and history in **Requests**.
3. Approve one request for internal delivery; reject another and confirm it creates no delivery.
4. In **Review & routing policies**, save a scoped draft, preview a sample and activate explicitly. Add a manual refund rule and verify that it takes precedence over automatic approval.
5. Inspect **Deliveries**, **Activity log** and **System health**. Pause automation to restore manual review for new classifications.

<details>
<summary>Review and routing policy editor</summary>

![Review and routing policies](.github/assets/core-policies.png)

</details>

## What is included

- API-key intake, mapped JSON webhooks and HMAC signatures with replay protection.
- Named browser accounts, reviewer/admin permissions, CSRF and recent reauthentication for sensitive actions.
- Deterministic, LLM and hybrid classification; encrypted model credentials, per-model guidance, bounded outputs and shared usage accounting.
- Draft/preview/activation policy revisions, manual-first precedence, model routing and guarded fallback.
- PostgreSQL leases, optimistic versions, immutable approved payloads, internal delivery and signed generic HTTPS webhooks.
- Delivery reconciliation, operational health, backup/restore utilities and synthetic automated tests.

IMAP, SMTP, Slack and Teams connectors are outside this public edition. Historical migration columns for these connectors remain inert; their transports and API operations are not available. This is a single-company application, not a multi-tenant SaaS.

## Verification

```sh
python -m venv .venv
# Activate the environment for your shell.
python -m pip install --require-hashes -r product/requirements.lock
python -m pip install -e 'product[test,postgres]' ruff
cd product/frontend
npm ci
npm run generate
npm run lint
npm run build
cd ../..
python product/scripts/run_postgres_tests.py
python product/scripts/run_browser_tests.py
python product/scripts/run_compose_smoke.py
```

The PostgreSQL runner requires Linux/macOS with Docker, creates a loopback-only PG17 test container and removes exactly its own container afterwards. For browser tests first install Chromium using `npx playwright install --with-deps chromium` from `product/frontend`; an existing compatible Chrome can be selected through `AIRR_BROWSER_EXECUTABLE`. Both runners use synthetic, disposable data. Never use a customer database for tests.

[CI results](https://github.com/Belal-A98/AI-Request-Router/actions/workflows/public-core.yml) · [Architecture](docs/ARCHITECTURE.md) · [Operations](docs/OPERATIONS.md) · [API and webhook protocol](docs/API.md)

## Scope and product demo

[Watch the English product demo](https://www.youtube.com/watch?v=nx6L5UTYPjk). It shows the broader product and internal delivery; not every connector shown is included here. The screenshots in this repository come from the public edition with synthetic data.

External delivery is off by default. Enabling a destination requires an approved host, signing material, an explicit payload-sharing policy and receiver acceptance testing. Model confidence is an estimate, not measured accuracy. Passing tests does not establish legal certification, guaranteed classification quality or exactly-once delivery to arbitrary receivers.

For a public HTTPS deployment use the base Compose configuration, real independent secrets, narrowly trusted proxy settings, backups and a reviewed operational setup. The local HTTP override is for loopback development only.

The previous public sample is retained in Git history under `showcase-v1.0.0`. Version 2 uses the `/auth` and `/api/v1` product contracts; it is a fresh-install path, not an automatic upgrade of earlier sample databases.

## Work with me

Available for workflow automation, backend integrations and customer-specific request-routing deployments. [Contact Belal](https://github.com/Belal-A98).

MIT licensed. See [LICENSE](LICENSE).
