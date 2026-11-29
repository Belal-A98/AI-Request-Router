# Earlier API-only sample

The repository originally contained an API-only request-router slice. Those files remain under the root `src/`, `tests/`, `alembic/`, `pyproject.toml` and Docker configuration. They are retained for existing readers; the current public web workspace is the independent [`showcase`](../showcase/) package.

For that earlier API only, use a separate Python environment and install `python -m pip install -e '.[test]'` from the repository root. Privately generate independent `AIRR_SOURCE_KEY` and `AIRR_REVIEWER_KEY` values, set `DATABASE_URL` to an isolated SQLite file and `AIRR_CLASSIFIER_MODE=rules`, then run `alembic upgrade head` and `uvicorn airr.asgi:app --host 127.0.0.1 --port 8000`.

Source requests use `X-Source-Key`; the earlier review API uses `X-Reviewer-Key`. Classification and internal delivery are explicit worker operations: `python -m airr.worker classify` and `python -m airr.worker deliver`. Never expose this earlier API as a production service or reuse customer credentials in it.

Run its isolated regression checks with `python -m pytest tests -q`. For the modern browser workflow and session-based sample, follow the [root README](../README.md) instead. Neither public sample establishes production readiness of a customer deployment.
