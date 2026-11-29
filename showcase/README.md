# Running and verifying the public workspace

The sample is a separate Python package with static browser assets. It does not import the earlier root `airr` package or require a frontend build, database service, provider key or private configuration.

## Local configuration

| Setting | Behavior |
| --- | --- |
| `AIRR_SHOWCASE_PASSWORD` | Optional environment input; otherwise the launcher asks privately. Requires 12–128 characters. |
| `AIRR_SHOWCASE_DB` | Optional SQLite path; defaults to `.local/airr-showcase.sqlite` relative to the working directory. |
| Listen address | `127.0.0.1:8080`; intentionally local. |
| Sessions | Single operator, 30-minute absolute lifetime; memory-only sessions are revoked on restart. |

Do not expose this local sample by changing the listen address or adding a public proxy. A customer deployment needs a reviewed identity system, HTTPS, database migrations, operational controls and integration acceptance. Local HTTP cookies are deliberately scoped to the loopback sample; they are not production cookie settings.

Install from the repository root with `python -m pip install -e './showcase[test]'` and launch `python -m airr_showcase`. The dependency ranges are package compatibility bounds, not a frozen production deployment specification.

## API regression checks

Run `python -m pytest showcase/tests -q` from the root. Tests use fresh temporary SQLite files and synthetic values. They cover:

- Authentication, Origin and CSRF rejection, sign-out and login throttling.
- Idempotent intake and conflicting payloads.
- Human approval/rejection, stale decisions and internal delivery.
- Preview-only behavior, explicit activation and binding to the session, draft version and time window.
- Manual-review precedence, active/draft separation and pause behavior.
- Competing reviews and transaction rollback after a simulated storage failure.
- Input bounds and response security headers.

SQLite transaction tests establish behavior of this sample only. They are not evidence of distributed PostgreSQL worker safety.

## Real-browser check

From `showcase/browser-tests`, run `npm ci`, `npx playwright install chromium`, then `npm test`. The harness generates its own temporary password, starts its own Python server and database, and uses the UI to create, classify, approve, reject, save, preview, activate and pause. It also checks a sensitive request, HTML-like untrusted text, the mobile layout and sign-out. It makes no mocked network responses or AI calls.

Optional harness settings:

- `AIRR_SHOWCASE_PYTHON`: Python executable from your environment; defaults to `python`.
- `AIRR_BROWSER_EXECUTABLE_PATH`: an existing compatible Chromium/Chrome executable; omitted by default.
- `AIRR_SHOWCASE_TEST_PORT`: dedicated free loopback port; defaults to 18129.
- `AIRR_SHOWCASE_ARTIFACTS`: screenshot/report directory; defaults to `test-results` under the current directory.

Stop another test using that port before running the harness. Never point it at a customer database or an existing application. Test credentials are neither committed nor included in its receipt.

## Deliberate boundaries

The classifier is a transparent, fixed keyword function. A match score is illustrative and must not be sold as model confidence. Human-review phrases are literal substrings, not semantic risk detection. A saved policy is not active until previewed and explicitly activated. Pausing affects future requests and does not revoke prior decisions.

Delivery means an immutable-by-application internal payload record created in the decision transaction. No external HTTP, email or chat message is sent. The activity journal supports inspection; it is not a cryptographically tamper-proof audit system. A file owner can modify SQLite directly.

There are no private model instructions, hosted accounts, customer data or external provider integration in this package. Multi-user roles, distributed workers, production operations and provider evaluation are outside its scope.
