"""Idempotent operator-only role provisioning. Passwords come only from environment."""

import os

import psycopg
from psycopg import sql

from airr.modules.automation.probe import PROFILE_PROBE_SQL
from airr.modules.classification.probe_budget import CHARGE_PROBE_SQL

PERMISSIONS = {
    "api": {
        "SELECT, INSERT, UPDATE": [
            "requests",
            "jobs",
            "deliveries",
            "destinations",
            "sources",
            "users",
            "browser_sessions",
            "ai_provider_configs",
            "routing_categories",
            "provider_profiles",
            "automation_config",
        ],
        "SELECT, INSERT, UPDATE, DELETE": [
            "idempotency_keys",
            "webhook_nonces",
            "rate_limit_buckets",
        ],
        "SELECT, INSERT": ["audit_events", "policy_revisions"],
        "SELECT": [
            "classifications",
            "delivery_attempts",
            "provider_budget_buckets",
            "ai_budget_reservations",
            "worker_heartbeats",
            "alembic_version",
            "automation_decisions",
        ],
    },
    "worker": {
        "SELECT, UPDATE": ["requests", "jobs", "deliveries"],
        "INSERT": ["requests", "jobs", "deliveries", "audit_events", "automation_decisions"],
        "SELECT, INSERT": ["classifications"],
        "SELECT, INSERT, UPDATE": [
            "provider_budget_buckets",
            "ai_budget_reservations",
            "delivery_attempts",
        ],
        "SELECT, INSERT, UPDATE, DELETE": ["worker_heartbeats"],
        # PostgreSQL requires UPDATE on a column for SELECT ... FOR UPDATE.
        # Classification locks source activation alongside its policy decision.
        "UPDATE (updated_at)": ["sources"],
        "SELECT": [
            "sources",
            "destinations",
            "ai_provider_configs",
            "routing_categories",
            "provider_profiles",
            "automation_config",
            "policy_revisions",
            "alembic_version",
            "automation_decisions",
        ],
    },
    "retention": {
        "SELECT, UPDATE": ["requests", "deliveries"],
        "SELECT": ["jobs", "classifications", "ai_budget_reservations", "alembic_version"],
        "UPDATE (reason)": ["classifications"],
        "INSERT": ["audit_events"],
    },
}


def provision(connection, credentials, schema="public"):
    with connection.cursor() as cursor:
        if schema != "public":
            raise ValueError("Probe accounting requires the public application schema")
        cursor.execute(CHARGE_PROBE_SQL)
        cursor.execute(PROFILE_PROBE_SQL)
        database = cursor.execute("SELECT current_database()").fetchone()[0]
        for kind, (name, password) in credentials.items():
            if kind not in PERMISSIONS or len(password) < 32:
                raise ValueError("Independent role passwords must have at least 32 characters")
            if not cursor.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (name,)).fetchone():
                cursor.execute(sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(name)))
            if kind == "api":
                cursor.execute(
                    sql.SQL(
                        "GRANT EXECUTE ON FUNCTION public.airr_charge_profile_probe(text, integer, integer) TO {}"
                    ).format(sql.Identifier(name))
                )
                cursor.execute(
                    sql.SQL(
                        "GRANT EXECUTE ON FUNCTION public.airr_charge_probe(text, integer, integer, integer) TO {}"
                    ).format(sql.Identifier(name))
                )
            cursor.execute(
                sql.SQL(
                    "ALTER ROLE {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD {}"
                ).format(sql.Identifier(name), sql.Literal(password))
            )
            cursor.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier(database), sql.Identifier(name)
                )
            )
            cursor.execute(
                sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                    sql.Identifier(schema), sql.Identifier(name)
                )
            )
            cursor.execute(
                sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA {} FROM {}").format(
                    sql.Identifier(schema), sql.Identifier(name)
                )
            )
            for permissions, tables in PERMISSIONS[kind].items():
                for table in tables:
                    cursor.execute(
                        sql.SQL("GRANT {} ON {}.{} TO {}").format(
                            sql.SQL(permissions),
                            sql.Identifier(schema),
                            sql.Identifier(table),
                            sql.Identifier(name),
                        )
                    )


def main():
    credentials = {
        kind: ("airr_" + kind, os.environ["AIRR_" + kind.upper() + "_DB_PASSWORD"])
        for kind in PERMISSIONS
    }
    if len(set(password for _, password in credentials.values())) != 3:
        raise SystemExit("Runtime role credentials must be independent")
    url = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(url) as connection:
        provision(connection, credentials)
    print("Runtime role permissions provisioned; no credentials are printed.")


if __name__ == "__main__":
    main()
