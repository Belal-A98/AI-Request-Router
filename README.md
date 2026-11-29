# AI Request Router

**A request-review workspace with explicit approval policies and a traceable internal outbox.**

AIRR demonstrates how incoming requests become categorized work, how people review sensitive cases, and how bounded policies can approve routine requests. The current public application lives in [`showcase/`](showcase/).

![The public request-review workspace](.github/assets/showcase-inbox.png)

Inspect the [approval policy](.github/assets/showcase-policy.png) and [request decision](.github/assets/showcase-inspection.png) screens.

## Try it locally

Requires Python 3.12 or newer. From the repository root:

```sh
python -m venv .venv
# Activate .venv using the command appropriate for your shell.
python -m pip install -e './showcase[test]'
python -m airr_showcase
```

Choose a password of at least 12 characters at the private terminal prompt. Open **http://127.0.0.1:8080** and enter that password. No API key, external service or model account is required. For unattended local use, supply `AIRR_SHOWCASE_PASSWORD` through your environment or secret manager; never commit it. Local data is stored in `.local/airr-showcase.sqlite` and is excluded from Git.

## Walk through the workflow

1. Create an invoice-copy request from **New request**. Inspect its category, priority, rule explanation and timeline.
2. Enter a decision reason, approve it, and inspect the recorded internal delivery. Reject a second request and confirm no delivery is created.
3. Open **Approval policy**. Save the draft, preview an invoice example, then activate it explicitly.
4. Create another invoice request: the matching policy approves it and records delivery automatically.
5. Create an invoice request containing **refund**: human review takes precedence. Pause the policy to return new requests to manual review.

## Engineering you can inspect

- Typed, bounded API inputs and a small, independently testable policy engine.
- Payload-bound idempotency: repeated external IDs replay the same request; conflicting content is rejected.
- Optimistic versions and transactional decisions: competing approvals create one internal delivery.
- Saved drafts, session-bound previews, explicit activation and retained policy revisions.
- Same-origin mutation checks, session cookies, CSRF tokens, login throttling and text-only rendering.
- A responsive English console, API regression tests and a real-browser workflow check.

Start with [architecture and tradeoffs](docs/SHOWCASE_ARCHITECTURE.md), the [workflow service](showcase/src/airr_showcase/store.py), [policy engine](showcase/src/airr_showcase/engine.py), and [behavior tests](showcase/tests/test_workflow.py).

## Public sample and full product

This runnable sample uses **deterministic keyword rules**, illustrative rule scores, SQLite and internal-only delivery. It makes no live model calls and sends no external messages. Rule scores are not measured AI accuracy. Use synthetic data and keep the sample on loopback; it is not a hosted production deployment or a multi-company service.

[Watch the English full-product browser demo](https://www.youtube.com/watch?v=nx6L5UTYPjk). The separately maintained product includes live AI model profiles and a broader operations console. The video is a product preview, not a demonstration of every capability in this public sample; it uses synthetic data and internal delivery.

The earlier API-only engineering sample remains in the root `src/`, `tests/` and migration files. Its entry points are historical; use the `showcase` commands above for the current public web application. See [legacy setup](docs/LEGACY_SAMPLE.md) if you are maintaining that earlier code.

## Verify it

```sh
python -m pytest showcase/tests -q
```

For the browser walkthrough, install Node.js 22 or newer:

```sh
cd showcase/browser-tests
npm ci
npx playwright install chromium
npm test
```

The browser check starts its own loopback server and temporary database, exercises the actual UI, writes screenshots to `test-results/`, and removes its temporary database after completion. Activate the Python environment before running it. See [verification and scope](showcase/README.md).

## Work with me

Available for backend integrations, workflow automation and request-routing customization. [Project inquiries](https://github.com/Belal-A98).

MIT-licensed public sample. See [LICENSE](LICENSE).
